"""应用版本号的唯一来源。

**问题**：版本号此前没有出处——文档里写一个、镜像说明写一个、MCP 响应里又硬编码
一个 `SERVER_VERSION`，改一处忘一处，`/health` 也没法回答「线上到底跑的是哪版」。

**方案**：仓库根的 `VERSION` 文件是唯一事实来源；读取失败时退回 `0.0.0-dev`
（宁可显示「未知」，也不要因为一个展示用字段把服务启动搞挂）。
`APP_VERSION` 在导入时求值一次——改版本要重启，这是发布动作，不是热配置。

**刻意不做**：不读打包元数据（本项目不以 wheel 分发，没有 `pyproject.toml`），
也不用 `git describe`（镜像里没有 `.git`，Dockerfile 只 COPY 工作目录）。
"""

from functools import lru_cache
from pathlib import Path

_VERSION_FILE = Path(__file__).resolve().parents[1] / "VERSION"
_FALLBACK = "0.0.0-dev"


@lru_cache(maxsize=1)
def _read_version(mtime_ns: int, size: int) -> str:
    # mtime/size 进 key，纯粹为了让 lru_cache 有意义：改文件后能读到新值
    return _VERSION_FILE.read_text(encoding="utf-8").strip() or _FALLBACK


def read_app_version() -> str:
    """读取版本号；任何 IO 异常都降级为 `0.0.0-dev`。"""
    try:
        stat_result = _VERSION_FILE.stat()
    except OSError:
        return _FALLBACK
    try:
        return _read_version(stat_result.st_mtime_ns, stat_result.st_size)
    except OSError:
        return _FALLBACK


APP_VERSION = read_app_version()
