"""Migration 034：为过期清理、创建时间排序与分片合并补索引。

对齐上游主线的数据库索引优化。这三条索引对应的都是**每天都会跑、且随数据量线性变慢**
的查询：

1. `filecodes.expired_at` —— 过期清理任务逐轮扫描「已过期」记录，后台「即将过期」
   筛选同样走这一列。没有索引时每轮都是全表扫，几千条无感、几十万条后清理循环
   会把 SQLite 的读锁占满，表现为整站偶发卡顿。
2. `filecodes.created_at` —— 后台分享列表默认按创建时间倒序分页，没有索引时
   `ORDER BY ... LIMIT` 需要先全表排序。
3. `uploadchunk (upload_id, chunk_index)` —— 合并阶段固定「按 upload_id 取全部
   分片、再按 chunk_index 校验连续性」。单列 `upload_id` 索引只能定位区间，
   排序仍要建临时表；复合索引可以两者一次完成。

迁移由 core/database.py 顺序执行，**函数名必须是 migrate()**（写成 upgrade 会被
静默跳过）。幂等：索引已存在时直接跳过，每次启动都会重新扫描一遍迁移目录。
"""
from tortoise import connections

from core.db_compat import index_exists
from core.logger import logger

# 与 Tortoise 模型定义（index=True / Meta.indexes）生成的索引名保持一致，
# 避免新库建表与老库迁移各建一份不同名的重复索引。
_INDEXES = [
    ("idx_filecodes_expired_at", "filecodes", "expired_at"),
    ("idx_filecodes_created_at", "filecodes", "created_at"),
    (
        "idx_uploadchunk_upload_id_chunk_index",
        "uploadchunk",
        "upload_id, chunk_index",
    ),
]


async def migrate():
    conn = connections.get("default")
    created = 0
    for name, table, columns in _INDEXES:
        try:
            if await index_exists(name):
                continue
            await conn.execute_query(f"CREATE INDEX {name} ON {table} ({columns})")
            created += 1
            logger.info(f"Migration 034: 已建立索引 {name} ON {table}({columns})")
        except Exception as e:
            # 单个索引失败不阻断启动：索引只影响性能，不影响正确性，
            # 让服务先跑起来比因索引建不上而整体起不来更合理。
            logger.warning(f"Migration 034: 建立索引 {name} 失败（已跳过）: {e}")
    logger.info(f"Migration 034: 索引就绪（本次新建 {created} 个）")
