# 开放接口（健康检查 / 公共配置）

这三个端点是**给机器用的**：探针、脚本、第三方客户端。页面自身用的是 `POST /`，
两者读同一份配置，不会出现「页面显示的」和「脚本拿到的」不一致。

## 端点总览

| 方法与路径 | 用途 | 鉴权 |
| --- | --- | --- |
| `GET /health` | 健康检查 / 版本探针 | 无 |
| `GET /api/v1/config` | 公共配置 + 能力与上限描述 | 无 |
| `POST /` | 旧版公共配置（前端首屏在用，保持兼容） | 无 |
| `POST /mcp` | MCP 接入（见 [MCP 接入](/guide/mcp)） | 独立口令或管理员令牌 |

::: warning 只读且无敏感信息
三个公开端点都不会返回密钥类配置。TURN 凭据只公开 `urls`，账号密码仅在加入实时房间后
由 WebSocket 信令下发；`admin_token`、S3 密钥、数据库连接串一律不下发。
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

- **数据库可用**：HTTP `200`。
- **数据库不可用**：HTTP `503`，`status` 为 `degraded`，`database` 为 `false`。

状态码是有意义的：编排系统只看状态码，如果数据库挂了还回 200，容器会被判定健康、
永远不会被重启。

只用一条 `SELECT 1` 探活，不做磁盘扫描或存储后端连通性检查——探针是高频调用，
深度检查会把「一次慢 IO」放大成「容器被反复重启」。

Docker Compose 示例：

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

- `config` 与 `POST /` 的 `detail` **完全同形**（同一个构造点），字段名沿用前端口径。
- `meta` 只描述「有没有这个能力」和「上限多少」，供客户端决定走哪条路径，
  不必去猜字段含义。

::: tip 该用哪个
浏览器首屏、老脚本继续用 `POST /`；新接入的客户端用 `GET /api/v1/config`，
多拿一份 `meta`，并且能靠 `version` 做兼容判断。
:::

## 版本号从哪来

源码布局下 `server/VERSION` 文件是唯一事实来源（`server/core/version.py` 读取）；
独立产物布局（`dist/` 或镜像 `/app`）下该文件位于产物根。
`/health`、`/api/v1/config` 的 `meta.version`、MCP 的 `serverInfo.version` 都取它，
改版本只改一个文件、重启服务即生效。

文件缺失或读不出来时回退为 `0.0.0-dev`——宁可显示「未知版本」，
也不要因为一个展示字段把服务启动搞挂。
