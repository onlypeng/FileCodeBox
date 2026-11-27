# Public Endpoints (Health / Config)

These endpoints are **for machines**: probes, scripts, third-party clients. The web UI itself
uses `POST /`; both read the same configuration, so the page and a script never disagree.

## Endpoint overview

| Method & path | Purpose | Auth |
| --- | --- | --- |
| `GET /health` | Health / version probe | none |
| `GET /api/v1/config` | Public config + capability and limit description | none |
| `POST /` | Legacy public config (used by the SPA on first paint, kept for compatibility) | none |
| `POST /mcp` | MCP access (see [MCP Integration](/en/guide/mcp)) | admin password |

::: warning Read-only, no secrets
None of the public endpoints returns credential material. TURN credentials expose only `urls`;
the username/credential pair is delivered by WebSocket signaling after joining a room.
`admin_token`, S3 keys and database URLs are never returned.
:::

## GET /health

```json
{
  "code": 200,
  "message": "ok",
  "detail": {
    "status": "ok",
    "version": "2.9.0",
    "storage": "local",
    "theme": "themes/2024",
    "database": true
  }
}
```

- **Database reachable**: HTTP `200`.
- **Database unreachable**: HTTP `503`, `status` is `degraded`, `database` is `false`.

The status code matters: orchestrators only look at it. Returning `200` while the database is
gone marks a broken container as healthy, so it never gets restarted.

The probe runs a single `SELECT 1`. It deliberately does not scan disks or test every storage
backend — a probe is called frequently, and deep checks turn one slow I/O into a restart loop.

Docker Compose example:

```yaml
services:
  filecodebox:
    image: onlypeng/filecodebox:latest
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:12345/health').status == 200 else 1)"]
      interval: 30s
      timeout: 5s
      retries: 3
      start_period: 20s
```

## GET /api/v1/config

```json
{
  "code": 200,
  "message": "ok",
  "detail": {
    "config": { "name": "FileCodeBox", "uploadSize": 104857600, "...": "..." },
    "meta": {
      "version": "2.9.0",
      "api": {
        "legacy_config": "/",
        "public_config": "/api/v1/config",
        "health": "/health",
        "mcp": "/mcp"
      },
      "features": {
        "chunk_upload": true,
        "guest_upload": true,
        "admin_address_visible": false,
        "admin_entry_visible": true,
        "expiration_modes": ["day", "hour", "minute", "forever", "count"],
        "collection": true,
        "room": true,
        "media_share": true,
        "mcp": true
      },
      "limits": {
        "upload_size": 104857600,
        "upload_chunk_size": 5,
        "max_send_files": 20,
        "max_text_length": 200000,
        "code_length": 6
      }
    }
  }
}
```

- `config` is **identical in shape** to the `detail` of `POST /` — they come from one builder
  function, so a new field can never appear in only one of them.
- `meta` only says whether a capability exists and what the limits are, so clients can pick a
  code path without guessing field semantics.

::: tip Which one should I use?
The SPA and older scripts keep using `POST /`. New clients should use `GET /api/v1/config` to
get `meta` as well, and can use `version` for compatibility checks.
:::

## Where the version comes from

The `VERSION` file at the repository root is the single source of truth (read by
`core/version.py`). `/health`, `meta.version` on `/api/v1/config`, and MCP's
`serverInfo.version` all read it — bump one file and restart.

If the file is missing or unreadable the value falls back to `0.0.0-dev`: showing an unknown
version beats failing startup over a display-only field.
