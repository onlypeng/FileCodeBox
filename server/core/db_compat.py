"""跨数据库的类型差异适配。

项目原本只支持 SQLite，迁移里直接用了 SQLite 专有的
`pragma_table_info(...)` 与 `sqlite_master`。接入 Postgres / MySQL 后这些语句会
直接报错，导致启动时迁移失败。

本模块提供各库通用的等价查询，迁移应统一走这里，而不是直接写方言 SQL。
"""
from __future__ import annotations

import os
import re

from tortoise import connections

from core.settings import settings

# 数据库连接参数的环境变量名。必须同时被"生成连接配置"（core.database）和
# "判断方言"（本模块 db_type）使用：两处若各读一处，就会出现"连的是 MySQL、
# 却按 SQLite 生成 DDL"这种自相矛盾的状态，报错还落在 SQL 语法上，极难定位。
_DB_ENV = {
    "dbType": "DB_TYPE",
    "dbHost": "DB_HOST",
    "dbPort": "DB_PORT",
    "dbUser": "DB_USER",
    "dbPassword": "DB_PASSWORD",
    "dbName": "DB_NAME",
    "dbSchema": "DB_SCHEMA",
}


def db_setting(name: str, default=None):
    """读数据库连接参数，优先级：环境变量 > 库内配置 > 代码默认值。

    为什么需要环境变量通道：`dbType` 自己就存在数据库的 KeyValue 表里。切到
    MySQL 后新库是空的，读不到 dbType 就会回落到默认的 sqlite —— 进程这次连着
    MySQL，下次重启却自己跳回 SQLite 文件库，且不报任何错。连接参数属于部署期
    配置，不该被"配置存在库里"这个先有鸡还是先有蛋的问题绑住。

    空字符串按"未设置"处理：`.env` 里留一行 `DB_PASSWORD=` 不应该把口令清空。
    """
    env_name = _DB_ENV.get(name)
    if env_name:
        raw = os.getenv(env_name)
        if raw is not None and str(raw).strip() != "":
            return str(raw).strip()
    return getattr(settings, name, default)


def db_type() -> str:
    """当前数据库类型：sqlite / postgres / mysql（未知按 sqlite 处理）。"""
    return str(db_setting("dbType", "sqlite") or "sqlite").strip().lower()


def param_style() -> str:
    """SQL 参数占位符：sqlite 用 `?`，mysql / postgres 用 `%s`。

    **必须走这里而不是写死**：同一句 SQL 换库后占位符不对，报的是语法错误，
    而位置往往离真正的原因很远。Tortoise 的 asyncpg 客户端内部会把 `%s`
    翻译成 `$1`，所以 postgres 也用 `%s`。
    """
    return "?" if db_type() == "sqlite" else "%s"


_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _safe_ident(name: str) -> str:
    """校验标识符，避免拼进 SQL 时产生注入。"""
    if not _IDENT_RE.match(name or ""):
        raise ValueError(f"非法的数据库标识符: {name!r}")
    return name


async def column_exists(table: str, column: str) -> bool:
    """判断表中是否存在指定列（跨库）。

    SQLite 的 pragma_table_info 是表值函数，**不支持参数绑定**，表名必须以字面量
    拼进 SQL（故先用 _safe_ident 校验），只有列名可以绑定。
    """
    conn = connections.get("default")
    kind = db_type()
    if kind == "postgres":
        sql = (
            "SELECT COUNT(*) AS c FROM information_schema.columns "
            "WHERE table_name = $1 AND column_name = $2"
        )
    elif kind == "mysql":
        sql = (
            "SELECT COUNT(*) AS c FROM information_schema.columns "
            "WHERE table_schema = DATABASE() AND table_name = %s AND column_name = %s"
        )
        res = await conn.execute_query(sql, [table, column])
        rows = res[1] if len(res) > 1 else res[0]
        return (rows[0]["c"] if rows else 0) > 0
    else:
        sql = f"SELECT COUNT(*) AS c FROM pragma_table_info('{_safe_ident(table)}') WHERE name = ?"

    res = await conn.execute_query(sql, [column])
    rows = res[1] if len(res) > 1 else res[0]
    return (rows[0]["c"] if rows else 0) > 0


async def table_exists(name: str) -> bool:
    """判断表是否存在（跨库）。"""
    conn = connections.get("default")
    kind = db_type()
    if kind == "postgres":
        sql = "SELECT COUNT(*) AS c FROM information_schema.tables WHERE table_name = $1"
    elif kind == "mysql":
        sql = (
            "SELECT COUNT(*) AS c FROM information_schema.tables "
            "WHERE table_schema = DATABASE() AND table_name = %s"
        )
        res = await conn.execute_query(sql, [name])
        rows = res[1] if len(res) > 1 else res[0]
        return (rows[0]["c"] if rows else 0) > 0
    else:
        sql = f"SELECT COUNT(*) AS c FROM sqlite_master WHERE type='table' AND name = '{_safe_ident(name)}'"

    res = await conn.execute_query(sql)
    rows = res[1] if len(res) > 1 else res[0]
    return (rows[0]["c"] if rows else 0) > 0


async def index_exists(name: str) -> bool:
    """判断索引是否存在（跨库）。"""
    conn = connections.get("default")
    kind = db_type()
    if kind == "postgres":
        sql = "SELECT COUNT(*) AS c FROM pg_indexes WHERE indexname = $1"
    elif kind == "mysql":
        sql = (
            "SELECT COUNT(*) AS c FROM information_schema.statistics "
            "WHERE table_schema = DATABASE() AND index_name = %s"
        )
        res = await conn.execute_query(sql, [name])
        rows = res[1] if len(res) > 1 else res[0]
        return (rows[0]["c"] if rows else 0) > 0
    else:
        sql = "SELECT COUNT(*) AS c FROM sqlite_master WHERE type='index' AND name = ?"

    res = await conn.execute_query(sql, [name])
    rows = res[1] if len(res) > 1 else res[0]
    return (rows[0]["c"] if rows else 0) > 0
