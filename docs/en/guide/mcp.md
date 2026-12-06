# MCP Integration

FileCodeBox exposes an **MCP (Model Context Protocol)** endpoint so AI agents and CLIs can
operate the site through a structured protocol: create shares, create an inbox and deliver
files into it, and open temporary rooms — no browser or hand-rolled HTTP forms needed.

Typical flow: ask an assistant to send a note or a file to your FileCodeBox, or deliver a file
to your inbox using its delivery code; it returns pickup codes and links to pass along.

## Endpoint

| Item | Value |
|---|---|
| Address | `POST /mcp` |
| Transport | Streamable HTTP (stateless) |
| Protocol | JSON-RPC 2.0 |
| Session | None (each request is independent; no SSE, no persistent connection) |
| Discovery | `initialize` / `ping` / `tools/list` are always anonymous |

Statelessness is deliberate: tools are one-shot, with no server push or long-running progress.
A session would only add connection stickiness and memory reclamation work.

## Admin setup: MCP Access group

All controls live under **System settings → MCP Access**:

| Setting | Purpose |
|---|---|
| `mcpEnabled` | Master switch. Off = empty `tools/list` and every `tools/call` returns 403. |
| Dedicated access token | Admin clicks "Generate new token" to get a `fcb_mcp_...` Bearer token. **Plaintext is shown once**; only a hash is stored. Regenerating or revoking invalidates old tokens immediately. |
| `mcpAllowShare` / `mcpAllowCollection` / `mcpAllowRoom` | Capability scopes. A disabled capability hides its tools from `tools/list` and rejects calls with 403. |
| `mcpIpWhitelist` | Applies to `tools/call` only; comma-separated exact IPs and CIDR (e.g. `127.0.0.1, 10.0.0.0/8`), empty = unrestricted. |
| `mcpRateLimitPerMinute` | Per-IP call limit, in-process 60-second sliding window, 0 = unlimited; over the limit returns 429. |
| `mcpRequireToken` | **Legacy fallback**, used only when no dedicated token is configured: 1 = admin token required, 0 = follow "allow guest uploads". |

Rate limiting is per-process; for multi-instance deployments enforce a shared limit at the gateway.

## Permission model

`tools/call` checks, in order: master switch → IP allowlist → rate limit → credential → capability.

- **Dedicated token configured** (recommended): callers must send
  `Authorization: Bearer fcb_mcp_xxx`, or a valid admin JWT. The guest-upload policy no
  longer grants access. A leaked agent token then grants only MCP tools, never admin access.
- **No dedicated token**: legacy behavior — `mcpRequireToken=1` requires an admin JWT;
  otherwise the `openUpload` policy applies (anonymous calls allowed when guest uploads are on).

Auth failures return HTTP 401/403/429 (JSON-RPC error codes `-32001` / `-32003`), while bad
arguments or business rejections return a tool result with `isError: true` — deliberately
separate so the agent knows whether to fix credentials or fix parameters.

## Tools

| Tool | Purpose | Required | Optional |
|---|---|---|---|
| `share_text` | Share a piece of text | `text` | `expire_style`, `expire_value` |
| `share_file` | Share a file (Base64 content) | `filename`, `content_base64` | `content_type`, `expire_style`, `expire_value` |
| `create_collection` | Create an inbox; returns manage/delivery/retrieve codes | — | `title`, `description`, `max_files`, `delivery_count`, `expire_style`, `expire_value` |
| `deliver_to_collection` | Deliver a file to an inbox via its delivery code | `delivery_code`, `filename`, `content_base64` | `content_type`, `uploader_name` |
| `create_room` | Create a temporary room (chat + files + P2P) | — | `title`, `expire_style`, `expire_value`, `max_members`, `save_messages`, `cache_enabled` |

- `expire_style`: `day` / `hour` / `minute` / `forever`; rooms also support `count`.
  Inboxes do not support `count` (their lifetime must be time-based).
- The **manage code** from `create_collection` is the only management credential — store it
  separately and share it only with people who must manage the inbox.
- `create_room` creators get no extra privileges: the server records no creator identity and
  issues no owner token.

## Examples

Discover capabilities (no credential needed):

```bash
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Create a text share with a dedicated token:

```bash
curl -s -X POST http://127.0.0.1:12345/mcp \
  -H 'Content-Type: application/json' \
  -H 'Authorization: Bearer fcb_mcp_xxx' \
  -d '{"jsonrpc":"2.0","id":2,"method":"tools/call",
       "params":{"name":"share_text","arguments":{"text":"Hello from an agent"}}}'
```

`result.structuredContent` contains `code` / `url` / `markdown`, ready to relay to the user.

## Client configuration

Paste the generated token into `Authorization` (the admin page also offers a copyable example):

```json
{
  "mcpServers": {
    "filecodebox": {
      "type": "http",
      "url": "https://your-domain/mcp",
      "headers": { "Authorization": "Bearer fcb_mcp_xxx" }
    }
  }
}
```

## Security notes

- **Cross-site browser requests are rejected**: `Sec-Fetch-Site: cross-site` or an `Origin`
  mismatching `Host` returns 403, stopping arbitrary pages from writing files to your local
  instance through the user's browser.
- **Body cap** is `min(64MB, uploadSize × 4/3 + 256KB)`. Base64 inflates payloads ~4/3;
  overflow returns 413.
- **`owner_token` is never returned** — revocation rights never enter chat transcripts.
  Revoke from the web UI instead.
- **Two error classes**: auth/准入 failures return HTTP 4xx; parameter errors (bad filename,
  invalid Base64, invalid expiry) return a tool result with `isError: true`.
