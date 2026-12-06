"""应用入口：组装 FastAPI、注册路由、驱动启动与关闭生命周期。

## 这里只做编排，不放业务
路由实现在 apps/base/views.py 与 apps/admin/views.py，配置在 core/settings.py，
跨进程协调在 core/cluster.py。入口文件只负责把它们按顺序接起来——把业务逻辑
写进 main.py 会让"改一个上传规则要动入口文件"，是这类项目最常见的腐化路径。

## 生命周期顺序不能随意调整
先建库并执行迁移（execute_migrations 依赖进程 CWD 能找到 apps/），再加载配置、
再启动集群协调与后台清理任务、最后才对外服务。反过来会让请求打到尚未就绪的
连接池，或让后台任务在表还不存在时就开始读写。

## 部署形态
默认单实例：未配 redisUrl 时 core.cluster 走 LocalHub，行为与单进程等价。
WORKERS>1 必须同时满足"数据库可并发写"与"集群已启用"两个条件，
条件不齐时启动打 ERROR——这种配置矛盾表现为"房间消息只有一半人收到"，极难排查。
"""
import asyncio
import html
import os
import re
import time
from contextlib import asynccontextmanager
from functools import lru_cache

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import Headers
from starlette.responses import Response
from tortoise import Tortoise, connections
from tortoise.contrib.fastapi import register_tortoise

from apps.admin.views import admin_api
from apps.base.models import KeyValue
from apps.base.utils import ip_limit
from apps.base.views import share_api, chunk_api, presign_api, collection_api, delivery_api, ws_api, room_api, compat_room_api
from apps.base.mcp import router as mcp_router, available_tool_names
from apps.base.setup import router as setup_router
from core.config import ensure_settings_row, refresh_settings
from core import cluster
from core.cluster import LocalHub, build_hub
from core.websocket import ws_manager
from core.database import db_startup_lock, get_db_config, init_db
from core.logger import logger
from core.response import APIResponse
from core.settings import settings, BASE_DIR, DEFAULT_CONFIG
from core.version import APP_VERSION
from core.tasks import (
    delete_expire_files,
    clean_incomplete_uploads,
    clean_expired_collections,
    clean_expired_rooms,
    clean_expired_room_cache_files,
    sweep_direct_connections,
    clean_expired_audit_logs,
    sqlite_wal_checkpoint,
)
from core.quota import check_global_storage_quota
from core.capabilities import capability_report
from core.utils import hash_password, is_password_hashed, verify_password


# 集群协调件（配置 redisUrl 时是 RedisHub，否则 LocalHub）。模块级保存是为了在
# lifespan 收尾时能优雅下线（发 bye 事件让其它实例立刻摘掉本实例成员）
_cluster_hub = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("正在初始化应用...")
    # 初始化数据库
    await init_db()

    # 加载配置（多进程下串行化启动写操作）
    async with db_startup_lock():
        await load_config()

    # 静态资源：优先独立产物目录中的前端构建产物（web/assets），缺失时回退主题模板 assets。
    # 源码布局（server/）下 web/ 不存在（前后端调试期分离），产物布局（dist/ 或镜像 /app）
    # 下 web/ 由 build:release 注入。两种形态共用同一份后端代码。
    web_dist = BASE_DIR / "web"
    if (web_dist / "assets").is_dir():
        app.mount(
            "/assets",
            CachedStaticFiles(directory=str(web_dist / "assets")),
            name="assets",
        )
    else:
        # 主题模板是 gitignore 的本地产物，源码布局下可能根本不存在（前后端分离调试时
        # 页面由 vite 提供）。目录缺失就不挂载——StaticFiles 构造时会对不存在的目录直接
        # 抛错，让整个应用启动失败，而此时 API 本身完全可以正常服务。
        theme_assets = BASE_DIR / settings.themesSelect / "assets"
        if theme_assets.is_dir():
            app.mount(
                "/assets",
                CachedStaticFiles(directory=str(theme_assets)),
                name="assets",
            )
        else:
            logger.warning(f"前端静态资源目录缺失（{theme_assets}），跳过 /assets 挂载；调试期由 vite 提供页面")

    # 集群协调：配置了 redisUrl 才启用（默认单实例，零依赖）。
    # 连接失败不阻断启动：本服务的主体是文件存取，不该因为协调件抖动就整体不可用；
    # 此时回落单实例并在能力报告里如实标注（多 worker 判定仍为不支持，不会误导运维）。
    global _cluster_hub
    try:
        redis_url = os.getenv("REDIS_URL") or getattr(settings, "redisUrl", "")
        _cluster_hub = build_hub(redis_url)
        await _cluster_hub.start()
    except Exception as e:
        logger.error(f"集群协调初始化失败，回落单实例模式: {e}")
        _cluster_hub = LocalHub()
    cluster.hub = _cluster_hub
    ws_manager.use_hub(_cluster_hub)
    await ws_manager.start()

    # 启动后台任务
    task = asyncio.create_task(delete_expire_files())
    chunk_cleanup_task = asyncio.create_task(clean_incomplete_uploads())
    collection_cleanup_task = asyncio.create_task(clean_expired_collections())
    room_cleanup_task = asyncio.create_task(clean_expired_rooms())
    cache_cleanup_task = asyncio.create_task(clean_expired_room_cache_files())
    quota_task = asyncio.create_task(check_global_storage_quota())
    sweep_task = asyncio.create_task(sweep_direct_connections())
    audit_cleanup_task = asyncio.create_task(clean_expired_audit_logs())
    wal_task = asyncio.create_task(sqlite_wal_checkpoint())
    logger.info("应用初始化完成")
    # 部署形态提示：说明当前数据库类型下能否多进程部署，避免运维按多 worker 起服务踩坑
    try:
        report = capability_report()
        logger.info(
            f"部署形态: 数据库={report['db_type']} 多进程支持={report['multi_worker_supported']}"
        )
        for reason in report["multi_worker_blockers"]:
            logger.warning(f"多进程部署限制: {reason}")
        for note in report.get("multi_worker_notes") or []:
            logger.info(f"多进程部署注意: {note}")
        # 明确的配置矛盾要喊出来：按多 worker 起了服务，但支撑条件没齐，
        # 表现为"房间内消息只对同一进程的人可见"，不提前提示极难排查
        workers = int(os.getenv("WORKERS") or getattr(settings, "serverWorkers", 1) or 1)
        if workers > 1 and not report["multi_worker_supported"]:
            logger.error(
                f"检测到 WORKERS={workers}，但当前部署形态不支持多进程——"
                "房间实时消息、在线人数、房间配额都会按进程各自计算。"
                "请按 readme「多进程 / 多实例部署」改用 postgres/mysql 并配置 REDIS_URL，"
                "或将 WORKERS 改回 1"
            )
    except Exception as e:
        logger.warning(f"生成部署形态提示失败: {e}")

    try:
        yield
    finally:
        # 清理操作
        logger.info("正在关闭应用...")
        # 先下线集群协调（发 bye 让其它实例立即摘掉本实例成员），再停本地任务
        try:
            await ws_manager.stop()
            if _cluster_hub is not None:
                await _cluster_hub.close()
        except Exception as e:
            logger.warning(f"关闭集群协调异常: {e}")
        task.cancel()
        chunk_cleanup_task.cancel()
        collection_cleanup_task.cancel()
        room_cleanup_task.cancel()
        cache_cleanup_task.cancel()
        quota_task.cancel()
        sweep_task.cancel()
        audit_cleanup_task.cancel()
        wal_task.cancel()
        await asyncio.gather(
            task,
            chunk_cleanup_task,
            collection_cleanup_task,
            room_cleanup_task,
            cache_cleanup_task,
            quota_task,
            sweep_task,
            audit_cleanup_task,
            wal_task,
            return_exceptions=True,
        )
        await Tortoise.close_connections()
        logger.info("应用已关闭")


async def load_config():
    await ensure_settings_row()
    await KeyValue.update_or_create(
        key="sys_start", defaults={"value": int(time.time() * 1000)}
    )
    await refresh_settings()

    await migrate_password_to_hash()

    # 密钥配置检查：未设置环境变量时打日志警告（不阻断启动，保持向后兼容）
    if not os.getenv("JWT_SECRET"):
        logger.warning("未设置环境变量 JWT_SECRET：JWT 签名密钥回退到管理员口令派生，强烈建议配置（openssl rand -hex 32）")
    if not os.getenv("ENCRYPTION_KEY"):
        logger.warning("未设置环境变量 ENCRYPTION_KEY：敏感配置加密密钥回退到管理员口令派生，强烈建议配置（openssl rand -hex 32）")

    ip_limit["error"].minutes = settings.errorMinute
    ip_limit["error"].count = settings.errorCount
    ip_limit["upload"].minutes = settings.uploadMinute
    ip_limit["upload"].count = settings.uploadRateLimitCount


async def migrate_password_to_hash():
    default_token = DEFAULT_CONFIG.get("admin_token", "")
    # 默认口令风险提示（明文或哈希后仍等于默认值，均视为未修改）
    if default_token and (
        settings.admin_token == default_token
        or (
            is_password_hashed(settings.admin_token)
            and verify_password(default_token, settings.admin_token)
        )
    ):
        logger.warning("检测到管理员口令仍为默认值，强烈建议登录后台修改密码，否则存在被入侵风险")
    # 如果是明文密码，迁移为 pbkdf2 哈希
    if not is_password_hashed(settings.admin_token):
        hashed = hash_password(settings.admin_token)
        settings.admin_token = hashed
        config_record = await KeyValue.filter(key="settings").first()
        if config_record and config_record.value:
            config_record.value["admin_token"] = hashed
            await config_record.save()
            logger.info("已将管理员密码迁移为哈希存储")
    # 如果是旧的 sha256 哈希，升级为 pbkdf2（需要用户下次登录时触发，此处仅标记）
    elif settings.admin_token.startswith("sha256$"):
        logger.info("检测到旧版SHA256哈希密码，建议修改密码以升级安全性")


# ============ 动态 CORS 中间件 ============
# Starlette 的 CORSMiddleware 在应用启动时固化白名单，无法响应后台在线修改。
# 本中间件每次请求从运行时 settings.cors_origins 读取（配合 5 秒配置刷新即时生效），
# 在模块导入期挂载即可，不依赖 lifespan 时序。


class DynamicCORSMiddleware:
    def __init__(self, app):
        self.app = app

    def _origins(self) -> list:
        return [
            origin.strip()
            for origin in str(getattr(settings, "cors_origins", "")).split(",")
            if origin.strip()
        ]

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        origins = self._origins()
        if not origins:
            await self.app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        origin = headers.get("origin")
        method = headers.get("access-control-request-method")
        is_preflight = method is not None

        if not origin:
            await self.app(scope, receive, send)
            return

        allowed = origin in origins
        if is_preflight:
            # 预检：白名单外直接拒绝（浏览器会因缺少 allow-origin 拦截）
            if not allowed:
                await Response(status_code=400)(scope, receive, send)
                return
            response = Response(
                status_code=200,
                headers={
                    "Access-Control-Allow-Origin": origin,
                    "Access-Control-Allow-Methods": "DELETE, GET, HEAD, OPTIONS, PATCH, POST, PUT",
                    "Access-Control-Allow-Headers": "*",
                    "Access-Control-Max-Age": "600",
                    "Vary": "Origin",
                },
            )
            await response(scope, receive, send)
            return

        # 普通请求：仅白名单 Origin 注入 CORS 头（非白名单请求浏览器默认禁止跨域读取）
        async def send_with_cors(message):
            if message["type"] == "http.response.start" and allowed:
                headers_list = list(message.get("headers", []))
                headers_list.append((b"access-control-allow-origin", origin.encode()))
                headers_list.append((b"access-control-expose-headers", b"Content-Disposition"))
                headers_list.append((b"vary", b"Origin"))
                message["headers"] = headers_list
            await send(message)

        await self.app(scope, receive, send_with_cors)


app = FastAPI(lifespan=lifespan)

# 配置缓存
_config_cache = {"last_refresh": 0}
_CONFIG_CACHE_TTL = 5  # 5秒缓存

@app.middleware("http")
async def refresh_settings_middleware(request, call_next):
    # 每5秒刷新一次配置，而非每次请求都刷新
    now = time.time()
    if now - _config_cache["last_refresh"] >= _CONFIG_CACHE_TTL:
        await refresh_settings()
        _config_cache["last_refresh"] = now
    return await call_next(request)

# 仍在使用默认管理员口令时，只放行"能改密码"所必需的后台接口，其余一律拒绝。
# 目的：默认口令是公开常量，仅靠启动日志 warning 不足以阻止它长期留在线上。
# 精确到 (方法, 路径)：此前用 startswith("/admin/config") 会把 /admin/config/get、
# /admin/config/update 整段放行，默认口令登录后可读全量配置、改任意配置，
# 等于绕过"必须先改密"。改密统一走新增的 POST /admin/password。
_PASSWORD_CHANGE_ALLOWLIST = {
    ("POST", "/admin/login"),
    ("GET", "/admin/verify"),
    ("POST", "/admin/logout"),
    ("POST", "/admin/password"),
}


@app.middleware("http")
async def force_password_change_middleware(request, call_next):
    path = request.url.path or ""
    if not path.startswith("/admin/"):
        return await call_next(request)
    if (request.method.upper(), path) in _PASSWORD_CHANGE_ALLOWLIST:
        return await call_next(request)

    if verify_password(str(DEFAULT_CONFIG.get("admin_token") or ""), settings.admin_token):
        return JSONResponse(
            status_code=403,
            content={"code": 403, "message": "请先修改默认管理员密码", "detail": None},
        )
    return await call_next(request)


@app.middleware("http")
async def audit_ip_middleware(request, call_next):
    """把可信来源 IP 写入 contextvar，供 core.audit.record() 自动取用。

    后台写操作此前几乎都不传 ip，审计里全是空值。解析口径必须和限流依赖一致
    （apps/base/dependencies.resolve_client_ip），否则反代场景下审计记网关地址、
    限流记真实 IP，两条日志对不上。
    """
    from core.audit import set_request_ip
    from apps.base.dependencies import resolve_client_ip

    set_request_ip(resolve_client_ip(request))
    return await call_next(request)


# 挂载动态 CORS 中间件（白名单运行时读取 settings.cors_origins，后台修改即时生效）
app.add_middleware(DynamicCORSMiddleware)

# 使用 register_tortoise 来添加异常处理器
register_tortoise(
    app,
    config=get_db_config(),
    generate_schemas=False,
    add_exception_handlers=True,
)

app.include_router(share_api)
app.include_router(chunk_api)
app.include_router(presign_api)
app.include_router(admin_api)
app.include_router(collection_api)
app.include_router(delivery_api)
app.include_router(ws_api)
app.include_router(room_api)
app.include_router(compat_room_api)
app.include_router(mcp_router)
# 部署自检页必须在 SPA 兜底（404 handler → index）之前注册，否则永远返回首页
app.include_router(setup_router)


# API 前缀：这些路径的 404 应返回 JSON（而非回退到 SPA 首页 HTML），便于前端统一处理
# /chat 为已移除的旧接口（统一到 /room、/direct），命中返回 JSON 404 便于旧客户端识别
_API_PREFIXES = ("/admin", "/share", "/chunk", "/presign", "/collection", "/delivery", "/room", "/ws", "/chat")


@app.exception_handler(404)
async def not_found_handler(request, exc=None):
    path = getattr(getattr(request, "url", None), "path", "") or ""
    if path.startswith(_API_PREFIXES):
        return JSONResponse(status_code=404, content={"code": 404, "message": "接口不存在", "detail": None})
    # 非 API 路径：返回 SPA 首页（hash 路由由前端接管）
    return await index(request, exc)


# 构建产物文件名自带内容 hash，可以放心长缓存；主题目录下的静态资源升级时名字不变，
# 只能给短缓存，过期后靠 FileResponse 自带的 ETag/Last-Modified 走 304。
_HASHED_ASSET_RE = re.compile(
    r"-[A-Za-z0-9_-]{8,}\.(?:js|mjs|css|map|woff2?|ttf|otf|eot|svg|png|jpe?g|gif|webp|avif|ico)$",
    re.IGNORECASE,
)
_IMMUTABLE_ASSET_CACHE = "public, max-age=31536000, immutable"
_DEFAULT_ASSET_CACHE = "public, max-age=86400"


def _asset_cache_control(asset_path: str) -> str:
    return (
        _IMMUTABLE_ASSET_CACHE
        if _HASHED_ASSET_RE.search(asset_path)
        else _DEFAULT_ASSET_CACHE
    )


class CachedStaticFiles(StaticFiles):
    """静态资源挂载：按文件名是否带 hash 决定缓存策略。

    为什么不用默认 StaticFiles：它对所有文件都不给 Cache-Control，浏览器每次导航
    都要回来问一遍 index-xxxx.js 有没有变——这些文件内容 hash 在名字里，本可以
    一年不用问。反过来主题目录里名字固定的资源不能长缓存，否则升级后用户一直拿旧的。
    继承而不是另写路由，是为了保留 StaticFiles 自带的路径穿越防护与 Range 支持。
    """

    async def get_response(self, path: str, scope):
        response = await super().get_response(path, scope)
        # 304 Not Modified 也是正常的"没变"路径，同样带上缓存头保持一致
        if response.status_code in (200, 304):
            response.headers.setdefault("Cache-Control", _asset_cache_control(path))
        return response


@lru_cache(maxsize=8)
def _render_index_html(
    template_path: str,
    inode: int,
    mtime_ns: int,
    size: int,
    title: str,
    description: str,
    keywords: str,
    opacity: str,
    background: str,
    relative_assets: bool,
) -> str:
    """按「模板文件版本 + 站点配置」缓存渲染结果。

    每次请求读文件再做 5 次 replace 在高频访问下是纯浪费。key 里放 stat 是为了
    主题被原地替换（同名文件换内容）时自动失效，不依赖任何跨模块的主动清理；
    配置值本身进 key，管理员改完立刻生效，也不需要额外失效钩子。
    inode 在 Windows 上可能恒为 0，真正起作用的是 mtime_ns + size。
    """
    content = open(template_path, "r", encoding="utf-8").read()
    content = (
        content.replace("{{title}}", html.escape(title))
        .replace("{{description}}", html.escape(description))
        .replace("{{keywords}}", html.escape(keywords))
        .replace("{{opacity}}", html.escape(opacity))
        .replace("{{background}}", html.escape(background))
    )
    # 主题模板：资源路径相对化（与旧主题 asset 引用方式兼容）；
    # 前端构建产物（dist）：资源为绝对路径 /assets/...，由 /assets 静态挂载直接提供。
    if relative_assets:
        content = content.replace('"/assets/', '"assets/')
    return content


@app.get("/")
async def index(request=None, exc=None):
    # 模板注入前转义，防止后台配置被篡改后注入任意 HTML/脚本（存储型 XSS 面）
    web_dist = BASE_DIR / "web"
    using_dist = (web_dist / "index.html").is_file()
    html_file = web_dist / "index.html" if using_dist else BASE_DIR / f"{settings.themesSelect}/index.html"
    try:
        stat_result = html_file.stat()
    except OSError:
        # 解析路径与 stat 之间文件被删/替换：如实 404，不能退回缓存内容假装 200
        return JSONResponse(
            status_code=404,
            content={"code": 404, "message": "资源不存在", "detail": None},
        )
    content = _render_index_html(
        str(html_file),
        stat_result.st_ino,
        stat_result.st_mtime_ns,
        stat_result.st_size,
        str(settings.name),
        str(settings.description),
        str(settings.keywords),
        str(settings.opacity),
        str(settings.background),
        not using_dist,
    )
    return HTMLResponse(
        content=content,
        media_type="text/html",
        headers={"Cache-Control": "no-cache"},
    )


@app.get("/robots.txt")
async def robots():
    return HTMLResponse(content=settings.robotsText, media_type="text/plain")


@app.get("/health")
async def health_check():
    """健康检查：供 Docker HEALTHCHECK / K8s 探针使用。

    **为什么要有真 HTTP 状态码**：编排系统只看状态码。数据库读不到时必须回 503，
    否则「能连 HTTP 但读不了数据」的容器会被判定健康、永远不被重启。

    **为什么只跑一条 SELECT 1**：探针是高频调用的，深度检查（扫磁盘、逐个存储后端
    连通性）会把一次慢 IO 放大成「容器被反复重启」。存储后端的巡检归后台任务。

    **刻意不做**：不在健康检查里写审计——探针每几秒一次，会把审计表写成日志墙。
    """
    db_ok = True
    try:
        await connections.get("default").execute_query("SELECT 1")
    except Exception:
        db_ok = False
    detail = {
        "status": "ok" if db_ok else "degraded",
        "version": APP_VERSION,
        "storage": getattr(settings, "file_storage", "local"),
        "theme": getattr(settings, "themesSelect", ""),
        "database": db_ok,
    }
    return JSONResponse(
        status_code=200 if db_ok else 503,
        content={"code": 200 if db_ok else 503, "message": "ok" if db_ok else "数据库不可用", "detail": detail},
    )


@app.get("/api/v1/config")
async def api_v1_config():
    """机器可读的公共配置（`POST /` 的 v1 包装）。

    **为什么不直接复用 `POST /`**：`POST /` 是浏览器首屏一直在用的旧契约，字段名是
    前端口径（驼峰混用下划线）、也没有版本与能力描述。这里给它套一层带
    `meta` 的稳定外壳，供脚本 / 第三方客户端 / MCP 客户端判断能力边界，
    无需猜字段。两个入口共用 `_public_config_payload()`，不会漂移。

    **刻意不做**：不在这里下发展示层配置（主题、背景图、通知文案）之外的任何密钥类
    配置；`meta` 里只放「能力有没有」和「上限是多少」。
    """
    return APIResponse(
        detail={
            "config": _public_config_payload(),
            "meta": {
                "version": APP_VERSION,
                "api": {
                    "legacy_config": "/",
                    "public_config": "/api/v1/config",
                    "health": "/health",
                    "mcp": "/mcp",
                },
                "features": {
                    "chunk_upload": bool(getattr(settings, "enableChunk", 0)),
                    "guest_upload": bool(getattr(settings, "openUpload", 0)),
                    "admin_address_visible": bool(getattr(settings, "showAdminAddr", 0)),
                    "admin_entry_visible": bool(_flag01(getattr(settings, "showAdminEntry", 1))),
                    "expiration_modes": getattr(settings, "expireStyle", []),
                    "collection": True,
                    "room": True,
                    "media_share": True,
                    # MCP 总开关与能力子集：Agent 据此决定能用哪些工具、是否需要凭据，
                    # 不必靠"试一次拿 403"来发现。
                    "mcp": bool(_flag01(getattr(settings, "mcpEnabled", 1), 1)),
                    "mcp_tools": available_tool_names(),
                    "mcp_dedicated_token": bool(getattr(settings, "mcpAccessTokenHash", "")),
                    "mcp_require_token": bool(_flag01(getattr(settings, "mcpRequireToken", 0), 0)),
                },
                "limits": {
                    "upload_size": getattr(settings, "uploadSize", 0),
                    "upload_chunk_size": int(getattr(settings, "uploadChunkSize", 5) or 5),
                    "max_send_files": getattr(settings, "maxSendFiles", 20),
                    "max_text_length": getattr(settings, "maxTextLength", 200000),
                    "code_length": getattr(settings, "codeLength", 6),
                },
            },
        }
    )


def _flag01(value, default: int = 1) -> int:
    """把开关类配置归一成 0/1。

    为什么不能直接 `1 if value else 0`：库里这个值可能是字符串 `"0"`（手工改库、
    旧客户端、或某些表单序列化路径），而 `"0"` 在 Python 里是真值 —— 结果是后台
    显示「已关闭」、首页照旧显示入口，管理员会认定开关坏了。这里按数值/语义
    双路判定，只有明确表示"关"的值才归 0，其余保持开启语义（失败也不能误关，
    否则管理员反而会丢掉唯一的后台入口）。
    """
    if isinstance(value, bool):
        return 1 if value else 0
    try:
        return 0 if int(str(value).strip()) == 0 else 1
    except (TypeError, ValueError):
        pass
    text = str(value).strip().lower()
    if text in {"false", "off", "no", "disabled"}:
        return 0
    return default


def _public_config_payload() -> dict:
    """公共配置的唯一组装点：`POST /` 与 `GET /api/v1/config` 共用。

    为什么要抽出来：这四十多个字段每个都有「前端字段名 / 后台配置名 / 默认值」
    三重口径，两个入口各写一份必然漂移。单一构造点保证两处永远同形，
    新增字段只改这里一处。
    """
    return {
        "name": settings.name,
        "description": settings.description,
        "explain": settings.page_explain,
        # 与前端字段名保持一致，避免首页页面说明缺失
        "page_explain": settings.page_explain,
        "uploadSize": settings.uploadSize,
        "expireStyle": settings.expireStyle,
        "enableChunk": settings.enableChunk,
        # 分片大小必须与服务端 _enforce_chunk_config 的上界口径一致：只下发
        # enableChunk 而不下发它，前端会一直按本地默认 5MB 分片；管理员把
        # 上限调小后，页面仍发送 5MB 分片，请求被服务端 400 拒绝且提示含糊。
        "uploadChunkSize": int(getattr(settings, "uploadChunkSize", 5) or 5),
        "openUpload": settings.openUpload,
        "notify_title": settings.notify_title,
        "notify_content": settings.notify_content,
        "show_admin_address": settings.showAdminAddr,
        # 首页底部「进入后台」图标入口开关（1=显示/0=隐藏）。注意键名用驼峰
        # 与其他公共配置保持一致 —— 同组的 show_admin_address 是历史遗留的蛇形
        # 命名，前端 toPublicConfig 按 showAdminAddr 读，两边对不上，等于一直没生效。
        "showAdminEntry": _flag01(getattr(settings, "showAdminEntry", 1)),
        "expiredRetentionStyle": getattr(settings, "expiredRetentionStyle", "day"),
        "expiredRetentionValue": getattr(settings, "expiredRetentionValue", 1),
        # 数量上限统一口径：前端与后端都以 maxSendFiles 为准。过去
        # maxMultiFileCount 单独下发，管理员改了其中一个就会出现
        # 「前端挡住 / 后端放行」的错位，这里直接回传同一个值。
        "maxMultiFileCount": getattr(settings, "maxSendFiles", 20),
        "maxCollectionFiles": getattr(settings, "maxCollectionFiles", 100),
        "maxSendFiles": getattr(settings, "maxSendFiles", 20),
        # 收件箱创建页默认值：后台可配，普通访客页面必须也能拿到
        "collectionDefaultMaxFiles": int(getattr(settings, "collectionDefaultMaxFiles", 20) or 20),
        "collectionDefaultExpireDays": int(getattr(settings, "collectionDefaultExpireDays", 7) or 7),
        "maxTextLength": getattr(settings, "maxTextLength", 200000),
        "directRelayEnabled": getattr(settings, "directRelayEnabled", 1),
        "directRelaySpeedLimit": getattr(settings, "directRelaySpeedLimit", 0),
        # 房间中继分片/单文件上限由浏览器 JS 消费，但必须随公共配置下发，
        # 否则后台改了只有 config/get 显示已保存、页面仍用本地默认值
        "directRelayChunkSize": int(getattr(settings, "directRelayChunkSize", 64) or 64),
        "directMaxRelaySize": int(getattr(settings, "directMaxRelaySize", 0) or 0),
        "mediaDefaultQuality": getattr(settings, "mediaDefaultQuality", "auto"),
        "defaultMaxMembers": getattr(settings, "defaultMaxMembers", 10),
        # 公共接口不暴露 TURN 凭据（username/credential），仅公开 urls；
        # 完整凭据仅在加入实时房间后由 WebSocket 信令（turn_servers）下发
        "directTurnServers": [
            {"urls": s.get("urls")}
            for s in getattr(settings, "directTurnServers", [])
            if isinstance(s, dict) and s.get("urls")
        ],
        # 口令/码位数（4~12），供前端取件/投递输入与自动提交使用
        "codeLength": getattr(settings, "codeLength", 6),
        # 前端 SPA 站点默认主题（light / dark / enterprise），供前端实时同步
        "spaTheme": getattr(settings, "spaTheme", "light"),
        # 共享域名：对外分享链接使用的站点地址（留空 = 前端回退到当前访问地址）
        "shareDomain": getattr(settings, "shareDomain", ""),
        # WebSocket 独立接入地址（留空 = 同源）。CDN/ESA 不转发 Upgrade 时指向直连源站域名
        "wsBaseUrl": getattr(settings, "wsBaseUrl", ""),
        # 首页背景图与遮罩层不透明度：对齐上游 2.9.0「background 进公共配置」。
        # 过去这两个值只在服务端主题模板里替换 {{background}}/{{opacity}}，
        # 而 dist 产物并没有这些占位符——Vue 前端因此永远拿不到，后台配了也白配。
        "background": getattr(settings, "background", ""),
        "opacity": float(getattr(settings, "opacity", 0.9) or 0.9),
        # 页面磨砂玻璃：背景图全站生效后，卡片需要按此样式适配，访客页面也要能拿到。
        "glassEffect": int(getattr(settings, "glassEffect", 1) or 0),
        "glassBlur": int(getattr(settings, "glassBlur", 12) or 12),
        "glassOpacity": float(getattr(settings, "glassOpacity", 0.82) or 0.82),
        # 房间文件服务器缓存：前端据此判断能否缓存、以及超限文件降级为纯 P2P
        "roomCacheEnabled": int(getattr(settings, "roomCacheEnabled", 1) or 0),
        "roomCacheMaxSize": int(getattr(settings, "roomCacheMaxSize", 0) or 0),
        # 兜底值与 core/settings.py DEFAULT_CONFIG 保持一致（72 小时 = 3 天）
        "roomCacheDefaultHours": int(getattr(settings, "roomCacheDefaultHours", 72) or 0),
    }


@app.post("/")
async def get_config():
    """首页启动时拉取的公共配置（旧路径，前端一直用它，不可下线）。"""
    return APIResponse(detail=_public_config_payload())


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app="main:app",
        host=settings.serverHost,
        port=settings.serverPort,
        reload=False,
        workers=settings.serverWorkers,
    )
