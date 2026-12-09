# Configuration Guide

Settings come from two places: `DEFAULT_CONFIG` in `core/settings.py` (factory defaults)
and the override stored in the database. **Change them from Admin → Settings** — saving
writes the DB and hot-reloads the running process, no restart needed.
Editing the DB directly is only for initial provisioning.

::: warning Keys that need a restart
`serverHost` / `serverPort` / `serverWorkers` are startup arguments; restart after changing.
`redisUrl` and the `db*` keys are **rejected** on save (HTTP 400) when the value actually
changes — the subscription connection and the pool cannot be hot-swapped. Set them via
environment variables and restart.
:::

## Site & appearance

| Key | Type | Default | Description |
|---|---|---|---|
| `name` | string | `驿码 - FileCodeBox` | Site name in the page title and navbar |
| `description` | string | `开箱即用的文件快传系统` | Site description (SEO) |
| `keywords` | string | `FileCodeBox, 驿码, ...` | Site keywords (SEO) |
| `notify_title` / `notify_content` | string | `系统通知` / welcome text | Top banner title and body; HTML allowed |
| `page_explain` | string | legal notice | Footer notice text |
| `robotsText` | string | `User-agent: *\nDisallow: /` | robots.txt content |
| `showAdminEntry` | int | `1` | Show the "Admin Panel" icon entry at the bottom of the home page (1 = yes). Hides the entry only — auth is unchanged, `/#/login` still works |
| `showAdminAddr` | int | `0` | Legacy field with no reader; kept for compatibility only. Use `showAdminEntry` |
| `opacity` | float | `0.9` | Background image opacity (0–1) |
| `background` | string | `""` | Site-wide background image URL shared by all pages; empty = default gradient |
| `glassEffect` | int | `1` | How cards adapt to the background: `0` = solid cards; `1` = frosted glass (translucent + blur); `2` = translucent (no blur) |
| `glassBlur` | int | `12` | Blur radius in px (1–30), only used when `glassEffect=1` |
| `glassOpacity` | float | `0.82` | Card opacity; admin UI allows 0.7–1, lower values show more background. The frontend renders a 0.7 minimum for text readability. Only used when `glassEffect≠0` |
| `themesSelect` / `themesChoices` | string / list | `themes/2024` / two built-in themes | Legacy theme picker; **not used by the dist build**, kept for compatibility |
| `spaTheme` | string | `light` | Default SPA theme: `light` / `dark` / `enterprise`, written by the theme module |

## Upload

| Key | Type | Default | Description |
|---|---|---|---|
| `openUpload` | int | `1` | Allow uploads (0 = admin only) |
| `uploadSize` | int | `104857600` | Per-file limit in **bytes**, default 100MB |
| `fileTypeWhitelist` | string | `""` | Comma-separated extensions (`jpg,png,pdf`); empty = unrestricted |
| `fileMagicCheck` | int | `1` | Verify that the file header matches the extension (1 = on). Only known types are checked and unknown extensions pass through, so workflows that rename files on purpose can switch it off |
| `expireStyle` | list | `day,hour,minute,forever,count` | Expiry modes offered to uploaders |
| `maxTextLength` | int | `200000` | Max **characters** for a text share or remark |
| `uploadMinute` | int | `1` | Upload rate-limit window (minutes) |
| `uploadRateLimitCount` | int | `10` | Uploads allowed per IP inside that window |
| `maxSendFiles` | int | `20` | Files per send operation |
| `maxMultiFileCount` | int | `20` | Records per multi-file share |
| `codeLength` | int | `6` | Pickup code length (4–12); shared by file, inbox and room codes |

### Chunked upload

| Key | Type | Default | Description |
|---|---|---|---|
| `enableChunk` | int | `0` | Enable chunked upload (1 = on) |
| `uploadChunkSize` | int | `5` | Chunk size in **MB**, only when chunking is on |
| `chunkExpireHours` | int | `24` | Hours before an unfinished chunk session is garbage-collected |

Chunked upload resumes from the current page only: `uploadId` + uploaded chunk indices +
the `File` object live in page memory. A refresh loses the `File` and forces a re-upload;
only an explicit abandon or leaving the page rolls back the consumed delivery quota.

## Expiry & cleanup

| Key | Type | Default | Description |
|---|---|---|---|
| `expiredRetentionStyle` | string | `day` | Unit for retention after expiry: `day` / `hour` / `minute` / `forever` |
| `expiredRetentionValue` | int | `1` | Retention amount; `forever` = never auto-clean, files accumulate |

Retention covers all three record kinds (file shares, inboxes, rooms); the background
task deletes records and physical files together. `forever` is an escape hatch: the
cleanup loop exits immediately, so disk usage only grows and you must prune it yourself.

## Security

| Key | Type | Default | Description |
|---|---|---|---|
| `admin_token` | string | `FileCodeBox2023` | Admin password; **forced change on first login** |
| `adminSessionExpireDays` | int | `30` | Admin token lifetime in days (1–365). Applies to newly issued tokens only; sessions already logged in run out their original lifetime |
| `mcpRequireToken` | int | `0` | Legacy MCP auth fallback, used only when no dedicated token is configured. `0` = follow the "anonymous uploads" policy; `1` = require an admin token (`initialize` / `tools/list` stay anonymous) |
| `mcpEnabled` | int | `1` | MCP master switch. `0` = empty `tools/list` and all `tools/call` return 403 |
| `mcpAccessTokenHash` | str | `""` | pbkdf2 hash of the dedicated MCP token (generated in admin, plaintext shown once; masked as `******` in config/get). Empty = fall back to legacy policy |
| `mcpAllowShare` | int | `1` | Authorize `share_text` / `share_file` tools |
| `mcpAllowCollection` | int | `1` | Authorize `create_collection` / `deliver_to_collection` tools |
| `mcpAllowRoom` | int | `1` | Authorize the `create_room` tool |
| `mcpIpWhitelist` | str | `""` | IP allowlist for MCP `tools/call`, comma-separated with CIDR support; empty = unrestricted |
| `mcpRateLimitPerMinute` | int | `0` | Per-IP MCP call limit per minute (in-process sliding window), `0` = unlimited |
| `errorMinute` | int | `1` | Wrong-pickup-code rate-limit window (minutes) |
| `errorCount` | int | `10` | Wrong attempts allowed in that window |
| `auditLogRetentionDays` | int | `90` | Audit log retention in days (0 = never prune) |
| `trustedProxies` | string | `""` | Comma-separated trusted proxy IPs; required behind Nginx or you log the proxy IP |
| `cors_origins` | string | `http://localhost:5173,...` | CORS allowlist; empty for same-origin production |

Password storage details (PBKDF2, sensitive-value encryption, placeholder write-back) are
in [Security](/en/guide/security).

### Virus scanning (optional)

Off by default with zero overhead until a hook is set. When enabled, every upload calls an
external scanner after the file lands on disk.

| Key | Type | Default | Description |
|---|---|---|---|
| `virusScanEnabled` | bool | `false` | Master switch |
| `virusScanHook` | string | `""` | Command or HTTP endpoint, see below |
| `virusScanTimeoutSec` | int | `30` | Per-scan timeout (1–300 s) |
| `virusScanFailOpen` | bool | `true` | When the scanner is unavailable: `true` = allow + warn, `false` = reject the upload |

```bash
# Command form: {file} is replaced by the staged path; exit 0 = clean, 1 = infected
clamscan --no-summary {file}

# HTTP form: POST the file bytes, expect {"infected": true, "reason": "..."}
https://scan.example.com/check
```

::: tip Why fail-open is the default
Scanning is an auxiliary control; a flaky scanner should not take the whole upload feature
down. Set it to `false` when security must win over availability, accepting that uploads
fail entirely while the scanner is unreachable.
:::

## Storage

| Key | Type | Default | Description |
|---|---|---|---|
| `file_storage` | string | `local` | Backend: `local` / `s3` / `onedrive` / `webdav` / `opendal` |
| `storage_path` | string | `""` | Local directory; empty = `data/storage` |

Backend credentials (`s3_*`, `onedrive_*`, `webdav_*`, `opendal_*`) are documented in
[Storage](/en/guide/storage).

## Inbox

| Key | Type | Default | Description |
|---|---|---|---|
| `maxCollectionFiles` | int | `100` | Hard cap on files per inbox |
| `collectionDefaultMaxFiles` | int | `20` | Default file cap when creating |
| `collectionDefaultExpireDays` | int | `7` | Default lifetime in days when creating |

## Direct transfer & rooms

| Key | Type | Default | Description |
|---|---|---|---|
| `directRelayEnabled` | int | `1` | Server relay toggle (1 = on); off means P2P only |
| `directRelaySpeedLimit` | int | `0` | Relay speed limit in KB/s (0 = unlimited) |
| `directRelayChunkSize` | int | `64` | Relay chunk size in KB (16–256). An encrypted frame is chunk + ~40B; gateways often cap at 256KB, so do not max it out |
| `directMaxRelaySize` | int | `0` | Max size of a single relayed file in MB (0 = unlimited); P2P is not affected |
| `directTurnServers` | list | `[]` | WebRTC TURN list for symmetric-NAT fallback |
| `defaultMaxMembers` | int | `10` | Default room member cap (0 = unlimited); a room may pick 1..this |
| `mediaDefaultQuality` | string | `auto` | Default shared-stream quality: `low` / `sd` / `hd` / `auto` |

```json
// One entry of directTurnServers
[{ "urls": "turn:host:3478?transport=udp", "username": "xxx", "credential": "yyy" }]
```

### Room file cache

The room's server cache stages files on local disk so late joiners can fetch them without
the sender being online.

| Key | Type | Default | Description |
|---|---|---|---|
| `roomCacheEnabled` | int | `1` | Allow staging room files on the server; off means P2P multi-source only |
| `roomCacheDefaultHours` | int | `72` | Default retention in hours (0 = follow the room lifetime) |
| `roomCacheMaxSize` | int | `100` | Per-file cap in MB (0 = unlimited) |
| `roomCacheRoomQuota` | int | `500` | Per-room quota in MB (0 = unlimited); over quota rejects new uploads, released as files expire |

Source priority is fixed: **online holder that already downloaded (P2P) > server cache >
no source**. Users who already hold a copy are never asked again whether to serve it,
which is what prevents duplicate prompts.

The gear icon ("Room settings") in the room header collects all visitor-side settings:
**My nickname**, the **prompt for existing files** switch, and **Reset download reminders**.
These are per-browser preferences, not admin settings, and are never synced across devices.

Late joiners get **no automatic prompt by default** — files simply appear in the cached file
list. Once prompts are enabled, each file is offered only once: a "room code + file ID" record
is kept locally so refreshing or re-joining never asks again. "Reset download reminders" clears
that room's records so the next join offers the files once more.

## Global quota

| Key | Type | Default | Description |
|---|---|---|---|
| `globalStorageQuotaMB` | int | `0` | Global quota in MB (0 = unlimited). Counts file-share records plus the room cache directory |

Exceeding the quota **does not block uploads** — the panel keeps warning and shows the
ratio. Set a value if anonymous uploads are open, otherwise the disk fills up silently.

## Outbound links

| Key | Type | Default | Description |
|---|---|---|---|
| `shareDomain` | string | `""` | Site address used to build share/pickup links (download URL, QR code, wget command), e.g. `https://share.example.com`; empty = current origin |
| `wsBaseUrl` | string | `""` | Dedicated WebSocket origin. Set it when a CDN/edge layer drops `Upgrade`; empty = same origin |

`shareDomain` only affects outbound share links; API calls still use the real origin.
`wsBaseUrl` only affects WebSockets; HTTP still goes through the CDN. Both are delivered at
runtime with the public config, so a page refresh applies them. Setup and troubleshooting
are in [Getting Started](/en/guide/getting-started).

## Server & database

| Key | Type | Default | Description |
|---|---|---|---|
| `serverHost` | string | `0.0.0.0` | Bind address (restart) |
| `serverPort` | int | `12345` | Port (restart) |
| `serverWorkers` | int | `1` | Worker processes (restart). **Keep 1** unless the multi-instance prerequisites hold |
| `redisUrl` | string | `""` | Redis URL for multi-instance coordination; empty = single instance. Restart required |
| `dbType` | string | `sqlite` | `sqlite` / `postgres` / `mysql`; SQLite is single-writer, single process only |
| `dbHost` / `dbPort` | string / int | `127.0.0.1` / `0` | Port 0 means the type default (postgres 5432 / mysql 3306) |
| `dbUser` / `dbPassword` | string | `""` | Database credentials |
| `dbName` | string | `filecodebox` | Database name |
| `dbSchema` | string | `public` | PostgreSQL schema; ignored elsewhere |

`redisUrl` and the `db*` keys are **deliberately not hot-editable**: the admin panel posts
the *entire* config object back, so the backend only rejects a request when a value truly
changed, otherwise touching one unrelated switch would break the whole form. Inject these
through `REDIS_URL`, `DB_TYPE`, etc. and restart.

### Switching databases

Resolution order for connection settings: **system env vars → `.env` in the repo root →
in-database config → code defaults**. You must use one of the first two; editing the admin
panel alone can never switch databases: `dbType` itself lives in the database, and "which
database to connect to" has to be decided *before* connecting. Change only the admin value
and the new database is empty, so `dbType` cannot be read and the app falls back to
`sqlite` — the process talks to MySQL this run, then silently jumps back to the SQLite
file on the next restart.

```bash
# 1) Prepare database and account. For MySQL you need an existing database;
#    locally you can deploy a portable instance with:
python .workbuddy/mysql_local.py install

# 2) Put connection settings in .env (copy .env.example)
#    DB_TYPE=mysql
#    DB_HOST=127.0.0.1
#    DB_PORT=3306
#    DB_USER=fcb
#    DB_PASSWORD=******
#    DB_NAME=filecodebox

# 3) Install a driver and restart (backend source is in server/)
pip install asyncmy     # or aiomysql (pure Python, no compiler needed)
cd server && python main.py
```

**An empty database bootstraps itself.** When the target has no `filecodes` table, startup
creates the latest schema straight from the models (`generate_schemas`) and records the 30+
historical migrations as already included. Those migrations exist to patch and migrate old
SQLite databases; they use `AUTOINCREMENT`, `PRAGMA table_info`, `?` placeholders and other
SQLite-only syntax that fails immediately on MySQL — and an empty database does not need
them. **Existing SQLite databases keep using the original migration chain unchanged.**

**Switching does not carry old data over.** SQLite data stays in `data/filecodebox.db`;
MySQL is a separate store, so the admin password, shares and rooms all start empty (files
under `data/share` become orphaned from their records). Export and migrate first if you
need to keep history.

### MySQL with Docker

The image already ships the MySQL driver (the build asserts `asyncmy` imports), so there is
**no separate MySQL image** — switching databases means changing environment variables.
`docker-compose.mysql.yml` brings the app up together with `mysql:8.0`:

```bash
cp .env.mysql.example .env.mysql      # fill in JWT_SECRET / ENCRYPTION_KEY and both MySQL passwords
docker compose -f docker-compose.mysql.yml --env-file .env.mysql up -d
```

Deliberate choices:

- `--env-file .env.mysql` is required. The `.env` next to it belongs to local development
  (`DB_HOST=127.0.0.1`); inside the container the database must be reached by the service
  name `mysql`. Keeping them apart means a missing `--env-file` fails loudly through `:?`
  instead of starting with the wrong address.
- The database port is not published to the host — it is only reachable on the compose
  network. Data lives in the named volume `fcb-mysql`.
- The app waits for the MySQL healthcheck. Initialising the data directory takes tens of
  seconds, during which the port is listening but rejects authentication; relying on restart
  retries alone floods the log with connection errors.
- First start sees an empty database and creates the full schema (see the previous section).
  On restart the table existence is checked before the DDL runs, so nothing is re-executed.

When you change the source and want to build locally, pass `--build` and set `FCB_IMAGE` to
a local tag.

### Using an existing database (app container only)

If MySQL is already running (on the host or as a standalone instance), use
`docker-compose.existing-db.yml` from the repository root to start only the application — no
MySQL container is created. The database must exist and the account needs table-creation rights.

```bash
# Local .env: JWT_SECRET / ENCRYPTION_KEY / DB_PASSWORD / DB_HOST etc.
docker compose -f docker-compose.existing-db.yml up -d
```

How to fill in the host:

- **Database on the host machine**: `DB_HOST=host.docker.internal`. Do **not** use
  `127.0.0.1` — inside the container it points to the container itself. On Linux the hostname
  is resolved via the compose `extra_hosts: host-gateway` entry.
- **Standalone / cloud database**: put its real IP or hostname in `DB_HOST` and ensure
  network reachability.
- **Another container on the same compose network**: use its service name as `DB_HOST`.

Account grants are a common pitfall. A local dev database often grants only
`fcb@localhost` and `fcb@127.0.0.1`; when the container connects via `host.docker.internal`,
MySQL sees the Docker gateway IP and reports `Access denied`. Add a grant (in production,
narrow `%` to your container subnet, e.g. `'fcb'@'172.18.%'`):

```sql
CREATE USER IF NOT EXISTS 'fcb'@'%' IDENTIFIED BY 'your-db-password';
GRANT ALL PRIVILEGES ON filecodebox.* TO 'fcb'@'%';
FLUSH PRIVILEGES;
```

If you prefer `docker run`, the equivalent is:

```bash
docker run -d --restart always -p 12345:12345 \
  -v /opt/FileCodeBox:/app/data \
  -e JWT_SECRET=... -e ENCRYPTION_KEY=... \
  -e DB_TYPE=mysql -e DB_HOST=10.0.0.5 -e DB_PORT=3306 \
  -e DB_USER=fcb -e DB_PASSWORD=****** -e DB_NAME=filecodebox \
  --name filecodebox onlypeng/filecodebox:latest
```

Existing data is preserved: startup only performs idempotent table creation and column
additions; it never clears existing rows.

### Dialect differences

Two places centralise everything database-specific — reuse them instead of hand-writing SQL:

- `core/db_compat.py:db_type()` / `param_style()` — dialect and placeholders (SQLite uses
  `?`, MySQL and PostgreSQL use `%s`; Tortoise's asyncpg client rewrites those to `$1`).
- `core/db_compat.py:column_exists()/table_exists()/index_exists()` — schema probes used by
  migrations.

Startup logs a line like `部署形态: 数据库=mysql 多进程支持=...`, which is the quickest way
to confirm which database is actually in use.

## Next steps

- [Getting Started](/en/guide/getting-started) — deploy, env vars, reverse proxy, multi-instance
- [Storage](/en/guide/storage) — backend-specific parameters
- [Security](/en/guide/security) — passwords, rate limits, allowlist, virus scanning
- [Management](/en/guide/management) — what each admin module does
