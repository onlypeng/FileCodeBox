"""MCP 接入回归测试：能力裁剪、独立令牌、IP 白名单、限流与三类工具。"""
import base64

import pytest
from core.settings import settings

TOOLS = {
    "share_text", "share_file", "create_collection",
    "deliver_to_collection", "create_room",
}


def _saved() -> dict:
    keys = [
        "mcpEnabled", "mcpAccessTokenHash", "mcpRequireToken",
        "mcpAllowShare", "mcpAllowCollection", "mcpAllowRoom",
        "mcpIpWhitelist", "mcpRateLimitPerMinute", "openUpload",
    ]
    return {k: getattr(settings, k, None) for k in keys}


@pytest.fixture(autouse=True)
def _restore_settings():
    """每个用例前后恢复 MCP 相关配置，避免污染其他测试。"""
    before = _saved()
    yield
    for k, v in before.items():
        if v is None:
            settings.user_config.pop(k, None)
        else:
            settings.__setattr__(k, v)
    import apps.base.mcp as m
    m._rate_buckets.clear()


async def _mcp(client, method, params=None, request_id=1, token=None):
    payload = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        payload["params"] = params
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return await client.post("/mcp", json=payload, headers=headers)


async def _call(client, name, arguments=None, token=None, request_id=1):
    return await _mcp(client, "tools/call", {"name": name, "arguments": arguments or {}}, request_id, token)


async def _tool_names(client):
    resp = await _mcp(client, "tools/list")
    assert resp.status_code == 200, resp.text
    return {t["name"] for t in resp.json()["result"]["tools"]}


def _result(resp):
    body = resp.json()
    assert "error" not in body, body
    import json
    return json.loads(body["result"]["content"][0]["text"])


@pytest.mark.asyncio
async def test_default_all_five_tools_exposed(client):
    settings.__setattr__("mcpRequireToken", 0)
    settings.__setattr__("mcpAccessTokenHash", "")
    settings.__setattr__("openUpload", 1)
    assert await _tool_names(client) == TOOLS


@pytest.mark.asyncio
async def test_capability_switches_prune_tool_list(client):
    settings.__setattr__("mcpAllowCollection", 0)
    settings.__setattr__("mcpAllowRoom", 0)
    names = await _tool_names(client)
    assert names == {"share_text", "share_file"}
    settings.__setattr__("mcpAllowShare", 0)
    settings.__setattr__("mcpAllowCollection", 1)
    assert await _tool_names(client) == {"create_collection", "deliver_to_collection"}


@pytest.mark.asyncio
async def test_master_switch_blocks_calls(client):
    settings.__setattr__("mcpEnabled", 0)
    assert await _tool_names(client) == set()
    resp = await _call(client, "share_text", {"text": "x"})
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_dedicated_token_required_and_verified(client):
    from core.utils import hash_password
    token = "fcb_mcp_" + "a" * 32
    settings.__setattr__("mcpAccessTokenHash", hash_password(token))
    settings.__setattr__("openUpload", 1)  # 游客可传也不再放行

    resp = await _call(client, "share_text", {"text": "no token"})
    assert resp.status_code == 401, resp.text

    resp = await _call(client, "share_text", {"text": "bad token"}, token="fcb_mcp_wrong")
    assert resp.status_code == 401, resp.text

    # 正确口令可调用（分享链路本身也要通过）
    resp = await _call(client, "share_text", {"text": "hello mcp", "expire_style": "day"}, token=token)
    assert resp.status_code == 200, resp.text
    data = _result(resp)
    assert data["code"] and data["url"] and data["markdown"]


@pytest.mark.asyncio
async def test_capability_disabled_rejects_call_even_with_token(client):
    from core.utils import hash_password
    token = "fcb_mcp_" + "b" * 32
    settings.__setattr__("mcpAccessTokenHash", hash_password(token))
    settings.__setattr__("mcpAllowRoom", 0)
    resp = await _call(client, "create_room", {"title": "x"}, token=token)
    assert resp.status_code == 403, resp.text


@pytest.mark.asyncio
async def test_ip_whitelist(client):
    settings.__setattr__("mcpAccessTokenHash", "")
    settings.__setattr__("mcpRequireToken", 0)
    settings.__setattr__("openUpload", 1)
    settings.__setattr__("mcpIpWhitelist", "203.0.113.7")
    resp = await _call(client, "share_text", {"text": "x"})
    assert resp.status_code == 403, resp.text
    settings.__setattr__("mcpIpWhitelist", "127.0.0.1, 203.0.113.0/24")
    resp = await _call(client, "share_text", {"text": "x"})
    assert resp.status_code == 200, resp.text


@pytest.mark.asyncio
async def test_rate_limit(client):
    settings.__setattr__("mcpAccessTokenHash", "")
    settings.__setattr__("mcpRequireToken", 0)
    settings.__setattr__("openUpload", 1)
    settings.__setattr__("mcpRateLimitPerMinute", 1)
    first = await _call(client, "share_text", {"text": "first"})
    assert first.status_code == 200, first.text
    second = await _call(client, "share_text", {"text": "second"})
    assert second.status_code == 429, second.text


@pytest.mark.asyncio
async def test_collection_and_room_tools(client):
    settings.__setattr__("mcpAccessTokenHash", "")
    settings.__setattr__("mcpRequireToken", 0)
    settings.__setattr__("openUpload", 1)

    resp = await _call(client, "create_collection", {"title": "MCP 收件箱", "max_files": 3})
    assert resp.status_code == 200, resp.text
    box = _result(resp)
    assert box["collection_code"] and box["delivery_code"] and box["retrieve_code"]

    payload = base64.b64encode(b"delivered by agent").decode()
    resp = await _call(client, "deliver_to_collection", {
        "delivery_code": box["delivery_code"],
        "filename": "note.txt",
        "content_base64": payload,
        "uploader_name": "agent",
    })
    assert resp.status_code == 200, resp.text
    assert _result(resp)["filename"] == "note.txt"

    resp = await _call(client, "create_room", {"title": "MCP 房间"})
    assert resp.status_code == 200, resp.text
    assert _result(resp)["room_code"]


@pytest.mark.asyncio
async def test_admin_token_generate_and_revoke(client, admin_token):
    headers = {"Authorization": f"Bearer {admin_token}"}
    resp = await client.post("/admin/mcp/token", headers=headers)
    assert resp.status_code == 200, resp.text
    token = resp.json()["detail"]["token"]
    assert token.startswith("fcb_mcp_")

    status = await client.get("/admin/config/get", headers=headers)
    assert status.status_code == 200, status.text
    detail = status.json()["detail"]
    assert detail["mcpAccessTokenHash"] == "******"
    assert token not in status.text

    resp = await client.delete("/admin/mcp/token", headers=headers)
    assert resp.status_code == 200, resp.text
    status = await client.get("/admin/config/get", headers=headers)
    assert status.json()["detail"]["mcpAccessTokenHash"] in ("", None)
