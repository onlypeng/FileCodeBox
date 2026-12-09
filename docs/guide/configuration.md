# 配置说明

配置有两处来源：`core/settings.py` 的 `DEFAULT_CONFIG`（出厂默认值）与数据库中的覆盖值。
**推荐在管理后台「系统设置」修改**——保存即写库并热更新到运行中的进程，不用重启。
可直接改库的场景只有部署初始化。

::: warning 需重启才生效的配置
`serverHost` / `serverPort` / `serverWorkers` 是启动参数，改完必须重启；
`redisUrl` 与 `db*` 系列改动会在保存时被明确拒绝（值为真的改变时返回 400）——
订阅连接与连接池无法热切换，请改 `.env` 或环境变量后重启。
:::

## 站点与界面

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `name` | string | `驿码 - FileCodeBox` | 站点名称，页面标题与导航栏 |
| `description` | string | `开箱即用的文件快传系统` | 站点描述（SEO） |
| `keywords` | string | `FileCodeBox, 驿码, ...` | 站点关键词（SEO） |
| `notify_title` / `notify_content` | string | `系统通知` / 欢迎信息 | 顶部公告标题与内容，支持 HTML |
| `page_explain` | string | 法律声明 | 页面底部说明文字 |
| `robotsText` | string | `User-agent: *\nDisallow: /` | robots.txt 内容 |
| `showAdminEntry` | int | `1` | 首页底部是否显示「进入后台」图标入口（1=显示）。只隐藏入口，不改变鉴权：直接访问 `/#/login` 仍可登录 |
| `showAdminAddr` | int | `0` | 历史遗留字段，无实际读取点，保留仅为兼容旧配置；请改用 `showAdminEntry` |
| `opacity` | float | `0.9` | 背景图不透明度（0~1） |
| `background` | string | `""` | 全站背景图 URL（所有页面共用），空 = 默认渐变背景 |
| `glassEffect` | int | `1` | 页面卡片如何适应背景图：`0` = 实色卡片；`1` = 磨砂玻璃（半透明 + 模糊）；`2` = 半透明（不模糊） |
| `glassBlur` | int | `12` | 磨砂模糊半径（1~30 px），仅 `glassEffect=1` 生效 |
| `glassOpacity` | float | `0.82` | 卡片不透明度；后台可调 0.7~1，值越小背景透出越多，前端为保证文字可读性按 0.7 下限渲染，仅 `glassEffect≠0` 生效 |
| `themesSelect` / `themesChoices` | string / list | `themes/2024` / 两个内置主题 | 旧版主题选择；**dist 部署不参与**，仅作兼容保留 |
| `spaTheme` | string | `light` | 前端默认主题：`light` / `dark` / `enterprise`，由主题管理模块写入 |

## 上传

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `openUpload` | int | `1` | 是否开放上传（0=关闭，仅管理员可传） |
| `uploadSize` | int | `104857600` | 单文件上限（**字节**），默认 100MB |
| `fileTypeWhitelist` | string | `""` | 扩展名白名单，逗号分隔（`jpg,png,pdf`）；空 = 不限制 |
| `fileMagicCheck` | int | `1` | 校验文件头与扩展名是否相符（1=校验）。只校验表内已知类型，未知扩展名放行；改后缀传输的业务可关闭 |
| `expireStyle` | list | `day,hour,minute,forever,count` | 允许选择的过期方式 |
| `maxTextLength` | int | `200000` | 纯文本分享/备注的最大**字符**数 |
| `uploadMinute` | int | `1` | 上传限流时间窗口（分钟） |
| `uploadRateLimitCount` | int | `10` | 窗口内单 IP 允许的上传次数 |
| `maxSendFiles` | int | `20` | 单次发件的文件数量上限 |
| `maxMultiFileCount` | int | `20` | 多文件分享记录的数量上限 |
| `codeLength` | int | `6` | 提取码位数（4~12），文件码/收件箱三码/房间码统一长度 |

### 分片上传

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `enableChunk` | int | `0` | 是否启用分片上传（1=启用） |
| `uploadChunkSize` | int | `5` | 分片大小（**MB**），仅分片开启时生效 |
| `chunkExpireHours` | int | `24` | 未完成分片会话的回收时长（小时） |

分片上传支持断点续传：进度保存在当前页面内存里（`uploadId` + 已传片号 + `File` 对象），
刷新后 `File` 无法恢复，只能重传；主动「放弃」或离开页面才回滚已扣的投递次数。

## 过期与清理

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `expiredRetentionStyle` | string | `day` | 记录过期后的保留单位：`day` / `hour` / `minute` / `forever` |
| `expiredRetentionValue` | int | `1` | 保留时长数值；`forever` = 不自动清理，文件长期占盘 |

保留期覆盖文件分享、收件箱、直连房间三类记录，到期由后台任务连同物理文件一起清理。
`forever` 是逃生阀：开启后清理循环直接退出，磁盘只增不减，需自行巡检。

## 安全管理

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `admin_token` | string | `FileCodeBox2023` | 管理员口令，**首次登录强制修改** |
| `adminSessionExpireDays` | int | `30` | 后台登录令牌有效期（天，1~365）。只影响新签发的令牌，已登录会话按签发时的有效期走完 |
| `mcpRequireToken` | int | `0` | MCP 旧版兜底鉴权，仅当未配置独立口令时生效。`0` = 跟随「允许游客上传」；`1` = 必须管理员令牌（`initialize` / `tools/list` 始终匿名可用） |
| `mcpEnabled` | int | `1` | MCP 接入总开关。`0` = `tools/list` 为空且所有 `tools/call` 返回 403 |
| `mcpAccessTokenHash` | str | `""` | MCP 独立接入口令的 pbkdf2 哈希（后台生成、明文只回一次；config/get 脱敏为 `******`）。留空 = 回退旧策略 |
| `mcpAllowShare` | int | `1` | 授权文件分享工具 `share_text` / `share_file` |
| `mcpAllowCollection` | int | `1` | 授权收件箱工具 `create_collection` / `deliver_to_collection` |
| `mcpAllowRoom` | int | `1` | 授权临时房间工具 `create_room` |
| `mcpIpWhitelist` | str | `""` | MCP `tools/call` 的 IP 白名单，逗号分隔，支持 CIDR；空 = 不限制 |
| `mcpRateLimitPerMinute` | int | `0` | 每 IP 每分钟 MCP 调用上限（进程内滑动窗口），`0` = 不限 |
| `errorMinute` | int | `1` | 取件码猜错限流窗口（分钟） |
| `errorCount` | int | `10` | 窗口内允许的猜错次数 |
| `auditLogRetentionDays` | int | `90` | 审计日志保留天数（0=不清理） |
| `trustedProxies` | string | `""` | 可信代理 IP，逗号分隔；部署在 Nginx 之后时填代理地址，否则取到的是代理 IP |
| `cors_origins` | string | `http://localhost:5173,...` | CORS 白名单；生产同源部署可留空 |

口令与密钥的存储细节（PBKDF2、敏感项加密、占位符回写）见[安全](/guide/security)。

### 病毒扫描（可选）

默认关闭，未配置钩子时零开销；启用后每个上传在落盘后回调外部扫描服务。

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `virusScanEnabled` | bool | `false` | 总开关 |
| `virusScanHook` | string | `""` | 扫描钩子，两种形态见下 |
| `virusScanTimeoutSec` | int | `30` | 单次扫描超时（1~300 秒） |
| `virusScanFailOpen` | bool | `true` | 扫描服务不可用时的策略：`true`=放行并告警，`false`=拒绝上传 |

```bash
# 命令形态：{file} 会被替换为落盘后的临时路径，返回码 0=干净 / 1=感染
clamscan --no-summary {file}

# HTTP 形态：POST 文件二进制，响应 {"infected": true, "reason": "..."}
https://scan.example.com/check
```

::: tip 为什么默认 fail-open
扫描是辅助能力，不该因为扫描服务挂了就让整个上传不可用。
对安全要求更高的场景改成 `false`，代价是扫描服务抖动期间上传全部失败。
:::

## 存储

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `file_storage` | string | `local` | 存储后端：`local` / `s3` / `onedrive` / `webdav` / `opendal` |
| `storage_path` | string | `""` | 本地存储目录，空 = `data/storage` |

各后端的连接参数（`s3_*`、`onedrive_*`、`webdav_*`、`opendal_*`）见[存储配置](/guide/storage)。

## 收件箱

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `maxCollectionFiles` | int | `100` | 单个收件箱的文件数硬上限 |
| `collectionDefaultMaxFiles` | int | `20` | 创建时的默认文件数 |
| `collectionDefaultExpireDays` | int | `7` | 创建时的默认有效期（天） |

## 直连快传与房间

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `directRelayEnabled` | int | `1` | 服务器中转开关（1=开启）；关闭后只能 P2P |
| `directRelaySpeedLimit` | int | `0` | 中转限速（KB/s，0=不限） |
| `directRelayChunkSize` | int | `64` | 中转分片大小（KB，16~256）。分片加密后单帧 ≈ 分片+40B，网关常见上限 256KB，取值别顶满 |
| `directMaxRelaySize` | int | `0` | 单个中转文件的体积上限（MB，0=不限）；P2P 直连不受此限 |
| `directTurnServers` | list | `[]` | WebRTC TURN 列表，对称 NAT 下兜底直连 |
| `defaultMaxMembers` | int | `10` | 房间默认人数上限（0=不限），创建时可选 1~该值 |
| `mediaDefaultQuality` | string | `auto` | 共享视频流默认画质：`low` / `sd` / `hd` / `auto` |

```json
// directTurnServers 单项格式
[{ "urls": "turn:host:3478?transport=udp", "username": "xxx", "credential": "yyy" }]
```

### 房间文件缓存

房间的「服务端缓存」把文件落到本机磁盘，后进房间的人可直接从服务器取，不必等发送方在线。

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `roomCacheEnabled` | int | `1` | 是否允许房间文件缓存到服务器；关闭后只能 P2P 多源转发 |
| `roomCacheDefaultHours` | int | `72` | 默认缓存时长（小时，0=跟随房间生命周期） |
| `roomCacheMaxSize` | int | `100` | 单个缓存文件的体积上限（MB，0=不限） |
| `roomCacheRoomQuota` | int | `500` | 单个房间的缓存总配额（MB，0=不限）；超配额拒绝新上传，文件过期后额度自动释放 |

取源优先级固定为：**在线且已下载的持有者（P2P）> 服务端缓存 > 无源提示**。
已有缓存的用户不会被再问一次「是否提供下载」，避免重复弹窗。

房间顶部的齿轮「房间设置」统一收纳访客侧设置：**我的昵称**、**后进房间时提示下载已有文件**开关、**重置下载提醒记录**。这些都不是后台配置项，只存在访客自己的浏览器里，不跨设备同步。

后进房间的成员**默认不会自动弹窗**，文件安静地出现在缓存列表里。开关打开后，同一个文件提醒过一次即按「房间码 + 文件 ID」记账，刷新、重进房间都不会重复提醒；「重置下载提醒记录」清空本房间记录，下次进房会重新提醒一次。

## 全局配额

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `globalStorageQuotaMB` | int | `0` | 全局存储配额（MB，0=不限）。口径 = 文件柜累计大小 + 房间缓存目录占用 |

超配额**不阻止上传**，只在后台持续告警并显示占比。开放匿名上传时务必设一个值，
否则磁盘会被慢慢写满而没有任何提示。

## 对外链接

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `shareDomain` | string | `""` | 生成分享/取件链接（含下载直链、二维码、wget 命令）时使用的站点地址，如 `https://share.example.com`；空 = 用当前访问地址 |
| `wsBaseUrl` | string | `""` | WebSocket 独立接入地址。CDN/边缘加速不转发 `Upgrade` 时填直连源站域名；空 = 与页面同源 |

`shareDomain` 只影响对外分享链接，API 请求仍走实际访问地址；
`wsBaseUrl` 只影响 WebSocket，HTTP 仍走原站点。两者都随公共配置运行时下发，
改完刷新页面即生效。填法与排障见[快速开始](/guide/getting-started)的反向代理一节。

## 服务端与数据库

| 配置项 | 类型 | 默认值 | 说明 |
|---|---|---|---|
| `serverHost` | string | `0.0.0.0` | 监听地址（需重启） |
| `serverPort` | int | `12345` | 监听端口（需重启） |
| `serverWorkers` | int | `1` | 工作进程数（需重启）。**默认保持 1**，多进程条件见[快速开始](/guide/getting-started) |
| `redisUrl` | string | `""` | 多实例协调的 Redis 连接串，空 = 单实例；改动需重启 |
| `dbType` | string | `sqlite` | `sqlite` / `postgres` / `mysql`；SQLite 单写者，只支持单进程 |
| `dbHost` / `dbPort` | string / int | `127.0.0.1` / `0` | 端口 0 = 用类型默认端口（postgres 5432 / mysql 3306） |
| `dbUser` / `dbPassword` | string | `""` | 数据库账号口令 |
| `dbName` | string | `filecodebox` | 库名 |
| `dbSchema` | string | `public` | PostgreSQL schema，其它类型忽略 |

`redisUrl` / `db*` **故意不开放后台热改**：前端「保存设置」是整份配置回传，
后端只在值真的改变时返回 400，避免动了一个无关开关就阻断整个表单。
这些参数请通过环境变量 `REDIS_URL`、`DB_TYPE` 等注入后重启。

### 切换数据库

连接参数的取值优先级：**系统环境变量 → 仓库根 `.env` → 后台库内配置 → 代码默认值**。
前两者至少要用一个，不能只改后台设置：`dbType` 自身就存在数据库里，而"连哪个库"
必须在连库之前决定。只改后台值时，新库是空的、读不到 `dbType`，于是回落到 `sqlite`
——进程这次连着 MySQL，下次重启却自己跳回 SQLite 文件库，而且不报任何错。

```bash
# 1) 准备库与账号。MySQL 需先建库；本机可用脚本一键部署免安装实例：
python .workbuddy/mysql_local.py install

# 2) 写连接参数（复制 .env.example 为 .env）
#    DB_TYPE=mysql
#    DB_HOST=127.0.0.1
#    DB_PORT=3306
#    DB_USER=fcb
#    DB_PASSWORD=******
#    DB_NAME=filecodebox

# 3) 安装驱动后重启（后端源码在 server/）
pip install asyncmy     # 或 aiomysql（纯 Python，无需编译）
cd server && python main.py
```

**空库会自动建表。** 目标库没有 `filecodes` 表时，启动按模型直接建出最新结构
（`generate_schemas`），并把 30 多个历史迁移登记为"已包含"。那些迁移是为老 SQLite
库补列 / 搬数据写的，用了 `AUTOINCREMENT`、`PRAGMA table_info`、`?` 占位符等 SQLite
方言，在 MySQL 上第一条就会失败，而空库本来也不需要它们。**已有数据的 SQLite 库仍走
原迁移链，行为不变。**

**切换不会带走旧数据。** SQLite 的数据仍在 `data/filecodebox.db`，MySQL 是另一套独立
存储：管理员口令、分享记录、房间都会从零开始（`data/share` 下的物理文件与其数据库
记录会脱节）。需要沿用历史数据时，请在切换前自行导出迁移。

### Docker 部署 MySQL

镜像里已经装了 MySQL 驱动（构建期会断言 `asyncmy` 可导入），所以**没有单独的 MySQL 镜像**：
切换数据库就是换一组环境变量，镜像不变。仓库提供的 `docker-compose.mysql.yml` 会把应用和
`mysql:8.0` 一起拉起来：

```bash
cp .env.mysql.example .env.mysql      # 填 JWT_SECRET / ENCRYPTION_KEY / 两个口令
docker compose -f docker-compose.mysql.yml --env-file .env.mysql up -d
```

几个刻意的取舍：

- `--env-file .env.mysql` 不能省。同目录的 `.env` 是本地开发用的（`DB_HOST=127.0.0.1`），
  容器里的库地址必须是服务名 `mysql`；两份配置分开，漏了 `--env-file` 会因 `:?` 强制展开
  直接拒绝启动，而不是带着错地址起来。
- 数据库端口不对宿主机映射，只在 compose 内网可达；数据落在命名卷 `fcb-mysql`。
- 应用等 `mysql` 健康检查通过才启动。MySQL 首次初始化目录要几十秒，期间端口已监听但拒绝
  认证，只靠 restart 重试会刷一屏连接错误。
- 首次启动连的是空库，会自动建表并登记历史迁移（见上一节）；重启时先判表存在再建，
  不会重复执行 DDL。

改过源码要自己构建时，用 `--build` 并把 `FCB_IMAGE` 设成本地标签即可。

### 使用已有数据库（只起应用容器）

已有 MySQL（宿主机或独立实例）时，用仓库根的 `docker-compose.existing-db.yml` 只启动应用，
不再创建 MySQL 容器。库必须先建好，账号需要有建表权限。

```bash
# 同目录 .env：JWT_SECRET / ENCRYPTION_KEY / DB_PASSWORD / DB_HOST 等
docker compose -f docker-compose.existing-db.yml up -d
```

连接地址怎么填：

- **宿主机上的库**：`DB_HOST=host.docker.internal`，不要用 `127.0.0.1`——
  容器里它指向容器自身。Linux 上该域名由 compose 的 `extra_hosts: host-gateway` 解析。
- **独立服务器 / 云上的库**：`DB_HOST` 填真实 IP 或域名，并确保网络可达。
- **同一 compose 网络里的其它容器**：`DB_HOST` 填服务名。

账号授权是常见坑。本地开发库常只授权了 `fcb@localhost` 与 `fcb@127.0.0.1`，容器经
`host.docker.internal` 连过来时 MySQL 看到的是 Docker 网关 IP，会报 `Access denied`。
需要补一条授权（生产上把 `%` 收窄到容器网段，如 `'fcb'@'172.18.%'`）：

```sql
CREATE USER IF NOT EXISTS 'fcb'@'%' IDENTIFIED BY '数据库口令';
GRANT ALL PRIVILEGES ON filecodebox.* TO 'fcb'@'%';
FLUSH PRIVILEGES;
```

如果更习惯 `docker run`，等价写法是：

```bash
docker run -d --restart always -p 12345:12345 \
  -v /opt/FileCodeBox:/app/data \
  -e JWT_SECRET=... -e ENCRYPTION_KEY=... \
  -e DB_TYPE=mysql -e DB_HOST=10.0.0.5 -e DB_PORT=3306 \
  -e DB_USER=fcb -e DB_PASSWORD=****** -e DB_NAME=filecodebox \
  --name filecodebox onlypeng/filecodebox:latest
```

已有数据不会丢：启动时只做幂等的建表与补列，不会清空旧数据。

### 数据库方言差异

代码里与库相关的判断集中在两处，新增 SQL 时应复用而不是自己写：

- `core/db_compat.py:db_type()` / `param_style()` —— 方言与占位符（SQLite 用 `?`，
  MySQL / PostgreSQL 用 `%s`；Tortoise 的 asyncpg 客户端内部会转成 `$1`）。
- `core/db_compat.py:column_exists()/table_exists()/index_exists()` —— 迁移里的结构判断。

启动日志会打印 `部署形态: 数据库=mysql 多进程支持=...`，可用来确认实际连的是哪个库。

## 下一步

- [快速开始](/guide/getting-started) - 部署、环境变量、反向代理、多实例
- [存储配置](/guide/storage) - 各存储后端参数
- [安全设置](/guide/security) - 口令、限流、白名单、病毒扫描
- [管理面板](/guide/management) - 后台各模块操作
