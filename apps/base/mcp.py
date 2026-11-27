"""MCP（Model Context Protocol）接入：让 AI Agent 直接创建取件码。

## 为什么要有这一层
平台的核心动作是「上传一份内容 → 拿到取件码」。人类走网页，Agent 走不了网页：
它需要一个**结构化、无状态、可被协议发现**的入口。MCP 就是这个入口——Agent 先
`tools/list` 发现能力，再 `tools/call` 调用，拿到 code 与分享链接自行转述给用户。

## 方案
实现 MCP 的 **Streamable HTTP（无状态）** 传输：一个 `POST /mcp` 承接 JSON-RPC 2.0，
不做会话保持、不发 SSE。理由是本服务只需要暴露两个一次性工具，没有服务端推送、
没有长任务进度，会话状态只会带来"连接粘性"与内存泄漏两个负担。

工具复用站内已有的上传链路（`apps/base/views.py:share_file`），而不是另写一份：
文件类型白名单、大小上限、过期策略校验、限流计数、去重哈希这些规则只应有一个
实现，MCP 只是换了一个调用方。

## 刻意不做
- **不做 MCP 资源（resources）/ 提示（prompts）**：本服务没有可浏览的资源树。
- **不返回 owner_token**：那是「撤销这条分享」的凭证，Agent 拿到后若透传给用户，
  等于把撤销权限扩散到聊天记录里。需要撤销请走网页。
- **不接受跨站浏览器请求**：`/mcp` 是给本机 Agent/CLI 用的，浏览器页面发来的
  跨站 POST 一律拒（`Sec-Fetch-Site: cross-site` 或 Origin 与 Host 不符），
  避免任意网页借用户浏览器向本机服务写文件。
- **鉴权不跟随「游客上传」一刀切**：另有后台开关 `mcpRequireToken`，
  可让网页匿名可用而 MCP 必须带管理员 Token（见 `_mcp_token_required`）。
  `initialize` / `tools/list` 始终匿名可访问——否则 Agent 连"需要令牌"这件事
  都无从发现（拿不到 401 之外的任何信息）。
"""
import base64
import binascii
import html
import io
import json
from typing import Any
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, HTTPException, Request, UploadFile
from starlette.datastructures import Headers
from starlette.responses import JSONResponse, Response

from apps.admin.dependencies import _require_admin_payload, share_required_login
from apps.base.dependencies import resolve_client_ip
from apps.base.views import share_file
from core.settings import settings
from core.utils import sanitize_filename
from core.version import APP_VERSION

router = APIRouter(tags=["MCP"])

MCP_PROTOCOL_VERSION = "2025-03-26"
# 对外声明的 MCP serverInfo 版本，与 `/health`、`/api/v1/config` 取同一个来源
# （仓库根 VERSION 文件，见 core/version.py），避免三处各写一份对不上。
SERVER_VERSION = APP_VERSION
# JSON-RPC 信封本身还要占空间（base64 膨胀 4/3 + 字段名），故在文件上限之上再留余量。
MAX_MCP_BODY_BYTES = 64 * 1024 * 1024


def _jsonrpc_error(request_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _jsonrpc_result(request_id, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _validate_origin(request: Request) -> None:
    """拒绝浏览器跨站 POST，原生 MCP 客户端（无 Origin）放行。

    判断依据不是"有没有 Origin"，而是"Origin 是否与本服务同源"：本机 Agent 走
    localhost 时也会带 Origin，只要同源就是合法调用；真正要挡的是任意网页借用户
    浏览器往本机服务写文件。
    """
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
    return [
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
                    "content_type": {
                        "type": "string",
                        "default": "application/octet-stream",
                    },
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
    ]


def _share_result(request: Request, code: str, name: str) -> dict:
    base_url = str(request.base_url).rstrip("/")
    share_url = f"{base_url}/#/?code={quote(code, safe='')}"
    # markdown 里的 [ ] 必须转义，否则文件名会破坏链接语法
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


class McpAuthError(Exception):
    """鉴权失败。

    必须与"业务拒绝"分开：鉴权失败要以 HTTP 401/403 回给客户端（它据此去补 Token），
    而文件类型不符、超出大小这类拒绝要以 tool error 回给模型（它据此改参数重试）。
    混成一种，模型会把"需要登录"当成"参数错了"反复重试。
    """

    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


async def _mcp_token_required() -> bool:
    """MCP 是否强制管理员 Token（后台配置 `mcpRequireToken`）。

    为什么要独立开关，而不是复用 `openUpload`：这两个策略的边界不同。
    `openUpload` 回答的是"陌生人能不能用本站"；`mcpRequireToken` 回答的是
    "机器调用算不算陌生人"。常见部署是**网页匿名可用、MCP 必须带令牌**——
    网页有页面说明与举报入口，而 Agent 是程序化批量写入，一旦被当成免费
    图床上传接口，滥用成本全落在站主身上。

    归一化与 `main.py:_flag01` 同口径（库里的值可能是字符串 "0"），
    但失败方向相反：这里**判不出来按"不需要 Token"处理**，因为传错值导致
    所有 Agent 突然 401 的故障面，比"少了一道限制"更难被发现和归因；
    且默认值本身就是 0，保持与升级前行为一致。
    """
    value = getattr(settings, "mcpRequireToken", 0)
    if isinstance(value, bool):
        return value
    try:
        return int(str(value).strip()) != 0
    except (TypeError, ValueError):
        return str(value).strip().lower() in {"true", "on", "yes", "enabled"}


async def _call_tool(request: Request, tool_name: str, arguments: dict) -> dict:
    # 鉴权放在最前面：这是唯一应当以 HTTP 401/403 结束的分支。
    # 两个分支的差别只在"匿名算不算允许"：
    # - mcpRequireToken=1：匿名直接 401（凭证缺失，Agent 该去配 Token）
    # - 否则沿用分享上传的准入策略（openUpload=0 时才要求 Token，且缺 Token 是 403）
    try:
        authorization = request.headers.get("authorization", "")
        if await _mcp_token_required():
            _require_admin_payload(authorization)
        else:
            await share_required_login(authorization)
    except HTTPException as exc:
        raise McpAuthError(exc.status_code, str(exc.detail))
    ip = resolve_client_ip(request)

    if tool_name == "share_text":
        text = arguments.get("text")
        if not isinstance(text, str) or not text:
            raise ValueError("text 必须是非空字符串")
        expire_value, expire_style = _parse_expire(arguments)
        resp = await share_file(
            expire_value=expire_value,
            expire_style=expire_style,
            remark=text,
            access_code="",
            file=None,
            files=[],
            ip=ip,
        )
        detail = resp.detail or {}
        return _share_result(request, detail.get("code", ""), "Text")

    if tool_name == "share_file":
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
        # 只取路径最后一段再净化：Agent 可能传绝对路径，不能让它影响落盘目录结构
        safe_name = await sanitize_filename(
            filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        )
        expire_value, expire_style = _parse_expire(arguments)
        upload = UploadFile(
            filename=safe_name,
            file=io.BytesIO(content),
            size=len(content),
            headers=Headers({"content-type": content_type}),
        )
        resp = await share_file(
            expire_value=expire_value,
            expire_style=expire_style,
            remark="",
            access_code="",
            file=upload,
            files=[],
            ip=ip,
        )
        detail = resp.detail or {}
        return _share_result(request, detail.get("code", ""), safe_name)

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
                -32600,
                "Invalid Request",
            ),
            status_code=400,
        )

    request_id = message.get("id")
    method = message["method"]
    # 通知类消息（无 id）按协议回 202，不产生 JSON-RPC 响应体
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
                # 业务拒绝（类型白名单 / 超大小 / 过期策略非法）→ tool error，
                # 让模型看到原因后自行修正参数重试
                result = {
                    "content": [{"type": "text", "text": str(exc.detail)}],
                    "isError": True,
                }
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
