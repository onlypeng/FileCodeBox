# 测试共享夹具：初始化独立临时 SQLite 数据库，并挂载分享路由
import os

# 必须在导入任何项目模块之前钉住：core.settings 导入期会加载仓库根的 .env，
# 而本地开发可能把 .env 指向 MySQL。回归测试一律用独立的临时 SQLite，
# 不能因为一份本地 .env 就变成"跑测试时连开发库"。
os.environ["DB_TYPE"] = "sqlite"

import asyncio
import itertools
import shutil
import sys
import warnings
from pathlib import Path

import pytest_asyncio
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from tortoise import Tortoise

# 确保项目根目录可被导入（apps / core 包）
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from apps.admin.views import admin_api  # noqa: E402
from apps.base.mcp import router as mcp_router  # noqa: E402
from apps.base.views import (  # noqa: E402
    share_api,
    chunk_api,
    presign_api,
    collection_api,
    delivery_api,
    room_api,
)


_TMP_DIR = PROJECT_ROOT / ".pytest_tmp"
# 每个用例一个独立库文件，但只在固定的 64 个槽位里轮转：
# - 不复用**同一个**路径：同一路径被下一个用例立刻覆盖时，上一个用例遗留的异步任务
#   仍指向它，teardown 的 close_connections 会卡死（实测等 >6 分钟不返回）。
# - 也不无限新建：一次全量百来个文件会堆在磁盘上，而这层环境不允许批量删除。
# 64 个槽位 ≈ 4MB 稳定占用，且复用间隔远大于任何测试遗留任务的存活窗口。
_DB_POOL_SIZE = 64
_CASE_SEQ = itertools.count(1)
# 关连接超时过一次就够了，不要每个用例刷一条警告
_CLOSE_TIMEOUT_WARNED = False


async def _close_test_db() -> None:
    """关闭本用例的数据库连接，**限时**，绝不让 teardown 拖死整个套件。

    为什么需要限时：Tortoise 0.25 把连接对象放在 ContextVar 里（`_get_storage()`），
    而 pytest-asyncio 让 fixture 与用例体运行在不同的 context/task 上——于是同一个
    用例里可能同时存在两个连接对象，其中一个的 aiosqlite 事件循环已经结束。
    `close_all()` 去 await 那个连接的锁时可能**永久挂住**：事件循环空转、无异常、
    无输出，整轮测试就此卡死（实测卡在 63% 附近，faulthandler 只能看到线程栈）。

    超时后不做补救：连接随 context 结束一起被回收，下一个用例用的是新 context。
    只打一条 warning 留痕，避免「测试通过但其实是熬过了挂起」被当成正常。
    """
    global _CLOSE_TIMEOUT_WARNED
    try:
        await asyncio.wait_for(Tortoise.close_connections(), timeout=8)
    except asyncio.TimeoutError:
        if not _CLOSE_TIMEOUT_WARNED:
            _CLOSE_TIMEOUT_WARNED = True
            warnings.warn(
                "关闭测试数据库连接超时（已跳过，连接随 context 回收）；"
                "若频繁出现说明存在跨事件循环的连接复用",
                RuntimeWarning,
                stacklevel=2,
            )
    except Exception:
        # 连接已经不可用（循环关闭/驱动异常），没有补救价值，也不该让用例失败
        pass



def pytest_configure(config):
    """准备测试自己的临时目录（**不动** pytest 的 basetemp）。

    **问题**：夹具过去给每个用例 `tmp_path` 下一份 SQLite 库，一次全量跑就在系统
    临时区留下上百个目录。pytest 下次启动会去清理这些历史 basetemp，一次几百个文件；
    开发机/CI 上若挂着「批量删除保护」，它会拒绝并逐文件重试超时 —— 于是全量跑在
    **测试全部通过之后**还要多等三分钟，目录还删不掉、下一轮继续叠加。

    **方案**：库文件统一放仓库内 `.pytest_tmp/`（建表模板 + 当前用例库两个文件），
    `tmp_path` 只留给真正需要写盘文件的少数用例。这样 pytest 要清理的历史目录从
    上百个降到个位数，不再触发批量删除阈值。

    **刻意不做**：不去改 `--basetemp`。pytest 的 `tmp_path_factory` 首次实例化时会
    直接 `rmtree` 已存在的 basetemp，把库文件放进去等于每次都被删；也不去关掉删除
    保护的开关（那是环境安全边界）。
    """
    _TMP_DIR.mkdir(parents=True, exist_ok=True)


def _build_test_db_config(db_path: str) -> dict:
    """构建使用独立临时 SQLite 的 Tortoise 配置（不跑迁移、不依赖真实数据）。"""
    return {
        "connections": {
            "default": {
                "engine": "tortoise.backends.sqlite",
                "credentials": {"file_path": db_path},
            }
        },
        "apps": {
            "models": {
                "models": ["apps.base.models"],
                "default_connection": "default",
            }
        },
        "use_tz": False,
        "timezone": "Asia/Shanghai",
    }


# 建表模板：整个会话只真正执行一次 generate_schemas，其余用例拷贝这份库文件。
# 实测在 Windows 上一次性建 ~20 张表要 1.1~1.4s，113 个用例全量重复建表就是
# 三分多钟的纯开销；拷贝一个空库文件只要几毫秒。
_SCHEMA_TEMPLATE: Path | None = None


async def _ensure_schema_template() -> Path:
    """返回（必要时先构建）一份已建好全部表结构的空 SQLite 库文件路径。"""
    global _SCHEMA_TEMPLATE
    if _SCHEMA_TEMPLATE is not None and _SCHEMA_TEMPLATE.exists():
        return _SCHEMA_TEMPLATE

    template = _TMP_DIR / "_schema_template.db"
    template.parent.mkdir(parents=True, exist_ok=True)
    if template.exists():
        template.unlink()  # 同一路径上的旧模板不可信，重建一份
    await Tortoise.init(config=_build_test_db_config(str(template)))
    await Tortoise.generate_schemas()
    await Tortoise.close_connections()
    _SCHEMA_TEMPLATE = template
    return template


@pytest_asyncio.fixture
async def tortoise_db():
    """初始化干净的临时 SQLite（供纯模型/服务层测试复用），每个测试都用空库。

    为什么要改动这里：过去每个用例在 `tmp_path` 下建一份库，一次全量跑就在系统临时
    区留下上百个目录；pytest 下一轮清理历史 basetemp 时（一次几百个文件）会撞上
    批量删除保护，全量跑在**测试全部通过之后**还要多等三分钟，目录还删不掉。

    现在：库文件统一在仓库内 `.pytest_tmp/`，只占用固定 64 个槽位轮转（见
    `_DB_POOL_SIZE`），建表只做一次（模板库拷贝，替代每个用例 `generate_schemas`
    的 1.1~1.4s）。用例之间仍然是**各自独立的库文件**，隔离性不变。
    """
    db_file = _TMP_DIR / f"case-{next(_CASE_SEQ) % _DB_POOL_SIZE}.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    # 拷贝模板空库代替逐个用例建表；覆盖写保证上一个用例的数据不会漏过来。
    shutil.copyfile(await _ensure_schema_template(), db_file)
    # Tortoise.init 会先关闭旧连接再初始化，可安全复用
    await Tortoise.init(config=_build_test_db_config(str(db_file)))
    yield
    await _close_test_db()


@pytest_asyncio.fixture
async def client(tortoise_db):
    """每个测试使用干净的库，提供异步 HTTP 客户端（挂载全部业务路由）。"""
    app = FastAPI()
    app.include_router(share_api)
    app.include_router(chunk_api)
    app.include_router(presign_api)
    app.include_router(collection_api)
    app.include_router(delivery_api)
    app.include_router(room_api)
    app.include_router(admin_api)
    app.include_router(mcp_router)

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as c:
        yield c


@pytest_asyncio.fixture
async def admin_token(client):
    """使用默认管理员口令登录，返回管理 Token。"""
    resp = await client.post(
        "/admin/login", json={"password": "FileCodeBox2023"}
    )
    assert resp.status_code == 200, resp.text
    return resp.json()["detail"]["token"]
