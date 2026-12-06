"""MCP（Model Context Protocol）接入：让 AI Agent 直接操作 FileCodeBox。

## 能力
Agent 先 `tools/list` 发现可用能力，再 `tools/call` 调用。按后台授权分组暴露：
- **文件分享**（`mcpAllowShare`）：`share_text` / `share_file`
- **收件箱**（`mcpAllowCollection`）：`create_collection` / `deliver_to_collection`
- **临时房间**（`mcpAllowRoom`）：`create_room`

工具复用站内已有链路（见 `apps/base/views.py`），不另写上传/建箱逻辑：类型白名单、
大小上限、过期策略、限流计数只应有一个实现，MCP 只是换一个调用方。

## 四层权限控制（全部在 tools/call 上生效）
1. 总开关 `mcpEnabled`：关闭时 tools/list 为空、tools/call 一律 403。
2. IP 白名单 `mcpIpWhitelist`：逗号分隔，支持精确 IP 与 CIDR；空 = 不限制。
3. 每 IP 限流 `mcpRateLimitPerMinute`：进程内 60 秒滑动窗口，0 = 不限。
4. 凭据：
   - 配置了**独立接入口令** `mcpAccessTokenHash`（后台生成，只回一次明文）时，
     必须带 `Authorization: Bearer <fcb_mcp_xxx>` 或管理员 JWT；网页游客策略不再放行。
   - 未配置独立口令时回退旧策略：`mcpRequireToken=1` 要管理员 JWT，否则跟随
     `openUpload`（游客可传则匿名可调）。
5. 能力开关：被关闭的能力，其工具既不出现在 tools/list，调用也被拒。

`initialize` / `ping` / `tools/list` 始终匿名可访问——否则 Agent 连"有哪些能力、
需要什么凭据"都无从发现。tools/list 只按能力开关裁剪，不按凭据裁剪。

## 刻意不做
- **不做 MCP 资源（resources）/ 提示（prompts）**：本服务没有可浏览的资源树。
- **不返回 owner_token**：那是「撤销这条分享」的凭证，Agent 拿到后若透传给用户，
  等于把撤销权限扩散到聊天记录里。需要撤销请走网页。
- **不接受跨站浏览器请求**：`/mcp` 是给本机 Agent/CLI 用的，浏览器页面发来的
  跨站 POST 一律拒（`Sec-Fetch-Site: cross-site` 或 Origin 与 Host 不符），
  避免任意网页借用户浏览器向本机服务写文件。
- **限流是进程内的**：多 worker 部署时每个进程各有计数，需要跨进程限流请在上游
  网关做，或配置 `redisUrl` 后在网关层统一限速。
"""
import asyncio
import base64
import binascii
import html
import io
import ipaddress
import json
import time
from collections import defaultdict, deque
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request, UploadFile
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response

from apps.admin.dependencies import _require_admin_payload, share_required_login, _extract_bearer_token
from apps.base.dependencies import resolve_client_ip
from apps.base.schemas import CreateCollectionRequest, CreateRoomRequest
from apps.base.views import (
    _build_room_response,
    _create_room,
    create_collection,
    delivery_upload,
    share_file,
)
from core.settings import settings
from core.utils import sanitize_filename, verify_password
from core.version import APP_VERSION

router = APIRouter(tags=["MCP"])

MCP_PROTOCOL_VERSION = "2025-03-26"
SERVER_VERSION = APP_VERSION
MAX_MCP_BODY_BYTES = 64 * 1024 * 1024

# 工具 → 能力开关：tools/list 与 tools/call 共用一张表，避免两处策略漂移。
TOOL_CAPABILITY = {
    "share_text": "mcpAllowShare",
    "share_file": "mcpAllowShare",
    "create_collection": "mcpAllowCollection",
    "deliver_to_collection": "mcpAllowCollection",
    "create_room": "mcpAllowRoom",
}

# 每 IP 滑动窗口（单调递增时间戳队列）。进程内状态，重启清零。
_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_rate_lock = asyncio.Lock()


def _flag01(value, default: int = 0) -> int:
    """把库里可能是字符串 "0" 的开关归一成 0/1；判不出来按默认（失败不误关）。"""
    if value is None:
        return default
    if isinstance(value, bool):
        return 1 if value else 0
    try:
        return 0 if int(str(value).strip()) == 0 else 1
    except (TypeError, ValueError):
        return 1 if str(value).strip().lower() in {"true", "on", "yes", "enabled"} else default


def _jsonrpc_error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _jsonrpc_result(request_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def available_tool_names() -> list[str]:
    """当前配置下允许暴露的工具名（供发现接口与测试复用）。"""
    if not _flag01(getattr(settings, "mcpEnabled", 1), 1):
        return []
    return [
        name for name, key in TOOL_CAPABILITY.items()
        if _flag01(getattr(settings, key, 1), 1)
    ]


def _validate_origin(request: Request) -> None:
    """拒绝浏览器跨站 POST，原生 MCP 客户端（无 Origin）放行。"""
    fetch_site = request.headers.get("sec-fetch-site", "").lower()
    if fetch_site == "cross-site":
        raise HTTPException(status_code=403, detail="跨站请求已拒绝")
    origin = request.headers.get("origin")
    if not origin:
        return  # 原生客户端不发送 Origin，也不带 cookie
    try:
        parsed = urlsplit(origin)
        host = request.headers.get("host", "").lower()
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.netloc
            or parsed.netloc.lower() != host
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in {"", "/"}
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("origin mismatch")
    except (ValueError, TypeError):
        raise HTTPException(status_code=403, detail="跨站请求已拒绝")


async def _read_limited_body(request: Request) -> bytes:
    """流式读取并卡上限：Content-Length 可以随便填，必须边读边计。"""
    max_size = min(
        MAX_MCP_BODY_BYTES,
        max(1024 * 1024, int(settings.uploadSize * 4 / 3) + 256 * 1024),
    )
    declared_size = request.headers.get("content-length")
    if declared_size:
        try:
            if int(declared_size) > max_size:
                raise HTTPException(status_code=413, detail="MCP 请求体过大")
        except ValueError:
            raise HTTPException(status_code=400, detail="Content-Length 无效")
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > max_size:
            raise HTTPException(status_code=413, detail="MCP 请求体过大")
    return bytes(body)


def _tool_definitions() -> list[dict]:
    """按能力开关裁剪工具定义（总开关关闭时直接空列表）。"""
    allowed = set(available_tool_names())
    all_tools = [
        {
            "name": "share_text",
            "description": "将文本上传到 FileCodeBox，返回取件码与分享链接。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "要分享的文本"},
                    "expire_value": {"type": "integer", "minimum": 1, "default": 1},
                    "expire_style": {
                        "type": "string",
                        "enum": ["day", "hour", "minute", "forever", "count"],
                        "default": "day",
                    },
                },
                "required": ["text"],
            },
        },
        {
            "name": "share_file",
            "description": "将 Base64 编码的文件上传到 FileCodeBox，返回取件码与分享链接。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "filename": {"type": "string", "description": "文件名（含后缀）"},
                    "content_base64": {
                        "type": "string",
                        "description": "文件内容的标准 Base64 编码",
                    },
                    "content_type": {"type": "string", "default": "application/octet-stream"},
                    "expire_value": {"type": "integer", "minimum": 1, "default": 1},
                    "expire_style": {
                        "type": "string",
                        "enum": ["day", "hour", "minute", "forever", "count"],
                        "default": "day",
                    },
                },
                "required": ["filename", "content_base64"],
            },
        },
        {
            "name": "create_collection",
            "description": "创建收件箱，返回管理码/投件码/取件码与对应链接。请妥善保存管理码，它是唯一的管理凭证。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "收件箱标题"},
                    "description": {"type": "string", "description": "收件箱说明"},
                    "max_files": {"type": "integer", "minimum": 1, "default": 20},
                    "delivery_count": {
                        "type": "integer", "description": "最大投递次数；-1 表示不限",
                        "default": -1,
                    },
                    "expire_style": {
                        "type": "string",
                        "enum": ["day", "hour", "minute", "forever"],
                        "default": "day",
                    },
                    "expire_value": {"type": "integer", "minimum": 1, "default": 7},
                },
                "required": [],
            },
        },
        {
            "name": "deliver_to_collection",
            "description": "向已有收件箱投一件文件（用投件码），返回投递结果。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "delivery_code": {"type": "string", "description": "收件箱的投件码"},
                    "filename": {"type": "string", "description": "文件名（含后缀）"},
                    "content_base64": {"type": "string", "description": "文件内容的标准 Base64 编码"},
                    "content_type": {"type": "string", "default": "application/octet-stream"},
                    "uploader_name": {"type": "string", "description": "投递者署名", "default": ""},
                },
                "required": ["delivery_code", "filename", "content_base64"],
            },
        },
        {
            "name": "create_room",
            "description": "创建临时房间（聊天+文件+P2P），返回房间码与加入链接。",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string", "description": "房间标题"},
                    "expire_style": {
                        "type": "string",
                        "enum": ["day", "hour", "minute", "forever", "count"],
                        "default": "day",
                    },
                    "expire_value": {"type": "integer", "minimum": 1, "default": 1},
                    "max_members": {
                        "type": "integer", "description": "人员上限；0=后台默认", "default": 0,
                    },
                    "save_messages": {"type": "boolean", "default": False},
                    "cache_enabled": {"type": "boolean", "default": False},
                },
                "required": [],
            },
        },
    ]
    return [tool for tool in all_tools if tool["name"] in allowed]


def _share_result(request: Request, code: str, name: str) -> dict:
    base_url = str(request.base_url).rstrip("/")
    share_url = f"{base_url}/#/?code={quote(code, safe='')}"
    markdown_name = html.escape(name).replace("[", "\\[").replace("]", "\\]")
    return {
        "code": code,
        "name": name,
        "url": share_url,
        "markdown": f"[{markdown_name}]({share_url})",
    }


def _parse_expire(arguments: dict) -> tuple[int, str]:
    try:
        expire_value = int(arguments.get("expire_value", 1))
    except (TypeError, ValueError):
        raise ValueError("expire_value 必须是整数")
    expire_style = str(arguments.get("expire_style", "day"))
    if expire_value < 1:
        raise ValueError("expire_value 必须大于 0")
    return expire_value, expire_style


def _decode_upload(arguments: dict) -> tuple[str, bytes, str]:
    """三类带文件工具共用的 Base64 解码 + 文件名净化。"""
    filename = arguments.get("filename")
    encoded_content = arguments.get("content_base64")
    content_type = str(arguments.get("content_type", "application/octet-stream"))
    if not isinstance(filename, str) or not filename.strip():
        raise ValueError("filename 不能为空")
    if not isinstance(encoded_content, str):
        raise ValueError("content_base64 必须是字符串")
    try:
        content = base64.b64decode(encoded_content, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError("content_base64 不是有效的标准 Base64")
    if not content:
        raise ValueError("文件内容为空")
    return filename, content, content_type


async def _make_upload(filename: str, content: bytes, content_type: str) -> UploadFile:
    # 只取路径最后一段再净化：Agent 可能传绝对路径，不能让它影响落盘目录结构
    safe_name = await sanitize_filename(filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1])
    return UploadFile(
        filename=safe_name,
        file=io.BytesIO(content),
        size=len(content),
        headers=Headers({"content-type": content_type}),
    )


class McpAuthError(Exception):
    """鉴权/准入失败，以 HTTP 401/403/429 回给客户端。

    必须与"业务拒绝"分开：文件类型不符、超出大小这类拒绝要以 tool error 回给模型，
    让它据此改参数重试；而"需要 Token / IP 不允许 / 调用太频繁"是协议层拒绝，
    模型改参数是没用的，必须让客户端看到真实状态码。
    """

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _ip_allowed(ip: str, whitelist: str) -> bool:
    """白名单为空 = 放行；否则精确 IP 或 CIDR 命中才放行。格式错误项直接跳过。"""
    raw = str(whitelist or "").strip()
    if not raw:
        return True
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    for entry in raw.replace("，", ",").split(","):
        entry = entry.strip()
        if not entry:
            continue
        try:
            if "/" in entry:
                if addr in ipaddress.ip_network(entry, strict=False):
                    return True
            elif addr == ipaddress.ip_address(entry):
                return True
        except ValueError:
            continue  # 配错的条目不能让整个服务拒绝所有请求
    return False


async def _check_rate_limit(ip: str) -> None:
    try:
        limit = int(getattr(settings, "mcpRateLimitPerMinute", 0) or 0)
    except (TypeError, ValueError):
        limit = 0
    if limit <= 0:
        return
    now = time.monotonic()
    async with _rate_lock:
        bucket = _rate_buckets[ip]
        while bucket and now - bucket[0] >= 60:
            bucket.popleft()
        if len(bucket) >= limit:
            raise McpAuthError(429, "MCP 调用过于频繁，请稍后再试")
        bucket.append(now)
        # 顺手回收长期不动的 IP 桶，避免字典无限膨胀（本地 Agent 场景 IP 很少，
        # 但公网部署下 IP 数量可观，不能只增不减）
        if len(_rate_buckets) > 4096:
            for key in [k for k, v in _rate_buckets.items() if not v and k != ip]:
                _rate_buckets.pop(key, None)


async def _authorize(request: Request, tool_name: str) -> None:
    """tools/call 的统一准入门槛：总开关 → 白名单 → 限流 → 凭据 → 能力。"""
    if not _flag01(getattr(settings, "mcpEnabled", 1), 1):
        raise McpAuthError(403, "MCP 接入已被管理员关闭")
    ip = resolve_client_ip(request)
    if not _ip_allowed(ip, str(getattr(settings, "mcpIpWhitelist", "") or "")):
        raise McpAuthError(403, "当前 IP 不在 MCP 接入白名单内")
    await _check_rate_limit(ip)

    authorization = request.headers.get("authorization", "")
    token_hash = str(getattr(settings, "mcpAccessTokenHash", "") or "").strip()
    try:
        if token_hash:
            # 配置了独立口令：网页游客策略不再放行，必须带独立口令或管理员 JWT。
            bearer = _extract_bearer_token(authorization)
            if not (bearer and verify_password(bearer, token_hash)):
                _require_admin_payload(authorization)  # 管理员 JWT 作为等价凭据
        elif _flag01(getattr(settings, "mcpRequireToken", 0), 0):
            _require_admin_payload(authorization)
        else:
            await share_required_login(authorization)
    except HTTPException as exc:
        raise McpAuthError(exc.status_code, str(exc.detail))

    capability = TOOL_CAPABILITY.get(tool_name)
    if capability is None or not _flag01(getattr(settings, capability, 1), 1):
        raise McpAuthError(403, f"工具 {tool_name} 的能力未被授权")


async def _call_tool(request: Request, tool_name: str, arguments: dict) -> dict:
    await _authorize(request, tool_name)
    ip = resolve_client_ip(request)

    if tool_name == "share_text":
        text = arguments.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("text 必须是非空字符串")
        expire_value, expire_style = _parse_expire(arguments)
        resp = await share_file(
            expire_value=expire_value, expire_style=expire_style,
            remark=text, file=None, files=[], ip=ip,
        )
        detail = resp.detail or {}
        return _share_result(request, detail.get("code", ""), "Text")

    if tool_name == "share_file":
        filename, content, content_type = _decode_upload(arguments)
        upload = await _make_upload(filename, content, content_type)
        expire_value, expire_style = _parse_expire(arguments)
        resp = await share_file(
            expire_value=expire_value, expire_style=expire_style,
            remark="", file=upload, files=[], ip=ip,
        )
        detail = resp.detail or {}
        return _share_result(request, detail.get("code", ""), upload.filename or "File")

    if tool_name == "create_collection":
        # 整箱不支持 count 过期（见 create_collection 校验），这里直接不透传 count
        style = str(arguments.get("expire_style", "day"))
        if style == "count":
            raise ValueError("收件箱过期不支持 count（按次数）")
        try:
            max_files = int(arguments.get("max_files", 20))
            delivery_count = int(arguments.get("delivery_count", -1))
            expire_value = int(arguments.get("expire_value", 7))
        except (TypeError, ValueError):
            raise ValueError("max_files / delivery_count / expire_value 必须是整数")
        data = CreateCollectionRequest(
            title=str(arguments.get("title", ""))[:100],
            description=str(arguments.get("description", ""))[:500],
            max_files=max_files,
            expire_style=style,
            expire_value=expire_value,
            delivery_count=delivery_count,
        )
        resp = await create_collection(data, ip)
        detail = resp.detail or {}
        base = str(request.base_url).rstrip("/")
        return {
            "collection_code": detail.get("collection_code", ""),
            "delivery_code": detail.get("delivery_code", ""),
            "retrieve_code": detail.get("retrieve_code", ""),
            "manage_url": f"{base}/#/collection/manage?code={quote(detail.get('collection_code', ''), safe='')}",
            "delivery_url": f"{base}/#/collection/deliver?code={quote(detail.get('delivery_code', ''), safe='')}",
            "retrieve_url": f"{base}/#/collection/retrieve?code={quote(detail.get('retrieve_code', ''), safe='')}",
            "hint": "管理码是唯一的管理凭证，请单独保存并只发给需要管理的人。",
        }

    if tool_name == "deliver_to_collection":
        delivery_code = str(arguments.get("delivery_code", "")).strip()
        if not delivery_code:
            raise ValueError("delivery_code 不能为空")
        filename, content, content_type = _decode_upload(arguments)
        upload = await _make_upload(filename, content, content_type)
        resp = await delivery_upload(
            delivery_code=delivery_code,
            file=upload,
            uploader_name=str(arguments.get("uploader_name", ""))[:50],
            ip=ip,
        )
        detail = resp.detail or {}
        return {
            "id": detail.get("id"),
            "filename": detail.get("filename"),
            "file_size": detail.get("file_size"),
            "status": detail.get("status"),
        }

    if tool_name == "create_room":
        try:
            expire_value = int(arguments.get("expire_value", 1))
            max_members = int(arguments.get("max_members", 0))
        except (TypeError, ValueError):
            raise ValueError("expire_value / max_members 必须是整数")
        data = CreateRoomRequest(
            title=str(arguments.get("title", ""))[:100],
            expire_style=str(arguments.get("expire_style", "day")),
            expire_value=expire_value,
            max_members=max_members,
            save_messages=bool(arguments.get("save_messages", False)),
            cache_enabled=bool(arguments.get("cache_enabled", False)),
        )
        room = await _create_room(data, ip)
        detail = await _build_room_response(room)
        code = detail.get("room_code", "")
        base = str(request.base_url).rstrip("/")
        return {
            "room_code": code,
            "url": f"{base}/#/direct?room={quote(code, safe='')}",
            "hint": "把房间码或链接发给对端即可加入；创建者没有额外管理权限。",
        }

    raise LookupError(f"未知工具：{tool_name}")


@router.post("/mcp", include_in_schema=False)
async def mcp_endpoint(request: Request):
    """MCP Streamable HTTP 入口：一请求一响应，无会话状态。"""
    _validate_origin(request)
    media_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if media_type != "application/json":
        raise HTTPException(status_code=415, detail="MCP 请求必须使用 application/json")
    try:
        message = json.loads(await _read_limited_body(request))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse(_jsonrpc_error(None, -32700, "Parse error"), status_code=400)
    if (
        not isinstance(message, dict)
        or message.get("jsonrpc") != "2.0"
        or not isinstance(message.get("method"), str)
    ):
        return JSONResponse(
            _jsonrpc_error(
                message.get("id") if isinstance(message, dict) else None,
                -32600, "Invalid Request",
            ),
            status_code=400,
        )

    request_id = message.get("id")
    method = message["method"]
    if request_id is None and method.startswith("notifications/"):
        return Response(status_code=202)

    result: dict[str, Any] = {}
    try:
        if method == "initialize":
            result = {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "filecodebox", "version": SERVER_VERSION},
            }
        elif method == "ping":
            result = {}
        elif method == "tools/list":
            result = {"tools": _tool_definitions()}
        elif method == "tools/call":
            params = message.get("params")
            if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                return JSONResponse(_jsonrpc_error(request_id, -32602, "Invalid params"))
            arguments = params.get("arguments", {})
            if not isinstance(arguments, dict):
                return JSONResponse(_jsonrpc_error(request_id, -32602, "Invalid params"))
            try:
                tool_value = await _call_tool(request, params["name"], arguments)
                result = {
                    "content": [
                        {"type": "text", "text": json.dumps(tool_value, ensure_ascii=False)}
                    ],
                    "structuredContent": tool_value,
                }
            except LookupError as exc:
                return JSONResponse(_jsonrpc_error(request_id, -32602, str(exc)))
            except HTTPException as exc:
                result = {"content": [{"type": "text", "text": str(exc.detail)}], "isError": True}
            except (TypeError, ValueError) as exc:
                result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
        else:
            return JSONResponse(_jsonrpc_error(request_id, -32601, "Method not found"))
        return JSONResponse(
            _jsonrpc_result(request_id, result),
            headers={"MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
        )
    except McpAuthError as exc:
        return JSONResponse(
            _jsonrpc_error(
                request_id,
                -32001 if exc.status_code == 401 else -32003,
                exc.detail,
            ),
            status_code=exc.status_code,
        )
    except HTTPException as exc:
        return JSONResponse(
            _jsonrpc_error(request_id, -32003, str(exc.detail)),
            status_code=exc.status_code,
        )
