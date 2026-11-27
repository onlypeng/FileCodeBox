"""后台业务服务层：文件管理与配置读写。

## 问题
后台视图要同时处理"删记录"和"删文件"，而这两者**不是一回事**：
秒传/去重会让多条 FileCodes 指向同一份物理文件，直接删文件会让别的取件码
变成死链（表现为下载 404，且极难归因）。配置侧同理：管理员在表单里看到的
敏感字段是 `******`，原样保存就会把星号写进数据库、把真凭据冲掉。

## 方案
- 删除前一律先查引用（`core.file_dedup.is_file_referenced_elsewhere`），
  仍被引用的只删记录不删文件。
- 配置更新把"脱敏占位符"识别为一等公民：`******` 或空串表示**不修改**，
  从库里继承原值；真实值才走加密。

## 刻意不做
**不在服务层做权限判断**。调用方（后台路由）已由 router 级 `admin_required`
统一鉴权，服务层重复校验会让"服务被其它入口复用时"产生虚假的安全感——
真正的边界在路由依赖上。

## 前提
`KeyValue(key="settings")` 记录由启动流程 `core.config` 用 `get_or_create` 保证存在，
因此本模块用 `update` 而非 upsert；绕过启动流程直接调用会静默丢配置。
"""
from datetime import timedelta
import uuid

from core.storage import FileStorageInterface, storages
from core.settings import settings
from core.config import _sync_ip_limits
from core.file_dedup import delete_physical_files
from core.audit import record
from core.logger import logger
from apps.base.models import FileCodes, KeyValue
from fastapi import HTTPException
from tortoise.expressions import Q
from core.utils import hash_password, is_password_hashed


# 「即将过期」的判定窗口。24 小时是运营视角的"今天要处理"：更短会让管理员
# 每天看到的数字剧烈跳动，更长则起不到提前量的作用。
HEALTH_SOON_WINDOW = timedelta(hours=24)


def _expired_q(now) -> Q:
    """已过期的统一判定口径 —— 必须与 `FileCodes.is_expired()` 一致。

    两套口径的差别会让后台显示"有效"而取件接口回 404，是最难归因的一类 bug：
    - 次数型（`expired_count >= 0`）：剩余次数 <= 0
    - 时间型（`expired_count < 0`）：有 `expired_at` 且已过点（None = 永不过期）
    """
    return Q(expired_at__lt=now, expired_count__lt=0) | Q(
        expired_count__lte=0, expired_count__gte=0
    )


def _storage_issue_q() -> Q:
    """物理文件元数据缺失：非多文件、没有落盘名，且不是文本分享。

    文本分享天然没有物理文件（正文在 `remark`），不能误报成"存储异常"，
    否则后台会常年挂着几十条假告警，真出问题时没人再看。
    """
    return (
        Q(is_multi_file=False, uuid_file_name__isnull=True)
        & (Q(remark__isnull=True) | Q(remark=""))
    )


def _health_q(name: str, now) -> Q | None:
    """把健康度筛选值翻译成 SQL 条件；`all` / 未知值返回 None（不过滤）。

    **为什么在 SQL 层做而不是取回后用 Python 过滤**：后者会让分页失真——
    每页取 20 条再剔掉 15 条，`total` 却仍是全表数，翻页时出现"空页"和
    "同一行出现在两页"。凡能表达的筛选一律下沉到查询里。
    """
    expired = _expired_q(now)
    storage_issue = _storage_issue_q()
    expiring_soon = Q(
        expired_count__lt=0,
        expired_at__gte=now,
        expired_at__lt=now + HEALTH_SOON_WINDOW,
    )
    exhausting = Q(expired_count=1)
    never_retrieved = Q(used_count=0, created_at__lt=now - HEALTH_SOON_WINDOW) & ~expired
    permanent = Q(expired_at__isnull=True, expired_count__lt=0) & ~expired

    mapping = {
        "expired": expired,
        "storage_issue": storage_issue,
        "expiring_soon": expiring_soon,
        "exhausting": exhausting,
        "never_retrieved": never_retrieved,
        "permanent": permanent,
        "danger": expired | storage_issue,
        "warning": expiring_soon | exhausting,
        "attention": expired | storage_issue | expiring_soon | exhausting,
        # healthy = 以上都不命中。刻意用排除法而不是正向条件：
        # 正向写漏一项就会出现"明明健康却筛不出来"的静默缺口。
        "healthy": ~expired
        & ~storage_issue
        & ~expiring_soon
        & ~exhausting
        & ~Q(used_count=0, created_at__lt=now - HEALTH_SOON_WINDOW),
    }
    return mapping.get(name)


def _as_naive(value):
    """把带时区的时间拨成 naive，用于 Python 侧做差值。

    库里的 `expired_at` 是 naive（Tortoise `use_tz=False` 存本地时间），而
    `get_now()` 返回 UTC+8 aware —— 直接相减会抛
    `TypeError: can't subtract offset-naive and offset-aware datetimes`。
    """
    if value is not None and getattr(value, "tzinfo", None) is not None:
        return value.replace(tzinfo=None)
    return value


def _is_expired_fields(expired_count: int, expired_at, now) -> bool:
    """单条记录的过期判定（与 `FileCodes.is_expired()` 同口径，同步版）。"""
    if expired_count >= 0:
        return expired_count <= 0
    expires = _as_naive(expired_at)
    now_naive = _as_naive(now)
    return expires is not None and now_naive is not None and expires < now_naive


def _is_expired_now(file_code, now) -> bool:
    return _is_expired_fields(int(file_code.expired_count or 0), file_code.expired_at, now)


def _is_expired_dict(row: dict, now) -> bool:
    return _is_expired_fields(int(row.get("expired_count") or 0), row.get("expired_at"), now)


def _derive_health(is_expired: bool, is_multi_file: bool, has_file_name: bool,
                   has_text: bool, expired_at, expired_count: int,
                   used_count: int, created_at, now) -> dict:
    """派生一条分享的健康度：`(state, severity, reasons)`。

    ## 为什么要有这一层
    「有效/已过期」只回答一个二值问题，管理员的实际问题是"现在该处理哪一条"。
    两者之间缺的那层解释，就是这里：把过期时间、次数余额、物理文件元数据、
    是否被取过件这些独立事实，归并成一个**可筛选、可排序**的结论。

    ## 模型（改之前先读完）
    - `state` 描述对象处于哪个生命周期：`active` / `expired` / `permanent` /
      `storage_incomplete`。**互斥**，给"状态列"用。
    - `reasons` 列出需要关注的具体原因，可以多个：`expires_soon` / `exhausting` /
      `never_retrieved` / `storage_metadata_incomplete` / `expired` / `permanent`。
    - `severity` 是 reasons 里的最高级别，决定颜色：`danger` / `warning` /
      `info` / `success`。筛选里的 `attention` = danger + warning。

    这三者分开而不是塞成一个枚举，是因为同一条分享可以"明天到期且从没被取过"——
    压成单值就必须在实现里偷偷丢掉一个原因，而丢掉的那个恰好是管理员想看的。

    时间比较全部走 `_as_naive`，不要把 aware 与 naive 直接相减。
    """
    now_naive = _as_naive(now)
    created = _as_naive(created_at)
    expires = _as_naive(expired_at)
    reasons: list[str] = []

    if is_expired:
        return {
            "state": "expired",
            "severity": "danger",
            "reasons": ["expired"],
        }

    # 有文件分享却没有物理文件名的记录：正常上传不会产生，出现即意味着
    # 存储迁移/清理留下了坏数据——下载必然 404，属于必须暴露的异常。
    if not is_multi_file and not has_file_name and not has_text:
        return {
            "state": "storage_incomplete",
            "severity": "danger",
            "reasons": ["storage_metadata_incomplete"],
        }

    if expires is not None and now_naive is not None and expires < now_naive + HEALTH_SOON_WINDOW:
        reasons.append("expires_soon")
    # 剩余 1 次：下一次取件就失效，比"明天到期"更需要今天处理
    if 0 <= expired_count == 1:
        reasons.append("exhausting")

    is_permanent = expired_at is None and expired_count < 0
    if is_permanent:
        reasons.append("permanent")

    old_enough = (
        created is not None
        and now_naive is not None
        and created < now_naive - HEALTH_SOON_WINDOW
    )
    if used_count == 0 and old_enough and not is_permanent:
        # 永久有效却没人取过不算异常：它本来就没有"过期前必须发出去"的紧迫性
        reasons.append("never_retrieved")

    if "expires_soon" in reasons or "exhausting" in reasons:
        severity = "warning"
    elif "never_retrieved" in reasons:
        severity = "info"
    else:
        severity = "success"

    return {
        "state": "permanent" if is_permanent else "active",
        "severity": severity,
        "reasons": reasons,
    }


class FileService:
    """文件管理：后台列表与删除。

    实例在构造时绑定当前存储后端，因此**不做单例复用**——管理员切换存储后
    必须让下一个请求拿到新的后端（见 apps/admin/dependencies.get_file_service）。
    """

    # 后台列表可用的健康度筛选值。**顺序即前端下拉顺序**，新增值时三处要一起改：
    # 这里、前端 healthFilterOptions 的取值映射、三语 i18n 的 health.* 文案。
    # 枚举值与「派生模型」的关系见 _derive_health 的 docstring。
    HEALTH_FILTERS = (
        "all",
        "attention",
        "danger",
        "warning",
        "expired",
        "expiring_soon",
        "exhausting",
        "storage_issue",
        "never_retrieved",
        "healthy",
        "permanent",
    )

    def __init__(self):
        self.file_storage: FileStorageInterface = storages[settings.file_storage]()

    async def delete_file(self, file_id: int):
        """删除一条分享记录；物理文件仅在无其它记录引用时一并删除。

        副作用：写审计日志（`delete`）。日志**先于**记录删除写入，
        因为 `target_id` 取的是记录上的取件码，删完就拿不到了。
        目标不存在时抛 404。
        """
        file_code = await FileCodes.filter(id=file_id).first()
        if not file_code:
            raise HTTPException(status_code=404, detail="文件不存在")
        # 物理文件删除统一收口：单文件按自身路径、多文件按 FileItem 逐项删除，
        # 每个文件删前都查引用（秒传共享）。多文件记录 uuid_file_name 恒为 None，
        # 旧路径判断会让物理文件永远留在磁盘上。
        await delete_physical_files(self.file_storage, file_code, logger)
        await record("delete", target_type="filecode", target_id=str(file_code.code),
                     result="success", detail="后台删除文件", actor="admin")
        await file_code.delete()

    async def list_files(self, page: int, size: int, keyword: str = "", status: str = "", health: str = ""):
        """分页查询分享记录，返回 (记录列表, 总数)。

        边界条件：
        - **排除收件箱投递件**——它们复用 FileCodes 表但不是"文件分享"，
          混进列表会让管理员误删后连带清空别人的收件箱。
        - `status` 允许多选（逗号分隔）。两者都选或不传 = 不过滤；
          只选一个才加过滤条件。非法取值被静默忽略（不影响分页结果）。
        - `health` 是**派生字段**的筛选（见 `_derive_health`），值域见
          `HEALTH_FILTERS`；非法值同样忽略。
        - 每条记录额外回传 `status`（active/expired）与 `health_*`，
          让前端**不必自己算过期**——前端本地算一份、后端筛一份，
          两边口径一旦漂移就会出现"筛出来是有效、行里显示已过期"。
        - 多文件分享会预取子项（`file_items`），单文件为 `[]`。
        """
        from core.utils import get_now, pagination

        page, size, offset = pagination(page, size)
        now = await get_now()
        # 排除收件箱文件：用反向关联 JOIN 完成（collection_files 关联存在即排除），
        # 避免每次分页请求全表加载 CollectionFile 的 file_code_id 列表到内存
        query = FileCodes.exclude(collection_files__id__isnull=False).filter(prefix__icontains=keyword)

        # 状态筛选（多选，逗号分隔：active=有效 / expired=已过期；两者都选=全部）
        # 过期条件：时间过期（expired_at < now 且 非次数模式）或 次数用尽（次数模式且剩余 <= 0）
        expired_q = _expired_q(now)
        statuses = [s for s in status.split(",") if s in ("active", "expired")]
        if statuses and "active" not in statuses:
            query = query.filter(expired_q)          # 仅 expired
        elif statuses and "expired" not in statuses:
            query = query.exclude(expired_q)         # 仅 active
        # active+expired 或空 → 不过滤（全部）

        health = (health or "").strip().lower()
        health_q = _health_q(health, now)
        if health_q is not None:
            query = query.filter(health_q)

        total = await query.count()
        # prefetch items 消除多文件子项列表的 N+1 查询
        files = await query.limit(size).offset(offset).prefetch_related("items")

        result = []
        for f in files:
            is_expired = _is_expired_now(f, now)
            is_text = bool(f.remark) and not f.is_multi_file and not f.uuid_file_name
            health_info = _derive_health(
                is_expired=is_expired,
                is_multi_file=f.is_multi_file,
                has_file_name=bool(f.uuid_file_name),
                has_text=is_text,
                expired_at=f.expired_at,
                expired_count=f.expired_count,
                used_count=f.used_count,
                created_at=f.created_at,
                now=now,
            )
            item = {
                "id": f.id,
                "code": f.code,
                "prefix": f.prefix,
                "suffix": f.suffix,
                "size": f.size,
                "remark": f.remark or None,  # 文本分享内容（备注字段）
                "used_count": f.used_count,
                "expired_at": f.expired_at.isoformat() if f.expired_at else None,
                "expired_count": f.expired_count,
                "expire_style": f.expire_style,
                "expire_value": f.expire_value,
                "created_at": f.created_at.isoformat() if f.created_at else None,
                "is_multi_file": f.is_multi_file,
                "file_count": 0,
                "file_items": [],
                # ===== 由后端统一给出的状态口径（前端不再本地判定过期）=====
                "status": "expired" if is_expired else "active",
                "is_expired": is_expired,
                "is_text": is_text,
                "is_chunked": f.is_chunked,
                "has_file": bool(f.uuid_file_name) or f.is_multi_file,
                "health_state": health_info["state"],
                "health_severity": health_info["severity"],
                "health_reasons": health_info["reasons"],
            }
            # 多文件分享，获取子文件列表（已预取，无需逐条查询）
            if f.is_multi_file:
                items = f.items or []
                item["file_count"] = len(items)
                item["file_items"] = [
                    {
                        "id": i.id,
                        "file_name": i.file_name,
                        "file_size": i.file_size,
                    }
                    for i in items
                ]
            result.append(item)

        return result, total

    # ===== 列表视图预设 =====
    # 存 KeyValue 而不是建表：预设是"某个管理员的个人视图偏好"，量级永远在几十条
    # 以内，为它加一张表 + 迁移 + 前端 CRUD 契约的成本远高于收益。
    # 代价是没有类型约束，因此读取侧全部做了归一（见 _normalize_preset）。
    VIEW_PRESETS_KEY = "admin_file_view_presets"
    VIEW_PRESET_MAX = 20
    VIEW_PRESET_NAME_MAX = 40
    # 预设里允许保存的筛选项。**故意不含 page/size**：预设描述的是"看哪一批"，
    # 不是"翻到第几页"——把页码存进去，套用时大概率落到一个空页上。
    VIEW_PRESET_FILTER_KEYS = ("keyword", "status", "health", "sort_by", "sort_order")

    async def list_file_view_presets(self) -> dict:
        presets = await self._load_view_presets()
        return {"items": presets, "total": len(presets), "max": self.VIEW_PRESET_MAX}

    async def save_file_view_preset(self, preset_id: str | None, name: str, filters: dict) -> dict:
        """新建或更新一个预设（`preset_id` 为空即新建）。

        副作用：写 KeyValue + 审计。名称重复时**更新同名的那个**而不是拒绝：
        管理员的真实意图是"把当前筛选覆盖成这个名字"，报错只会逼他去先删。
        """
        presets = await self._load_view_presets()
        clean_name = self._normalize_preset_name(name)
        clean_filters = self._normalize_preset_filters(filters)
        now = await self._preset_now()

        target = None
        if preset_id:
            target = next((p for p in presets if p["id"] == preset_id), None)
            if target is None:
                raise HTTPException(status_code=404, detail="视图预设不存在")
        else:
            target = next((p for p in presets if p["name"] == clean_name), None)
            if target is None and len(presets) >= self.VIEW_PRESET_MAX:
                raise HTTPException(
                    status_code=400,
                    detail=f"最多保存 {self.VIEW_PRESET_MAX} 个视图预设，请先删除不用的",
                )

        if target is None:
            target = {
                "id": f"vp-{uuid.uuid4().hex[:10]}",
                "name": clean_name,
                "filters": clean_filters,
                "created_at": now,
                "updated_at": now,
            }
            presets.append(target)
            action = "file_view_preset_create"
        else:
            # 改名撞上另一个已有预设：合并到被撞的那条，避免出现两个同名项
            # （前端下拉只能显示名字，同名等于无法区分）。
            duplicate = next(
                (p for p in presets if p["name"] == clean_name and p["id"] != target["id"]),
                None,
            )
            target["name"] = clean_name
            target["filters"] = clean_filters
            target["updated_at"] = now
            if duplicate is not None:
                presets = [p for p in presets if p["id"] != duplicate["id"]]
            action = "file_view_preset_update"

        await self._save_view_presets(presets)
        await record(
            action,
            target_type="view_preset",
            target_id=target["id"],
            result="success",
            # 只记预设名与筛选项，不写任何文件内容
            detail=f"预设名称：{clean_name}；筛选：{clean_filters}",
            actor="admin",
        )
        return target

    async def delete_file_view_preset(self, preset_id: str) -> dict:
        presets = await self._load_view_presets()
        target = next((p for p in presets if p["id"] == preset_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="视图预设不存在")
        # 审计先写后删：删完就拿不到名字了（与删除文件同一原则）
        await record(
            "file_view_preset_delete",
            target_type="view_preset",
            target_id=preset_id,
            result="success",
            detail=f"预设名称：{target['name']}",
            actor="admin",
        )
        remaining = [p for p in presets if p["id"] != preset_id]
        await self._save_view_presets(remaining)
        return {"id": preset_id, "total": len(remaining)}

    async def _load_view_presets(self) -> list[dict]:
        row = await KeyValue.filter(key=self.VIEW_PRESETS_KEY).first()
        raw = row.value if row and isinstance(row.value, list) else []
        presets = []
        for item in raw:
            normalized = self._normalize_preset(item)
            if normalized is not None:
                presets.append(normalized)
        return presets

    async def _save_view_presets(self, presets: list[dict]) -> None:
        # 用 update_or_create 而不是 update：首次保存时记录还不存在，
        # `filter().update()` 会静默影响 0 行（表现为"保存成功但刷新就没了"）。
        await KeyValue.update_or_create(
            key=self.VIEW_PRESETS_KEY, defaults={"value": presets}
        )

    @staticmethod
    async def _preset_now() -> str:
        from core.utils import get_now

        return (await get_now()).isoformat(timespec="seconds")

    def _normalize_preset(self, item) -> dict | None:
        """把库里的历史/脏数据收敛成合法形状；认不出来的直接丢弃。

        为什么要丢弃而不是抛错：预设是"锦上添花"的功能，一条坏数据不该让
        整个列表接口 500、把管理员挡在文件管理之外。
        """
        if not isinstance(item, dict):
            return None
        name = str(item.get("name") or "").strip()[: self.VIEW_PRESET_NAME_MAX]
        if not name:
            return None
        preset_id = str(item.get("id") or "").strip()
        if not preset_id:
            preset_id = f"vp-{uuid.uuid4().hex[:10]}"
        filters = item.get("filters") if isinstance(item.get("filters"), dict) else {}
        return {
            "id": preset_id,
            "name": name,
            "filters": self._normalize_preset_filters(filters),
            "created_at": str(item.get("created_at") or ""),
            "updated_at": str(item.get("updated_at") or ""),
        }

    def _normalize_preset_name(self, name: str) -> str:
        clean = str(name or "").strip()
        if not clean:
            raise HTTPException(status_code=400, detail="预设名称不能为空")
        if len(clean) > self.VIEW_PRESET_NAME_MAX:
            raise HTTPException(
                status_code=400, detail=f"预设名称不能超过 {self.VIEW_PRESET_NAME_MAX} 个字符"
            )
        return clean

    def _normalize_preset_filters(self, filters) -> dict:
        """只保留已知键并做值域收敛。

        `status` 与 `health` 的非法值直接清空（等价于"全部"），不抛错：
        套用一个旧预设时，若某个枚举已经下线，用户期望的是"其余条件照常生效"，
        而不是整条预设点不动。
        """
        raw = filters if isinstance(filters, dict) else {}
        status_values = [
            s for s in str(raw.get("status") or "").split(",") if s in ("active", "expired")
        ]
        health = str(raw.get("health") or "").strip().lower()
        if health not in FileService.HEALTH_FILTERS:
            health = ""
        sort_by = str(raw.get("sort_by") or "created_at").strip().lower()
        if sort_by not in ("created_at", "updated_at", "expired_at", "used_count", "file_count", "prefix"):
            sort_by = "created_at"
        sort_order = "asc" if str(raw.get("sort_order") or "").strip().lower() == "asc" else "desc"
        return {
            "keyword": str(raw.get("keyword") or "").strip()[:100],
            "status": ",".join(status_values),
            "health": health,
            "sort_by": sort_by,
            "sort_order": sort_order,
        }

    async def health_summary(self) -> dict:
        """全站健康度汇总（后台顶部统计条用）。

        只取判定需要的几列，不 prefetch 子项：这是"看一眼概览"的接口，
        数据库里有多少行就要过多少行，多加一个 `items` 预取会让开销翻几倍。

        **刻意不放进 `file/list`**：列表每翻一页都算一遍全表汇总，代价与翻页次数
        成正比，而汇总值在翻页时根本不变。独立接口 + 前端只在切换筛选/刷新时调用。
        """
        from core.utils import get_now

        now = await get_now()
        rows = await FileCodes.exclude(collection_files__id__isnull=False).values(
            "expired_at", "expired_count", "used_count", "created_at",
            "is_multi_file", "uuid_file_name", "remark",
        )
        summary = {
            "total": 0,
            "active_count": 0,
            "expired_count": 0,
            "text_count": 0,
            "file_count": 0,
            "health_attention_count": 0,
            "health_danger_count": 0,
            "health_warning_count": 0,
            "health_info_count": 0,
            "healthy_count": 0,
            "permanent_count": 0,
            "expiring_soon_count": 0,
            "exhausting_count": 0,
            "storage_issue_count": 0,
            "never_retrieved_count": 0,
        }
        for row in rows:
            summary["total"] += 1
            is_expired = _is_expired_dict(row, now)
            is_text = bool(row["remark"]) and not row["is_multi_file"] and not row["uuid_file_name"]
            info = _derive_health(
                is_expired=is_expired,
                is_multi_file=bool(row["is_multi_file"]),
                has_file_name=bool(row["uuid_file_name"]),
                has_text=is_text,
                expired_at=row["expired_at"],
                expired_count=int(row["expired_count"] or 0),
                used_count=int(row["used_count"] or 0),
                created_at=row["created_at"],
                now=now,
            )
            summary["expired_count" if is_expired else "active_count"] += 1
            summary["text_count" if is_text else "file_count"] += 1
            if info["state"] == "permanent":
                summary["permanent_count"] += 1
            if info["severity"] == "success":
                summary["healthy_count"] += 1
            elif info["severity"] == "warning":
                summary["health_warning_count"] += 1
                summary["health_attention_count"] += 1
            elif info["severity"] == "danger":
                summary["health_danger_count"] += 1
                summary["health_attention_count"] += 1
            elif info["severity"] == "info":
                summary["health_info_count"] += 1
            reasons = info["reasons"]
            if "expires_soon" in reasons:
                summary["expiring_soon_count"] += 1
            if "exhausting" in reasons:
                summary["exhausting_count"] += 1
            if "storage_metadata_incomplete" in reasons:
                summary["storage_issue_count"] += 1
            if "never_retrieved" in reasons:
                summary["never_retrieved_count"] += 1
        return summary


class ConfigService:
    """系统配置读写：对外脱敏、对内加密、改完热生效。"""

    def get_config(self):
        """导出完整配置，**敏感字段替换为 `******`**。

        脱敏是"读时"而不是"存时"做的：库里存的是密文，只有这里会在出口处掩盖，
        因此新增敏感字段只需加入 `SENSITIVE_KEYS`，无需改存储逻辑。
        """
        from core.utils import SENSITIVE_KEYS
        config = dict(settings.items())
        # 脱敏敏感字段
        for key in SENSITIVE_KEYS:
            if key in config and config[key]:
                config[key] = "******"
        # admin_token 不在 SENSITIVE_KEYS（它是口令哈希、不是可解密凭据），
        # 但哈希同样不应回给管理端配置表单，单独按占位符掩盖。
        # 不能把它塞进 SENSITIVE_KEYS：那会让明文口令在 update_config 里被
        # encrypt_value 当成凭据加密，登录就再也验不过了。
        if config.get("admin_token"):
            config["admin_token"] = "******"
        return config

    async def update_config(self, data: dict):
        """合并写入配置并热生效。

        前提：`data` 已由 `UpdateConfigRequest` 白名单过滤（见 apps/admin/schemas.py），
        **本方法不再做白名单判断**，只做二次校验。直接传入任意 dict 会写入非法键。

        处理顺序是有讲究的，不要调换：
        1. 口令：空/占位符视为"不修改"，明文才哈希（已是哈希值则原样保留，
           避免把哈希当明文再哈希一次导致永远登不进去）
        2. 敏感字段：占位符继承库中旧值 → 明文加密存储
        3. 数值字段：转 int/float，限速与配额类拒绝负数
        4. 落库 + 同步到运行时 `settings` + 刷新 IP 限流实例

        副作用：写库、改进程内 `settings`（**含解密后的明文凭据**）、
        调用 `core.config._sync_ip_limits` 就地更新限流阈值。
        最后一步刻意不重新构造限流实例，避免替换掉被调用方持有的引用。

        安全提示：敏感字段用 Fernet 加密，密钥优先取环境变量 `ENCRYPTION_KEY`；
        未配置时回退到由 `admin_token` 派生——**改管理员口令会让存量密文解不开**，
        故生产环境必须先配 `ENCRYPTION_KEY`。
        """
        from core.utils import hash_password, is_password_hashed, encrypt_value, decrypt_value, is_encrypted, SENSITIVE_KEYS

        # 读取现有配置，用于继承"脱敏占位符"对应的真实凭据
        config_record = await KeyValue.filter(key="settings").first()
        existing_config = config_record.value if config_record and config_record.value else {}

        # 文件数量上限统一口径：maxMultiFileCount 与 maxSendFiles 指的是同一件事，
        # 服务端真正读取的是 maxSendFiles（POST / 也只回传它）。后台表单「保存设置」
        # 是整份配置回传，两个键会同时出现；若值不同必须强制以 maxSendFiles 为准，
        # 否则 config/get 会显示两个不同的数，形成「保存成功但值不一致」的误导。
        if "maxSendFiles" in data:
            data["maxMultiFileCount"] = data["maxSendFiles"]
        elif "maxMultiFileCount" in data:
            data["maxSendFiles"] = data["maxMultiFileCount"]

        # 管理员密码：留空或占位符表示不修改（防止误操作改坏密码）
        admin_token = data.get("admin_token")
        if admin_token is None or str(admin_token).strip() == "" or admin_token == "******":
            data.pop("admin_token", None)
        elif not is_password_hashed(admin_token):
            data["admin_token"] = hash_password(admin_token)

        # 先记录需要在循环后删除的键：迭代过程中直接 pop 会触发
        # RuntimeError: dictionary changed size during iteration。
        drop_keys = []
        for key, value in data.items():
            if key not in settings.default_config:
                continue
            # WebSocket 独立地址会下发给所有访客，填错一次会让全部房间/收件箱断连，
            # 因此服务端强制收敛：去空白与尾斜杠、拦危险/未知协议、限长度。
            if key == "wsBaseUrl":
                raw_ws = str(value or "").strip().rstrip("/")
                if raw_ws:
                    low_ws = raw_ws.lower()
                    if low_ws.startswith(("javascript:", "data:", "file:", "vbscript:")) or (
                        "://" in raw_ws
                        and not low_ws.startswith(("http://", "https://", "ws://", "wss://"))
                    ):
                        raise HTTPException(status_code=400, detail="WebSocket 地址协议不合法")
                    if len(raw_ws) > 255:
                        raise HTTPException(status_code=400, detail="WebSocket 地址过长")
                data[key] = raw_ws
                continue
            # 跳过脱敏占位符/空值：继承数据库中的真实凭据（空值表示不修改）
            if key in SENSITIVE_KEYS and (value == "******" or value == ""):
                if key in existing_config:
                    data[key] = existing_config[key]
                else:
                    drop_keys.append(key)
                continue
            # 加密敏感字段（跳过已加密值）
            if key in SENSITIVE_KEYS and isinstance(value, str) and value and not is_encrypted(value):
                data[key] = encrypt_value(value)
            if key in [
                "errorCount",
                "errorMinute",
                "adminSessionExpireDays",
                "fileMagicCheck",
                "maxCollectionFiles",
                "maxSendFiles",
                "maxMultiFileCount",
                "maxTextLength",
                "mcpRequireToken",
                "onedrive_proxy",
                "openUpload",
                "port",
                "s3_proxy",
                "showAdminEntry",
                "uploadRateLimitCount",
                "uploadMinute",
                "uploadSize",
                "directRelayEnabled",
                "directRelaySpeedLimit",
                "expiredRetentionValue",
                "chunkExpireHours",
            ]:
                try:
                    data[key] = int(value)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"配置项 {key} 必须是整数")
                # 限速/配额/时长类配置不允许负数
                if data[key] < 0 and key in {
                    "errorCount", "errorMinute", "maxCollectionFiles",
                    "maxSendFiles", "maxMultiFileCount", "maxTextLength", "uploadRateLimitCount", "uploadMinute",
                    "uploadSize", "directRelaySpeedLimit", "expiredRetentionValue",
                    "chunkExpireHours",
                }:
                    raise HTTPException(status_code=400, detail=f"配置项 {key} 不能为负数")
                if key == "chunkExpireHours" and data[key] < 1:
                    raise HTTPException(status_code=400, detail="分片会话回收时长不能小于 1 小时")
                # 会话有效期上限 365 天：Token 泄漏时过期是唯一的兜底手段，
                # 允许填 10 年等于让"退出登录"成为唯一防线（而无状态 JWT 根本没有退出）。
                if key == "adminSessionExpireDays" and not (1 <= data[key] <= 365):
                    raise HTTPException(status_code=400, detail="后台会话有效期必须是 1~365 天")
            elif key in ["opacity"]:
                try:
                    data[key] = float(value)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"配置项 {key} 必须是数字")

        for key in drop_keys:
            data.pop(key, None)

        await KeyValue.filter(key="settings").update(
            value={**existing_config, **{k: v for k, v in data.items() if k in settings.default_config}}
        )
        for k, v in data.items():
            # 敏感字段运行时使用解密后的明文，避免写入密文到内存配置
            if k in SENSITIVE_KEYS and is_encrypted(v):
                settings.__setattr__(k, decrypt_value(v))
            else:
                settings.__setattr__(k, v)
        _sync_ip_limits()
