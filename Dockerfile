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

# 阶段 2：后端源码清洗（中间阶段，其内容不进最终镜像）
# 为什么不在最终阶段「COPY 完再 rm」：镜像层是叠加的，后一层删文件只是加了一条
# whiteout 记录，文件仍留在 COPY 那一层里 —— 镜像体积一分不减。把「复制 + 删除」
# 放进中间阶段，最终镜像拿到的就是一棵已经干净的树，层里没有任何垃圾。
# 清洗对象：本地 .venv（实测 116MB）、pytest 缓存与临时产物、__pycache__/*.pyc、
# 测试目录、开发数据库与本地上传件。
FROM python:3.12-slim-bookworm AS backend-src
WORKDIR /src
COPY server/ ./
# 注意：不要在续行里写 # 注释 —— 反斜杠已经把换行吃掉，注释会把后面整条命令一起注释掉。
RUN set -eux; \
    rm -rf .venv tests pytest.ini .pytest_cache .pytest_tmp htmlcov .coverage data; \
    find . -name '*.py[co]' -delete; \
    find . -depth -name '__pycache__' -type d -delete; \
    test ! -e .venv; \
    test ! -e tests; \
    test ! -e data; \
    test -z "$(find . -name '__pycache__' -o -name '*.py[co]' | head -n 1)"; \
    echo "backend source sanitized"

# 阶段 3：Python 运行时（最终镜像）
FROM python:3.12-slim-bookworm
LABEL author="onlypeng"
LABEL maintainer="onlypeng"

# /app 就是独立产物根：后端源码在根，前端产物在 web/，形态与本地 dist/ 完全一致。
# BASE_DIR = 自身上两级 = /app，VERSION = /app/VERSION，路径逻辑在两种产物形态下通用。
WORKDIR /app

# 先只拷依赖清单再安装：后端代码改动不会击穿这一层缓存（原先 COPY server/ 在前，
# 改任意一行后端代码都会重装全部依赖）。
COPY --from=backend-src /src/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# 这组 ENV 必须放在 pip 之后：上面那层保留 pip 生成的 .pyc（依赖导入更快），
# 这里只禁止运行时再往 /app 落字节码 —— 容器文件系统保持干净，也兼容只读根文件系统。
# PYTHONUNBUFFERED 让 docker logs 不因缓冲延迟。
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# 清洗后的后端源码；前端编译产物注入 web/（对应后端 BASE_DIR / "web"）。
# 前端源码目录（frontend/）只在构建阶段存在，最终镜像里没有它的任何痕迹。
COPY --from=backend-src /src ./
COPY --from=frontend-builder /build/frontend/dist ./web

# 数据目录只留空壳：库文件与上传件由命名卷/挂载提供，绝不从镜像带出。
RUN mkdir -p /app/data

# 设置时区
RUN ln -sf /usr/share/zoneinfo/Asia/Shanghai /etc/localtime && \
    echo 'Asia/Shanghai' > /etc/timezone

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

# 精简自检：任何开发期残留（虚拟环境/测试/字节码/前端源码/本地数据）都要让构建失败，
# 而不是等到有人在容器里 `du` 出上百 MB 才发现。
RUN set -eux; \
    test ! -e /app/.venv; \
    test ! -e /app/tests; \
    test ! -e /app/frontend; \
    test ! -e /app/.pytest_cache; \
    test ! -e /app/.pytest_tmp; \
    test ! -e /app/pytest.ini; \
    test -z "$(find /app -name '__pycache__' -o -name '*.py[co]' | head -n 1)"; \
    test -z "$(ls -A /app/data)"; \
    echo "image hygiene OK"

# 体积报告：构建日志里直接看到应用树与依赖树各占多少
RUN du -sh /app /usr/local/lib/python3.12/site-packages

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
