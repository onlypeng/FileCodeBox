# MCP 接入

FileCodeBox 暴露一个 **MCP（Model Context Protocol）** 端点，让 AI Agent / CLI 通过结构化协议
操作站点：创建分享、建收件箱并投递、建临时房间。无需打开网页或手拼 HTTP 表单。

典型用法：让助手把一段文字或一个文件发到你的 FileCodeBox，或用你的投件码投递文件，
它拿到取件码/链接后再转述给你。

## 端点

| 项 | 值 |
|---|---|
| 地址 | `POST /mcp` |
| 传输 | Streamable HTTP（无状态） |
| 协议 | JSON-RPC 2.0 |
| 会话 | 无（每请求独立，不发 SSE、不保持连接） |
| 客户端发现 | `initialize` / `ping` / `tools/list` 始终匿名可用 |

无状态是刻意选择：工具都是一次性的，没有服务端推送与长任务进度，会话只带来连接粘性与回收负担。

## 后台配置：MCP 接入分组

后台「系统设置 → MCP 接入」独立分组提供全部控制项：

| 配置项 | 说明 |
|---|---|
| `mcpEnabled` | 总开关。关闭后 `tools/list` 为空、所有 `tools/call` 返回 403。 |
| 独立接入口令 | 管理员点「生成新口令」获得 `fcb_mcp_...` 的 Bearer Token，**明文只显示一次**，服务端只存哈希。重新生成/撤销会立即作废旧口令。 |
| `mcpAllowShare` / `mcpAllowCollection` / `mcpAllowRoom` | 能力授权。关闭的能力对应工具既不出现在 `tools/list`，调用也返回 403。 |
| `mcpIpWhitelist` | 仅约束 `tools/call`，逗号分隔，支持精确 IP 与 CIDR（如 `127.0.0.1, 10.0.0.0/8`），空 = 不限。 |
| `mcpRateLimitPerMinute` | 每 IP 每分钟调用上限，进程内 60 秒滑动窗口，0 = 不限；超限返回 429。 |
| `mcpRequireToken` | **旧版兜底策略**，仅当未配置独立口令时生效：1 = 必须管理员令牌，0 = 跟随「允许游客上传」。 |

多实例部署时，进程内限流各自计数；如需全局限速请在网关层统一配置。

## 权限模型

`tools/call` 的准入按顺序检查：总开关 → IP 白名单 → 限流 → 凭据 → 能力。

- **配置了独立接入口令**（推荐）：必须带 `Authorization: Bearer fcb_mcp_xxx`，或管理员 JWT。
  网页游客策略不再放行。这样即使 Agent 凭据泄露，也只能调 MCP 工具，拿不到后台权限。
- **未配置独立口令**：回退旧策略——`mcpRequireToken=1` 要管理员 JWT；否则跟随 `openUpload`
  （允许游客上传时匿名可调）。

鉴权失败返回 HTTP 401/403/429（JSON-RPC error code `-32001` / `-32003`），
参数或业务校验失败返回 `isError: true` 的 tool error——两者刻意分开，让 Agent 知道
该去补凭据还是改参数。

## 工具

| 工具 | 作用 | 必填参数 | 可选参数 |
|---|---|---|---|
| `share_text` | 分享一段文本 | `text` | `expire_style`、`expire_value` |
| `share_file` | 分享一个文件（Base64 内容） | `filename`、`content_base64` | `content_type`、`expire_style`、`expire_value` |
| `create_collection` | 创建收件箱，返回管理码/投件码/取件码 | — | `title`、`description`、`max_files`、`delivery_count`、`expire_style`、`expire_value` |
| `deliver_to_collection` | 用投件码向收件箱投递文件 | `delivery_code`、`filename`、`content_base64` | `content_type`、`uploader_name` |
| `create_room` | 创建临时房间（聊天+文件+P2P） | — | `title`、`expire_style`、`expire_value`、`max_members`、`save_messages`、`cache_enabled` |

- `expire_style`：`day` / `hour` / `minute` / `forever`；房间额外支持 `count`。
  收件箱整箱不支持 `count`（存活期必须有时间维度）。
- `create_collection` 返回的**管理码是唯一管理凭证**，请单独保存，只发给需要管理的人。
- `create_room` 的创建者没有额外特权：服务端不记创建者身份，也不下发 owner 凭证。

## 调用示例

发现能力（无需凭据）：

```bash
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

带独立口令创建文本分享：

```bash
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer fcb_mcp_xxx' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call",
       "params":{"name":"share_text","arguments":{"text":"来自 Agent 的问候"}}}'
```

响应里的 `result.structuredContent` 含 `code` / `url` / `markdown`，可直接转述给用户。

## 客户端配置

把生成的令牌填进 `Authorization`，粘贴到 MCP 客户端配置（后台页面也提供可复制的示例）：

```json
{
  "mcpServers": {
    "filecodebox": {
      "url": "https://你的域名/mcp",
      "headers": { "Authorization": "Bearer fcb_mcp_xxx" }
    }
  }
}
```

## 安全约束

- **拒绝跨站浏览器请求**：`/mcp` 面向本机 Agent/CLI，`Sec-Fetch-Site: cross-site`
  或 Origin 与 Host 不符的 POST 一律 403，避免任意网页借用户浏览器向本机写文件。
- **请求体上限**：按 `uploadSize` 换算（Base64 膨胀 4/3 再加信封余量），超限 413。
- **不返回 owner_token**：撤销凭证不进聊天记录；需要撤销请走网页。
