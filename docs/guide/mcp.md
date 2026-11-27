# MCP 接入

FileCodeBox 暴露一个 **MCP（Model Context Protocol）** 端点，让 AI Agent 直接创建取件码，
不必打开网页、也不必自己拼 HTTP 表单。

典型用法：让助手把一段文字或一个文件发到你的 FileCodeBox，它返回取件码和分享链接，
再转述给你。

## 端点形态

| 项 | 值 |
|---|---|
| 地址 | `POST /mcp` |
| 传输 | Streamable HTTP（无状态） |
| 协议 | JSON-RPC 2.0 |
| 会话 | 无（每个请求独立，不发 SSE、不保持连接） |

无状态是刻意选择：本服务只暴露一次性工具，没有服务端推送与长任务进度，
引入会话只会带来连接粘性与内存回收问题。

## 支持的工具

| 工具 | 作用 | 必填参数 | 可选参数 |
|---|---|---|---|
| `share_text` | 分享一段文本 | `text` | `expire_style`、`expire_value` |
| `share_file` | 分享一个文件（Base64 编码内容） | `filename`、`content_base64` | `content_type`、`expire_style`、`expire_value` |

- `expire_style`：`day` / `hour` / `minute` / `forever` / `count`，默认 `day`
- `expire_value`：数值，默认 `1`
- 返回结构：`{ code, name, url, markdown }`，其中 `url` 是可直接打开的取件链接，
  `markdown` 是已转义好文件名的 Markdown 链接

## 客户端配置

以支持 MCP 的客户端为例，添加一个 HTTP 类型的服务器：

```json
{
  "mcpServers": {
    "filecodebox": {
      "type": "http",
      "url": "http://<服务器地址>:12345/mcp"
    }
  }
}
```

需要持令牌调用时（后台开启「MCP 接入强制要求令牌」，或关闭了游客上传 `openUpload=0`），
在配置里带上管理员令牌：

```json
{
  "mcpServers": {
    "filecodebox": {
      "type": "http",
      "url": "http://<服务器地址>:12345/mcp",
      "headers": { "Authorization": "Bearer <admin_token>" }
    }
  }
}
```

## 鉴权与边界

- **鉴权有两种触发方式，取「或」**：
  - `openUpload=0`（关闭游客上传）——整站策略，MCP 跟随；
  - `mcpRequireToken=1`（后台「系统设置 → 接入与安全」）——**只约束 MCP**，
    网页端仍可匿名上传。适合「网页给同事随便传，Agent 进来必须过一道」的场景。
- **被要求持令牌时**：`tools/call` 必须带 `Authorization: Bearer <admin_token>`，
  缺失或无效一律返回 `401`。但「只关闭了游客上传、没开本开关」这条路径保留历史行为：
  缺令牌回 **`403`**——`403` 表达「本站策略不开放」，重试无用；`401` 表达「凭证不对」，
  可以修。
- **`initialize` 与 `tools/list` 始终匿名可用**：否则客户端连「有哪些工具」都发现不了，
  也就无法提示用户去配令牌。鉴权只作用在真正写数据的 `tools/call` 上。
- **开关读不到时按「不需要令牌」处理**（配置项默认 0）：宁可保持升级前的行为，
  也不要在配置读取异常时把所有 Agent 直接锁在门外。
- **请求体上限**取 `min(64MB, uploadSize × 4/3 + 256KB)`：Base64 会让体积膨胀约 4/3，
  所以按文件上限换算后再留余量。超限返回 `413`。
- **不返回 `owner_token`**：它是「撤销这条分享」的凭证，一旦进入聊天记录就等于
  把撤销权限扩散出去。需要撤销请到网页的「我的记录」里操作。
- **拒绝跨站浏览器请求**：带 `Origin` 且与本服务不同源、或 `Sec-Fetch-Site: cross-site`
  的请求一律 `403`，避免任意网页借用户浏览器往本机写文件。
- **错误分两类**：鉴权失败回 HTTP 4xx；参数类错误（文件名非法、内容不是合法 Base64、
  过期策略不合法、文件类型不在白名单）以 `isError: true` 的 tool 结果返回，模型可据此
  修正参数后重试。

## 手工验证

```bash
# 1) 握手：确认协议版本与能力
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'

# 2) 看有哪些工具
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'

# 3) 发一段文本
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"share_text","arguments":{"text":"hello"}}}'
```
