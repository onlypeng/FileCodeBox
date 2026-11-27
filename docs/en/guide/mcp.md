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

When a token is required (either "MCP access requires a token" is enabled in the admin
panel, or anonymous uploads are disabled with `openUpload=0`), add the admin token:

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

- **Two independent triggers, OR-ed together**:
  - `openUpload=0` (anonymous uploads off) — a site-wide policy that MCP follows;
  - `mcpRequireToken=1` (admin panel → System settings → Access & security) — **MCP only**;
    the web UI still accepts anonymous uploads. Useful when colleagues upload freely from the
    browser but programmatic agents must identify themselves.
- **When a token is required**, `tools/call` must carry
  `Authorization: Bearer <admin_token>`; missing or invalid always returns `401`.
  The legacy path (anonymous uploads disabled only) keeps returning **`403`** on a missing
  token — `403` means "this site's policy says no, retrying won't help", while `401` means
  "your credential is wrong and can be fixed".
- **`initialize` and `tools/list` are always anonymous.** Otherwise a client could not even
  discover which tools exist, and therefore could not tell the user to configure a token.
  Auth applies only to `tools/call`, the only method that writes data.
- **When the setting cannot be read, a token is *not* required** (the default is `0`).
  Guessing "required" on a config read error would lock every agent out, and that failure is
  far harder to notice than one missing restriction.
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
