# MCP Integration

FileCodeBox exposes an **MCP (Model Context Protocol)** endpoint so AI agents can create
pickup codes directly — no browser, no hand-rolled HTTP form.

Typical flow: ask an assistant to send a note or a file to your FileCodeBox; it returns a
pickup code and a share link, then tells you about them.

## Endpoint

| Item | Value |
|---|---|
| Address | `POST /mcp` |
| Transport | Streamable HTTP (stateless) |
| Protocol | JSON-RPC 2.0 |
| Session | None (each request is independent; no SSE, no persistent connection) |

Statelessness is deliberate: this service only exposes one-shot tools, with no server push
and no long-running progress. A session would only add connection stickiness and memory
reclamation work.

## Tools

| Tool | Purpose | Required | Optional |
|---|---|---|---|
| `share_text` | Share a piece of text | `text` | `expire_style`, `expire_value` |
| `share_file` | Share a file (Base64-encoded content) | `filename`, `content_base64` | `content_type`, `expire_style`, `expire_value` |

- `expire_style`: `day` / `hour` / `minute` / `forever` / `count`, default `day`
- `expire_value`: number, default `1`
- Result shape: `{ code, name, url, markdown }` — `url` opens the pickup page directly,
  `markdown` is a ready-to-paste link with the filename already escaped

## Client configuration

For any MCP-capable client, add an HTTP server entry:

```json
{
  "mcpServers": {
    "filecodebox": {
      "type": "http",
      "url": "http://<server-host>:12345/mcp"
    }
  }
}
```

If anonymous uploads are disabled (`openUpload=0`), include an admin token:

```json
{
  "mcpServers": {
    "filecodebox": {
      "type": "http",
      "url": "http://<server-host>:12345/mcp",
      "headers": { "Authorization": "Bearer <admin_token>" }
    }
  }
}
```

## Auth and limits

- **Anonymous uploads on**: calls work without credentials. **Off**: an
  `Authorization: Bearer <admin_token>` header is required — missing returns `403`,
  invalid returns `401`.
- **Body cap** is `min(64MB, uploadSize × 4/3 + 256KB)`. Base64 inflates payloads by about
  4/3, so the cap is derived from the file limit plus headroom. Overflow returns `413`.
- **`owner_token` is never returned.** It is the credential for revoking a share; putting it
  into a chat transcript would spread revocation rights. Revoke from the web UI instead.
- **Cross-site browser requests are rejected**: a mismatched `Origin`, or
  `Sec-Fetch-Site: cross-site`, returns `403`. This stops arbitrary web pages from writing
  files to your local instance through the user's browser.
- **Two error classes**: auth failures return HTTP 4xx; parameter errors (bad filename,
  invalid Base64, invalid expiry style, file type outside the whitelist) come back as a tool
  result with `isError: true`, so the model can correct the arguments and retry.

## Manual check

```bash
# 1) Handshake: confirm protocol version and capabilities
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{}}'

# 2) List tools
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/list"}'

# 3) Share a piece of text
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"share_text","arguments":{"text":"hello"}}}'
```
