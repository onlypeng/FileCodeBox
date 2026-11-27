"""部署自检页 `/setup`：把"起不来 / 起来了但不对"的排查结论摊在一页上。

## 为什么不是安装向导
上游有一套 `/setup` 表单，会在网页上写数据库连接、生成配置。本项目**刻意不跟**：

1. 数据库连接是"先有鸡还是先有蛋"的问题——向导本身就把服务起起来了，此刻
   连的是哪个库、能不能连，正是它要回答的问题；改完还得重启，向导没法自证成功。
2. 一个能写 `.env` 的匿名网页入口，等于把"改部署配置"开在公网上。真实事故里
   这类入口最常见的归属是"装完忘了删"。
3. 本项目已经用「环境变量 / 仓库根 `.env` 引导 + 后台配置」解决了同一问题
   （见 `core/settings.py:_load_dotenv` 与 `core/db_compat.py`）。

所以这里只做**只读自检**：告诉你哪一项不满足、该怎么修，不替你做任何写操作。

## 信息暴露的边界
页面公开可访问（运维第一次部署时还没进过后台），因此：
- **技术类检查**（目录可写、库连通、前端产物、进程数与库类型）无条件展示——
  它们不含路径、口令、密钥，泄露价值低，而不展示就没法"第一次部署时自检"。
- **安全类检查**（是否仍用默认口令、是否配置 JWT_SECRET）只在带上有效管理员
  Token 时展示：一条"本站仍使用默认口令"的公开提示，等于给扫描器发了邀请函。

## 刻意不做
- 不做自动修复按钮：修复动作要么改文件、要么改环境变量，都不是网页能可靠完成的。
- 不引入前端构建：这是一页纯服务端渲染的 HTML，断网也能看。
"""
from __future__ import annotations

import html
import os
import tempfile
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from core.capabilities import capability_report
from core.settings import BASE_DIR, DEFAULT_CONFIG, data_root, settings
from core.version import APP_VERSION

router = APIRouter(tags=["Setup"])


def _is_admin_request(request: Request) -> bool:
    """用 query 里的 token 判断是否管理员（页面无法携带 Authorization 头）。

    **只接受 query**：浏览器直接导航时带不了自定义头。代价是 token 可能进
    access log，所以这个页面本身不做任何写操作，token 泄露的影响面有限。
    """
    token = request.query_params.get("token") or ""
    if not token:
        return False
    try:
        from apps.admin.dependencies import verify_token

        payload = verify_token(token)
    except Exception:
        return False
    return bool(payload.get("is_admin"))


def _check_data_dir() -> tuple[str, str, str]:
    """数据目录可写：真写一个临时文件再删。

    只判 `os.access` 在 Windows + 只读 ACL 上会误判为可写，必须实际落盘一次。
    """
    try:
        data_root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".setup-probe-", dir=str(data_root))
        os.close(fd)
        os.unlink(tmp)
        return "ok", "数据目录可写", "数据库文件、上传文件、密钥都会写到这里"
    except OSError as exc:
        return "fail", "数据目录不可写", f"启动与上传都会失败：{exc.__class__.__name__}"


def _check_frontend() -> tuple[str, str, str]:
    dist = BASE_DIR / "frontend_dist"
    if (dist / "index.html").is_file():
        return "ok", "前端产物存在", "由 frontend_dist 提供页面"
    theme = BASE_DIR / settings.themesSelect / "index.html"
    if theme.is_file():
        return "warn", "前端使用旧主题模板", f"未找到 frontend_dist/index.html，回退到 {settings.themesSelect}"
    return "fail", "前端产物缺失", "既没有 frontend_dist/index.html，也没有主题模板，首页将打不开"


def _check_storage() -> tuple[str, str, str]:
    backend = str(getattr(settings, "file_storage", "local"))
    if backend == "local":
        try:
            data_root.mkdir(parents=True, exist_ok=True)
            return "ok", "存储后端：本地磁盘", "文件写入 data 目录"
        except OSError:
            return "fail", "存储后端：本地磁盘（目录不可用）", "无法创建 data 目录"
    # 远端后端不在这里做连通性探测：一次超时会让整个自检页卡住，
    # 而它本来只是"看一眼状态"的工具。真实可用性由上传/下载暴露。
    return "warn", f"存储后端：{backend}", "远端存储不在此探测连通性，请用一次上传验证"


def _check_deployment() -> tuple[str, str, str]:
    """进程数与数据库能力是否匹配。

    `serverWorkers > 1` 但数据库单写者（sqlite）时，启动日志会打 ERROR，
    但服务**照样能起来**——表现出来是"偶发写入冲突"，非常难查。放在自检页
    最前面，是为了让这类"能启动但要出事"的配置一眼被看见。
    """
    report = capability_report()
    workers = int(getattr(settings, "serverWorkers", 1) or 1)
    if workers <= 1:
        return "ok", "单进程部署", f"数据库：{report.get('db_type')}"
    if report.get("multi_worker_supported"):
        return "ok", f"多进程部署（{workers} workers）", "数据库支持并发写且集群协调已启用"
    blockers = report.get("multi_worker_blockers") or []
    return "fail", f"多进程配置不可用（{workers} workers）", "；".join(blockers) or "存在未满足的前置条件"


async def _check_database() -> tuple[str, str, str]:
    import asyncio

    from apps.base.models import KeyValue

    try:
        await asyncio.wait_for(KeyValue.all().limit(1).count(), timeout=5)
        return "ok", "数据库连通", f"当前类型：{_db_kind()}"
    except asyncio.TimeoutError:
        return "fail", "数据库连接超时", "5 秒内未响应，检查 host/端口/防火墙"
    except Exception as exc:
        return "fail", "数据库连接失败", f"{exc.__class__.__name__}: {str(exc)[:160]}"


def _db_kind() -> str:
    try:
        from core.db_compat import db_type

        return str(db_type())
    except Exception:
        return str(getattr(settings, "dbType", "unknown"))


def _check_default_password() -> tuple[str, str, str]:
    from core.utils import verify_password

    default_token = str(DEFAULT_CONFIG.get("admin_token") or "")
    if default_token and verify_password(default_token, settings.admin_token):
        return "fail", "管理员仍使用默认口令", "任何人都能登录后台，请立刻在「系统设置」中修改"
    return "ok", "管理员口令已修改", "不再是出厂默认值"


def _check_secret() -> tuple[str, str, str]:
    if os.getenv("JWT_SECRET"):
        return "ok", "JWT_SECRET 已配置", "改密码不会导致已登录会话立刻失效"
    return "warn", "未配置 JWT_SECRET", "签名密钥回退到管理员口令派生：改密码会让所有后台会话立即失效"


def _check_encryption_key() -> tuple[str, str, str]:
    if os.getenv("ENCRYPTION_KEY"):
        return "ok", "ENCRYPTION_KEY 已配置", "敏感配置使用独立密钥加密"
    return "warn", "未配置 ENCRYPTION_KEY", "敏感配置加密密钥由管理员口令派生，改密码会导致已有密文解不开"


_BADGE = {
    "ok": ("通过", "#16a34a", "rgba(22,163,74,.12)"),
    "warn": ("注意", "#d97706", "rgba(217,119,6,.12)"),
    "fail": ("失败", "#dc2626", "rgba(220,38,38,.12)"),
}


def _render(rows: list[tuple[str, str, str]], is_admin: bool) -> str:
    cards = []
    for status, title, desc in rows:
        label, color, bg = _BADGE.get(status, _BADGE["warn"])
        cards.append(
            f"""<li class="row">
  <span class="badge" style="color:{color};background:{bg}">{label}</span>
  <div class="body">
    <div class="title">{html.escape(title)}</div>
    <div class="desc">{html.escape(desc)}</div>
  </div>
</li>"""
        )
    hint = (
        "安全类检查已显示（检测到有效管理员 Token）。"
        if is_admin
        else "安全类检查（默认口令 / 密钥配置）需登录后查看：在本页地址后加 <code>?token=你的后台令牌</code>。"
    )
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>部署自检 - 驿码</title>
<style>
  :root {{ color-scheme: light dark; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; padding:32px 16px; font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Helvetica Neue",Arial,"PingFang SC","Microsoft YaHei",sans-serif;
         background:#f8fafc; color:#0f172a; }}
  .wrap {{ max-width:760px; margin:0 auto; }}
  h1 {{ font-size:22px; margin:0 0 4px; }}
  .sub {{ color:#64748b; font-size:13px; margin-bottom:20px; }}
  ul {{ list-style:none; padding:0; margin:0; border:1px solid #e2e8f0; border-radius:12px; overflow:hidden; background:#fff; }}
  .row {{ display:flex; gap:12px; align-items:flex-start; padding:14px 16px; border-top:1px solid #eef2f7; }}
  .row:first-child {{ border-top:0; }}
  .badge {{ flex:none; font-size:12px; font-weight:600; padding:2px 8px; border-radius:999px; margin-top:1px; }}
  .title {{ font-weight:600; }}
  .desc {{ color:#64748b; font-size:13px; }}
  .hint {{ margin-top:16px; font-size:13px; color:#64748b; }}
  .links {{ margin-top:20px; font-size:13px; display:flex; gap:16px; flex-wrap:wrap; }}
  a {{ color:#4f46e5; text-decoration:none; }}
  a:hover {{ text-decoration:underline; }}
  code {{ background:#f1f5f9; padding:1px 5px; border-radius:4px; font-size:12px; }}
  @media (prefers-color-scheme: dark) {{
    body {{ background:#0b1120; color:#e2e8f0; }}
    ul {{ background:#111827; border-color:#1f2937; }}
    .row {{ border-top-color:#1f2937; }}
    .desc, .sub, .hint {{ color:#94a3b8; }}
    code {{ background:#1f2937; }}
    a {{ color:#818cf8; }}
  }}
</style>
</head>
<body>
<div class="wrap">
  <h1>部署自检</h1>
  <div class="sub">版本 {html.escape(APP_VERSION)} · 只读检查，不会修改任何配置</div>
  <ul>{''.join(cards)}</ul>
  <div class="hint">{hint}</div>
  <div class="links">
    <a href="/">返回首页</a>
    <a href="/docs">接口文档</a>
    <a href="/#/login">进入后台</a>
  </div>
</div>
</body>
</html>"""


@router.get("/setup", include_in_schema=False)
async def setup_page(request: Request):
    """部署自检页（只读）。"""
    is_admin = _is_admin_request(request)
    rows = [
        _check_data_dir(),
        _check_frontend(),
        _check_storage(),
        _check_deployment(),
        await _check_database(),
    ]
    if is_admin:
        rows.extend([_check_default_password(), _check_secret(), _check_encryption_key()])
    return HTMLResponse(_render(rows, is_admin))
