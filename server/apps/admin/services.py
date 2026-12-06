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
from apps.base.models import CollectionBox, CollectionFile, FileCodes, KeyValue, Room, RoomCachedFile, RoomMessage
from apps.admin.view_presets import PresetSpec, ViewPresetStore
from fastapi import HTTPException
from tortoise.expressions import Q
from tortoise.functions import Count
from core.utils import get_now, hash_password, is_password_hashed, pagination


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


# ===== 收件箱 / 房间的健康度 =====
# 这两个列表与文件列表共用同一套「state / severity / reasons」模型（见 `_derive_health`），
# 但判定依据不同：它们没有物理文件元数据，而有各自的码与容量。
#
# **筛选值刻意不含依赖计数的条件**（收件箱「满箱」、房间「空房间」）：
# Tortoise 不支持 HAVING，在 Python 侧过滤会让 `total` 与实际结果不符（翻页出现空页、
# 同一行出现在两页）。这类异常只进 `health_reasons` 供徽章显示，不参与筛选。
COLLECTION_HEALTH_FILTERS = (
    "expired",
    "expires_soon",
    "delivery_expired",
    "retrieve_expired",
    "permanent",
    "danger",
    "warning",
    "attention",
    "healthy",
)

ROOM_HEALTH_FILTERS = (
    "expired",
    "expires_soon",
    "exhausting",
    "permanent",
    "danger",
    "warning",
    "attention",
    "healthy",
)


def _collection_expired_q(now) -> Q:
    """收件箱整箱过期 —— 口径与 `CollectionBox.is_expired()` 一致。

    `expired_at` 为 NULL 时 SQL 里 `NULL < now` 恒为假，等价于「不过期」，
    与模型方法里 `expired_at is None → False` 对齐，不需要额外判空。
    """
    return ~Q(expire_style="forever") & Q(expired_at__lt=now)


def _collection_delivery_expired_q(now) -> Q:
    """投递码是否已过期（过期后无法再往箱里投件）。"""
    return ~Q(delivery_expire_style="forever") & Q(delivery_expired_at__lt=now)


def _collection_retrieve_expired_q(now) -> Q:
    """取件码是否已过期（过期后箱里已有文件取不走）。"""
    return ~Q(retrieve_expire_style="forever") & Q(retrieve_expired_at__lt=now)


def _collection_health_q(name: str, now) -> Q | None:
    """收件箱健康度筛选 → SQL 条件；`all` / 未知值返回 None（不过滤）。"""
    expired = _collection_expired_q(now)
    expiring_soon = (
        ~Q(expire_style="forever")
        & Q(expired_at__gte=now)
        & Q(expired_at__lt=now + HEALTH_SOON_WINDOW)
    )
    delivery_expired = _collection_delivery_expired_q(now)
    retrieve_expired = _collection_retrieve_expired_q(now)
    permanent = Q(expire_style="forever")

    mapping = {
        "expired": expired,
        "expires_soon": expiring_soon,
        "delivery_expired": delivery_expired,
        "retrieve_expired": retrieve_expired,
        "permanent": permanent,
        "danger": expired,
        "warning": expiring_soon | delivery_expired | retrieve_expired,
        "attention": expired | expiring_soon | delivery_expired | retrieve_expired,
        # 排除法与文件列表同理由：正向条件漏一项就会静默漏筛
        "healthy": ~expired & ~expiring_soon & ~delivery_expired & ~retrieve_expired,
    }
    return mapping.get(name)


def _room_expired_q(now) -> Q:
    """房间过期 —— 口径与 `Room.is_expired()` 一致（次数模式看剩余次数）。"""
    count_expired = Q(expire_style="count", expired_count__lte=0)
    time_expired = ~Q(expire_style__in=["count", "forever"]) & Q(expired_at__lt=now)
    return count_expired | time_expired


def _room_health_q(name: str, now) -> Q | None:
    """房间健康度筛选 → SQL 条件；`all` / 未知值返回 None（不过滤）。"""
    expired = _room_expired_q(now)
    expiring_soon = (
        ~Q(expire_style__in=["count", "forever"])
        & Q(expired_at__gte=now)
        & Q(expired_at__lt=now + HEALTH_SOON_WINDOW)
    )
    exhausting = Q(expire_style="count", expired_count=1)
    permanent = Q(expire_style="forever")
    warning = expiring_soon | exhausting

    mapping = {
        "expired": expired,
        "expires_soon": expiring_soon,
        "exhausting": exhausting,
        "permanent": permanent,
        "danger": expired,
        "warning": warning,
        "attention": expired | warning,
        "healthy": ~expired & ~warning,
    }
    return mapping.get(name)


def _derive_collection_health(
    is_expired: bool,
    expire_style: str,
    expired_at,
    delivery_expired: bool,
    retrieve_expired: bool,
    file_count: int,
    max_files: int,
    created_at,
    now,
) -> dict:
    """派生收件箱健康度：`(state, severity, reasons)`。

    收件箱有三个**互相独立**的过期点（整箱 / 投递码 / 取件码），这是它比文件分享复杂
    的地方：整箱还有效，投递码却可能已经过期（收不到新件），或者取件码过期（已有文件
    取不走）。三者压成一个「有效/过期」会丢掉「到底哪一环坏了」，管理员也就不知道该
    续哪个。

    `full`（已满）依赖计数，只进 reasons 不进筛选（见模块内 `COLLECTION_HEALTH_FILTERS`
    上面的说明）。
    """
    now_naive = _as_naive(now)
    created = _as_naive(created_at)
    expires = _as_naive(expired_at)
    reasons: list[str] = []

    if is_expired:
        return {"state": "expired", "severity": "danger", "reasons": ["expired"]}

    is_permanent = expire_style == "forever"
    if is_permanent:
        reasons.append("permanent")
    elif expires is not None and now_naive is not None and expires < now_naive + HEALTH_SOON_WINDOW:
        reasons.append("expires_soon")

    if delivery_expired:
        reasons.append("delivery_expired")
    if retrieve_expired:
        reasons.append("retrieve_expired")
    if max_files > 0 and file_count >= max_files:
        reasons.append("full")

    # 建箱超过一天还一件没收到：可能是链接没发出去，也可能是垃圾箱，
    # 都属于「该看一眼」而不是「出故障」，所以给 info 而不是 warning
    old_enough = created is not None and now_naive is not None and created < now_naive - HEALTH_SOON_WINDOW
    if file_count == 0 and old_enough and not is_permanent:
        reasons.append("empty")

    if any(r in reasons for r in ("expires_soon", "delivery_expired", "retrieve_expired", "full")):
        severity = "warning"
    elif "empty" in reasons:
        severity = "info"
    else:
        severity = "success"

    return {
        "state": "permanent" if is_permanent else "active",
        "severity": severity,
        "reasons": reasons,
    }


def _derive_room_health(
    is_expired: bool,
    expire_style: str,
    expired_at,
    expired_count: int,
    message_count: int,
    cached_count: int,
    created_at,
    now,
) -> dict:
    """派生房间健康度：`(state, severity, reasons)`。

    房间的「过期」有两种模式（时间点 / 剩余会话次数），所以「即将过期」也要分两种
    说法：`expires_soon`（时间）与 `exhausting`（次数只剩 1）。用同一个词会误导——
    管理员看到「即将过期」可能去延长时间，而实际该加的是次数。

    `empty`（建了房间但从没用过）同样依赖计数，只进 reasons 不进筛选。
    """
    now_naive = _as_naive(now)
    created = _as_naive(created_at)
    expires = _as_naive(expired_at)
    reasons: list[str] = []

    if is_expired:
        return {"state": "expired", "severity": "danger", "reasons": ["expired"]}

    is_permanent = expire_style == "forever"
    if is_permanent:
        reasons.append("permanent")
    elif expire_style == "count":
        if expired_count == 1:
            reasons.append("exhausting")
    elif expires is not None and now_naive is not None and expires < now_naive + HEALTH_SOON_WINDOW:
        reasons.append("expires_soon")

    old_enough = created is not None and now_naive is not None and created < now_naive - HEALTH_SOON_WINDOW
    if message_count == 0 and cached_count == 0 and old_enough and not is_permanent:
        reasons.append("empty")

    if reasons.count("exhausting") or "expires_soon" in reasons:
        severity = "warning"
    elif "empty" in reasons:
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
    # 读写机制在 `apps/admin/view_presets.py`（文件 / 收件箱 / 房间共用一套），
    # 这里只负责绑定本列表的取值域。**故意不含 page/size**：预设描述的是
    # "看哪一批"而不是"翻到第几页"，存了页码套用时大概率落到空页上。
    VIEW_PRESET_SPEC = PresetSpec(
        key="admin_file_view_presets",
        audit_prefix="file",
        label="文件",
        statuses=("active", "expired"),
        health_filters=HEALTH_FILTERS,
        sort_fields=(
            "created_at", "updated_at", "expired_at", "used_count", "file_count", "prefix",
        ),
    )

    def _preset_store(self) -> ViewPresetStore:
        # 每次新建：store 无状态，但跟着类属性走可以让 spec 的替换在测试里生效
        return ViewPresetStore(self.VIEW_PRESET_SPEC)

    async def list_file_view_presets(self) -> dict:
        return await self._preset_store().list_presets()

    async def save_file_view_preset(self, preset_id: str | None, name: str, filters: dict) -> dict:
        """新建或更新一个预设（`preset_id` 为空即新建）。副作用：写 KeyValue + 审计。"""
        return await self._preset_store().save(preset_id, name, filters)

    async def delete_file_view_preset(self, preset_id: str) -> dict:
        return await self._preset_store().delete(preset_id)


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


class CollectionService:
    """收件箱管理：后台列表、健康度汇总、列表视图预设。

    ## 为什么独立成类而不塞进 FileService
    两者的数据主体、健康度判定依据、可筛字段都不同：收件箱有**三个互相独立**的
    过期点（整箱 / 投递码 / 取件码），文件有物理文件元数据。合并到一个方法里，
    之后任何一处口径调整都得重读另一半无关逻辑，改错的概率大于省下的行数。
    """

    # 与 `apps/admin/views.collection_list` 的 status 参数取值一致
    STATUS_FILTERS = ("active", "expired")

    VIEW_PRESET_SPEC = PresetSpec(
        key="admin_collection_view_presets",
        audit_prefix="collection",
        label="收件箱",
        statuses=("active", "expired"),
        health_filters=COLLECTION_HEALTH_FILTERS,
        # 只留 created_at：列排序目前是前端对当前页做的本地排序，后端不执行，
        # 把"文件数/取件次数"存进预设会让用户以为套用后就按那个排。
        sort_fields=("created_at",),
    )

    def _preset_store(self) -> ViewPresetStore:
        return ViewPresetStore(self.VIEW_PRESET_SPEC)

    async def list_view_presets(self) -> dict:
        return await self._preset_store().list_presets()

    async def save_view_preset(self, preset_id: str | None, name: str, filters: dict) -> dict:
        return await self._preset_store().save(preset_id, name, filters)

    async def delete_view_preset(self, preset_id: str) -> dict:
        return await self._preset_store().delete(preset_id)

    async def list_collections(
        self, page: int, size: int, keyword: str = "", status: str = "", health: str = ""
    ) -> tuple[list[dict], int]:
        """收件箱列表（分页 + 关键字 + 有效/过期 + 健康度）。

        关键字同时匹配标题与三码：管理员往往只拿到用户报过来的其中一个码，
        要求他先分辨是哪种码不现实。

        `health` 非法值按"不过滤"处理（与文件列表一致）：前端发了个后端不认识的
        枚举，不该把列表清空。
        """
        page, size, offset = pagination(page, size)
        now = await get_now()
        query = CollectionBox.all().order_by("-created_at")
        if keyword:
            query = query.filter(
                Q(title__icontains=keyword)
                | Q(collection_code__icontains=keyword)
                | Q(delivery_code__icontains=keyword)
                | Q(retrieve_code__icontains=keyword)
            )

        statuses = [s for s in status.split(",") if s in self.STATUS_FILTERS]
        expired_q = _collection_expired_q(now)
        if statuses and "active" not in statuses:
            query = query.filter(expired_q)          # 仅 expired
        elif statuses and "expired" not in statuses:
            query = query.exclude(expired_q)         # 仅 active

        health_q = _collection_health_q((health or "").strip().lower(), now)
        if health_q is not None:
            query = query.filter(health_q)

        total = await query.count()
        # annotate 聚合文件数，消除 N+1
        boxes = await query.annotate(file_count=Count("files")).limit(size).offset(offset)

        # 本页投递文件的取件次数一次性汇总，避免逐箱查询
        box_ids = [b.id for b in boxes]
        used_by_box: dict = {}
        if box_ids:
            cfiles = await CollectionFile.filter(collection_id__in=box_ids).prefetch_related("file_code")
            for cf in cfiles:
                if cf.file_code_id and cf.file_code:
                    used_by_box[cf.collection_id] = (
                        used_by_box.get(cf.collection_id, 0) + (cf.file_code.used_count or 0)
                    )

        result = []
        for box in boxes:
            file_count = box.file_count or 0
            is_expired = await box.is_expired()
            is_delivery_expired = await box.is_delivery_expired()
            is_retrieve_expired = await box.is_retrieve_expired()
            health_info = _derive_collection_health(
                is_expired=is_expired,
                expire_style=box.expire_style,
                expired_at=box.expired_at,
                delivery_expired=is_delivery_expired,
                retrieve_expired=is_retrieve_expired,
                file_count=file_count,
                max_files=box.max_files or 0,
                created_at=box.created_at,
                now=now,
            )
            result.append({
                "id": box.id,
                "collection_code": box.collection_code,
                "delivery_code": box.delivery_code,
                "retrieve_code": box.retrieve_code,
                "title": box.title,
                "description": box.description,
                # 详情页要展示"谁建的、从哪建的"——治理垃圾箱时这两个字段是唯一线索
                "creator_name": box.creator_name or "",
                "creator_ip": box.creator_ip or "",
                "max_files": box.max_files,
                "file_count": file_count,
                "used_count": used_by_box.get(box.id, 0),
                "delivery_count": box.delivery_count,
                "delivery_used_count": box.delivery_used_count or 0,
                "is_expired": is_expired,
                "is_delivery_expired": is_delivery_expired,
                "is_retrieve_expired": is_retrieve_expired,
                "expire_style": box.expire_style,
                "expire_value": box.expire_value,
                "expired_at": box.expired_at.isoformat() if box.expired_at else None,
                "delivery_expire_style": box.delivery_expire_style,
                "delivery_expire_value": box.delivery_expire_value,
                "delivery_expired_at": box.delivery_expired_at.isoformat() if box.delivery_expired_at else None,
                "retrieve_expire_style": box.retrieve_expire_style,
                "retrieve_expire_value": box.retrieve_expire_value,
                "retrieve_expired_at": box.retrieve_expired_at.isoformat() if box.retrieve_expired_at else None,
                "created_at": box.created_at.isoformat(),
                # ===== 后端统一给出的状态/健康度口径（前端不再本地判定）=====
                "status": "expired" if is_expired else "active",
                "health_state": health_info["state"],
                "health_severity": health_info["severity"],
                "health_reasons": health_info["reasons"],
            })

        return result, total

    async def health_summary(self) -> dict:
        """全站收件箱健康度汇总（统计条用）。

        与 `/collection/list` 分开的理由同文件汇总：翻页时汇总值不变，
        放进列表接口等于每页重算一次全表。
        """
        now = await get_now()
        rows = await CollectionBox.all().values(
            "id", "expire_style", "expired_at",
            "delivery_expire_style", "delivery_expired_at",
            "retrieve_expire_style", "retrieve_expired_at",
            "max_files", "created_at",
        )
        # 文件数一次分组聚合，不逐箱 COUNT
        file_counts: dict = {}
        for row in await CollectionFile.all().group_by("collection_id").annotate(cnt=Count("id")):
            file_counts[row.collection_id] = row.cnt or 0

        summary = {
            "total": 0,
            "active_count": 0,
            "expired_count": 0,
            "total_files": 0,
            "health_attention_count": 0,
            "health_danger_count": 0,
            "health_warning_count": 0,
            "health_info_count": 0,
            "healthy_count": 0,
            "permanent_count": 0,
            "expiring_soon_count": 0,
            "delivery_expired_count": 0,
            "retrieve_expired_count": 0,
            "full_count": 0,
            "empty_count": 0,
        }
        now_naive = _as_naive(now)
        for row in rows:
            file_count = file_counts.get(row["id"], 0)
            summary["total"] += 1
            summary["total_files"] += file_count
            is_expired = (
                row["expire_style"] != "forever"
                and row["expired_at"] is not None
                and _as_naive(row["expired_at"]) < now_naive
            )
            is_delivery_expired = (
                row["delivery_expire_style"] != "forever"
                and row["delivery_expired_at"] is not None
                and _as_naive(row["delivery_expired_at"]) < now_naive
            )
            is_retrieve_expired = (
                row["retrieve_expire_style"] != "forever"
                and row["retrieve_expired_at"] is not None
                and _as_naive(row["retrieve_expired_at"]) < now_naive
            )
            info = _derive_collection_health(
                is_expired=is_expired,
                expire_style=row["expire_style"],
                expired_at=row["expired_at"],
                delivery_expired=is_delivery_expired,
                retrieve_expired=is_retrieve_expired,
                file_count=file_count,
                max_files=row["max_files"] or 0,
                created_at=row["created_at"],
                now=now,
            )
            summary["expired_count" if is_expired else "active_count"] += 1
            if info["state"] == "permanent":
                summary["permanent_count"] += 1
            severity = info["severity"]
            if severity == "success":
                summary["healthy_count"] += 1
            elif severity == "warning":
                summary["health_warning_count"] += 1
                summary["health_attention_count"] += 1
            elif severity == "danger":
                summary["health_danger_count"] += 1
                summary["health_attention_count"] += 1
            elif severity == "info":
                summary["health_info_count"] += 1
            reasons = info["reasons"]
            if "expires_soon" in reasons:
                summary["expiring_soon_count"] += 1
            if "delivery_expired" in reasons:
                summary["delivery_expired_count"] += 1
            if "retrieve_expired" in reasons:
                summary["retrieve_expired_count"] += 1
            if "full" in reasons:
                summary["full_count"] += 1
            if "empty" in reasons:
                summary["empty_count"] += 1
        return summary


class RoomService:
    """房间管理：后台列表、健康度汇总、列表视图预设。

    `online_count` **不在本类计算**：它来自 WebSocket 连接表（`ws_manager`），
    属于「运行时事实」而不是「库内事实」。放在这里会让 service 依赖全局连接状态，
    测试里起一个不连 WS 的实例就永远为 0。由视图层补齐。
    """

    STATUS_FILTERS = ("active", "expired")

    VIEW_PRESET_SPEC = PresetSpec(
        key="admin_room_view_presets",
        audit_prefix="room",
        label="房间",
        statuses=("active", "expired"),
        health_filters=ROOM_HEALTH_FILTERS,
        sort_fields=("created_at",),
    )

    def _preset_store(self) -> ViewPresetStore:
        return ViewPresetStore(self.VIEW_PRESET_SPEC)

    async def list_view_presets(self) -> dict:
        return await self._preset_store().list_presets()

    async def save_view_preset(self, preset_id: str | None, name: str, filters: dict) -> dict:
        return await self._preset_store().save(preset_id, name, filters)

    async def delete_view_preset(self, preset_id: str) -> dict:
        return await self._preset_store().delete(preset_id)

    async def list_rooms(
        self, page: int, size: int, keyword: str = "", status: str = "", health: str = ""
    ) -> tuple[list[dict], int]:
        """房间列表（分页 + 关键字 + 有效/过期 + 健康度）。"""
        page, size, offset = pagination(page, size)
        keyword = keyword.strip()
        now = await get_now()
        query = Room.all().order_by("-created_at")
        if keyword:
            query = query.filter(
                Q(room_code__icontains=keyword) | Q(title__icontains=keyword)
            )

        statuses = [s for s in status.split(",") if s in self.STATUS_FILTERS]
        expired_q = _room_expired_q(now)
        if statuses and "active" not in statuses:
            query = query.filter(expired_q)
        elif statuses and "expired" not in statuses:
            query = query.exclude(expired_q)

        health_q = _room_health_q((health or "").strip().lower(), now)
        if health_q is not None:
            query = query.filter(health_q)

        total = await query.count()
        rooms = await query.limit(size).offset(offset)

        # 本页房间的消息数/缓存数一次性聚合（一页 10 条原本要 20 次 COUNT）
        room_codes = [r.room_code for r in rooms]
        message_counts: dict = {}
        cached_counts: dict = {}
        if room_codes:
            for row in await RoomMessage.filter(room_code__in=room_codes).group_by("room_code").annotate(cnt=Count("id")):
                message_counts[row.room_code] = row.cnt or 0
            for row in await RoomCachedFile.filter(room_code__in=room_codes).group_by("room_code").annotate(cnt=Count("id")):
                cached_counts[row.room_code] = row.cnt or 0

        result = []
        for room in rooms:
            message_count = message_counts.get(room.room_code, 0)
            cached_count = cached_counts.get(room.room_code, 0)
            is_expired = await room.is_expired()
            health_info = _derive_room_health(
                is_expired=is_expired,
                expire_style=room.expire_style,
                expired_at=room.expired_at,
                expired_count=room.expired_count,
                message_count=message_count,
                cached_count=cached_count,
                created_at=room.created_at,
                now=now,
            )
            result.append({
                "id": room.id,
                "room_code": room.room_code,
                "title": room.title,
                "mode": room.mode,
                "creator_ip": room.creator_ip or "",
                "max_members": room.max_members,
                "is_expired": is_expired,
                "expire_style": room.expire_style,
                "expire_value": room.expire_value,
                "expired_at": room.expired_at.isoformat() if room.expired_at else None,
                "expired_count": room.expired_count,
                "created_at": room.created_at.isoformat() if room.created_at else None,
                "save_messages": bool(room.save_messages),
                "cache_enabled": bool(room.cache_enabled),
                "message_count": message_count,
                "cached_count": cached_count,
                # ===== 后端统一给出的状态/健康度口径 =====
                "status": "expired" if is_expired else "active",
                "health_state": health_info["state"],
                "health_severity": health_info["severity"],
                "health_reasons": health_info["reasons"],
            })

        return result, total

    async def health_summary(self) -> dict:
        """全站房间健康度汇总（统计条用）。"""
        now = await get_now()
        rows = await Room.all().values(
            "id", "room_code", "expire_style", "expired_at", "expired_count", "created_at"
        )
        message_counts: dict = {}
        for row in await RoomMessage.all().group_by("room_code").annotate(cnt=Count("id")):
            message_counts[row.room_code] = row.cnt or 0
        cached_counts: dict = {}
        for row in await RoomCachedFile.all().group_by("room_code").annotate(cnt=Count("id")):
            cached_counts[row.room_code] = row.cnt or 0

        summary = {
            "total": 0,
            "active_count": 0,
            "expired_count": 0,
            "total_messages": 0,
            "total_cached": 0,
            "persisting_count": 0,
            "health_attention_count": 0,
            "health_danger_count": 0,
            "health_warning_count": 0,
            "health_info_count": 0,
            "healthy_count": 0,
            "permanent_count": 0,
            "expiring_soon_count": 0,
            "exhausting_count": 0,
            "empty_count": 0,
        }
        now_naive = _as_naive(now)
        for row in rows:
            code = row["room_code"]
            message_count = message_counts.get(code, 0)
            cached_count = cached_counts.get(code, 0)
            summary["total"] += 1
            summary["total_messages"] += message_count
            summary["total_cached"] += cached_count
            if row["expire_style"] == "count":
                is_expired = (row["expired_count"] or 0) <= 0
            elif row["expire_style"] == "forever":
                is_expired = False
            else:
                is_expired = row["expired_at"] is not None and _as_naive(row["expired_at"]) < now_naive

            info = _derive_room_health(
                is_expired=is_expired,
                expire_style=row["expire_style"],
                expired_at=row["expired_at"],
                expired_count=row["expired_count"] or 0,
                message_count=message_count,
                cached_count=cached_count,
                created_at=row["created_at"],
                now=now,
            )
            summary["expired_count" if is_expired else "active_count"] += 1
            if message_count or cached_count:
                summary["persisting_count"] += 1
            if info["state"] == "permanent":
                summary["permanent_count"] += 1
            severity = info["severity"]
            if severity == "success":
                summary["healthy_count"] += 1
            elif severity == "warning":
                summary["health_warning_count"] += 1
                summary["health_attention_count"] += 1
            elif severity == "danger":
                summary["health_danger_count"] += 1
                summary["health_attention_count"] += 1
            elif severity == "info":
                summary["health_info_count"] += 1
            reasons = info["reasons"]
            if "expires_soon" in reasons:
                summary["expiring_soon_count"] += 1
            if "exhausting" in reasons:
                summary["exhausting_count"] += 1
            if "empty" in reasons:
                summary["empty_count"] += 1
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
        # MCP 独立接入口令哈希与管理员口令哈希同属"只写不回"的凭据：
        # 不能塞进 SENSITIVE_KEYS（那会 encrypt/decrypt 把它当可解密凭据），
        # 只在出口按占位符掩盖，前端据此判断是否已配置。
        if config.get("mcpAccessTokenHash"):
            config["mcpAccessTokenHash"] = "******"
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

        # MCP 独立口令哈希：后台表单整体回传时这里是占位符/空，表示"不修改"；
        # 真正的生成/撤销走专用接口（/admin/mcp/token），避免把哈希当明文口令改坏。
        mcp_hash = data.get("mcpAccessTokenHash")
        if mcp_hash is None or str(mcp_hash).strip() in ("", "******"):
            data.pop("mcpAccessTokenHash", None)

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
                "mcpEnabled",
                "mcpAllowShare",
                "mcpAllowCollection",
                "mcpAllowRoom",
                "mcpRateLimitPerMinute",
                "glassEffect",
                "glassBlur",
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
                    "chunkExpireHours", "mcpRateLimitPerMinute",
                }:
                    raise HTTPException(status_code=400, detail=f"配置项 {key} 不能为负数")
                if key == "chunkExpireHours" and data[key] < 1:
                    raise HTTPException(status_code=400, detail="分片会话回收时长不能小于 1 小时")
                # 会话有效期上限 365 天：Token 泄漏时过期是唯一的兜底手段，
                # 允许填 10 年等于让"退出登录"成为唯一防线（而无状态 JWT 根本没有退出）。
                if key == "adminSessionExpireDays" and not (1 <= data[key] <= 365):
                    raise HTTPException(status_code=400, detail="后台会话有效期必须是 1~365 天")
                # 磨砂玻璃：样式档位与模糊半径都限定在小范围，避免前端生成超大 blur
                # 让整站卡顿（backdrop-filter 是逐帧合成的，半径越大开销越高）。
                if key == "glassEffect" and data[key] not in (0, 1, 2):
                    raise HTTPException(status_code=400, detail="页面样式必须是 0（实色）/1（磨砂）/2（半透明）")
                if key == "glassBlur" and not (1 <= data[key] <= 30):
                    raise HTTPException(status_code=400, detail="磨砂模糊半径必须是 1~30 px")
            elif key in ["opacity", "glassOpacity"]:
                try:
                    data[key] = float(value)
                except (TypeError, ValueError):
                    raise HTTPException(status_code=400, detail=f"配置项 {key} 必须是数字")
                # 背景/卡片不透明度放开到 0 会彻底看不见内容，限定 0.1~1。
                # 背景原本允许 0（完全透明），这里只约束新增的玻璃透明度，
                # 避免改变历史配置语义。
                if key == "glassOpacity" and not (0.1 <= data[key] <= 1):
                    raise HTTPException(status_code=400, detail="卡片不透明度必须是 0.1~1")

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
