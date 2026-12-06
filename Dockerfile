# 阶段 1：前端构建（monorepo workspace）
# 前端源码与后端同仓，构建期由 pnpm 统一解析 workspace 依赖，不依赖任何入库产物。
FROM node:20-alpine AS frontend-builder
WORKDIR /build

# corepack 随 node:20 镜像内置，按根 package.json 的 packageManager 字段锁定 pnpm 版本。
RUN corepack enable

# 先复制 workspace 清单与锁文件，利用 Docker 层缓存：依赖不变时跳过重复安装。
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml .npmrc ./
COPY frontend/package.json ./frontend/
RUN pnpm install --frozen-lockfile

# 复制前端源码并构建，产物落在 /build/frontend/dist。
COPY frontend ./frontend
RUN pnpm --filter @filecodebox/frontend build

# 阶段 2：Python 运行时（最终镜像）
FROM python:3.12-slim-bookworm
LABEL author="onlypeng"
LABEL maintainer="onlypeng"

# /app 就是独立产物根：后端源码在根，前端产物在 web/，形态与本地 dist/ 完全一致。
# BASE_DIR = 自身上两级 = /app，VERSION = /app/VERSION，路径逻辑在两种产物形态下通用。
WORKDIR /app

# 后端源码（.dockerignore 已排除 server/tests、缓存与本地 .env）。
COPY server/ ./

# 注入前端编译产物到 web/（对应后端 BASE_DIR / "web"）。
COPY --from=frontend-builder /build/frontend/dist ./web

# 设置时区
RUN ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && \
    echo 'Asia/Shanghai' > /etc/timezone

# 安装 Python 依赖
RUN pip install --no-cache-dir -r requirements.txt

# 构建期自检：裸 uvicorn 不含 WS 协议实现，缺 websockets/wsproto 时镜像照样能启动、
# 所有 HTTP 接口正常，但每个 /ws/* 升级请求都会落到 404 handler（实时房间永远"已断开"）。
# 这种「局部静默不可用」在容器日志里看不出来，所以在构建阶段就让它直接失败。
RUN python -c "import uvicorn, websockets; print('websocket protocol OK')"

# 构建期自检：MySQL 驱动（asyncmy）同样是"缺了也能启动、只在切库时才炸"的类型 ——
# 镜像照样跑 SQLite，等运维把 DB_TYPE 改成 mysql 后启动直接 ModuleNotFoundError，
# 而那一刻通常正在生产环境切库。所以和 websockets 一样在构建阶段就断言。
RUN python -c "import asyncmy; print('mysql driver OK')"

# 构建期自检：前端产物与后端入口必须就位，否则镜像会打出没有界面的空壳。
RUN test -f /app/web/index.html && echo "frontend bundle OK"
RUN test -f /app/main.py && echo "backend entrypoint OK"

# 环境变量配置
# JWT_SECRET: 签名密钥，设置后修改管理员密码不会使已登录 Token 失效（留空则回退到管理员口令）
# ENCRYPTION_KEY: 敏感配置（S3/WebDAV 等凭据）的加密密钥，强烈建议生产环境配置（留空则从管理员口令派生）
#
# 数据库默认 SQLite（/app/data/filecodebox.db），镜像已内置 mysql 驱动，切换只需注入
# DB_TYPE=mysql + DB_HOST/DB_PORT/DB_USER/DB_PASSWORD/DB_NAME 后再启动，无需换镜像。
# 必须走环境变量而不是后台"系统设置"：dbType 自身就存在库里，连哪个库要在连库之前决定。
# 一条命令拉起「应用 + MySQL」的完整栈见 docker-compose.mysql.yml。
ENV HOST="0.0.0.0" \
    PORT=12345 \
    WORKERS=1 \
    LOG_LEVEL="info" \
    JWT_SECRET="" \
    ENCRYPTION_KEY=""

EXPOSE 12345

# 生产环境启动命令
# 注意：forwarded-allow-ips 仅信任回环地址的转发头，防止客户端伪造 X-Forwarded-For 绕过 IP 限流
# 若部署在反向代理之后，请将代理地址加入 --forwarded-allow-ips 白名单
# 前端：后端启动时自动优先 serve /app/web（构建期注入的 Vue3 产物），缺失时回退 themes/
CMD uvicorn main:app \
    --host $HOST \
    --port $PORT \
    --workers $WORKERS \
    --log-level $LOG_LEVEL \
    --proxy-headers \
    --forwarded-allow-ips "127.0.0.1"
