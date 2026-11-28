"""列表视图预设：文件 / 收件箱 / 房间共用一套存储与校验。

## 问题
三类后台列表的「把当前筛选组合存成名字」需求完全同构（关键字 + 状态 + 健康度
+ 排序），但**取值域不同**：收件箱没有「物理文件缺失」，房间没有「取件次数」，
排序字段也各不相同。如果只写一份带文件语义的校验，另外两类要么被过滤成空、
要么把非法值放进 SQL —— 前者表现为「套用预设后一条都没有」，后者是查询报错。

## 方案
一份实现 + 每个列表一份 `PresetSpec`（KeyValue 键、取值域、审计前缀）。
值域之外的项在**读取时清空**（等价于「全部」）而不是丢弃整条预设或抛错：
套用一个旧预设时，用户期望的是「其余条件照常生效」，而不是整条点不动。

## 刻意不做
- 不建表：预设量级永远在几十条以内，加表 + 迁移 + 前端 CRUD 契约的成本远大于收益。
- 不做「每人一份」：本项目只有一个管理员，隔离层永远不会被用到。
- 不把 `page` / `size` 存进预设：预设描述的是「看哪一批」而不是「翻到第几页」，
  存了页码后套用时大概率落到空页。
"""
from dataclasses import dataclass
import uuid

from fastapi import HTTPException

from apps.base.models import KeyValue
from core.audit import record


@dataclass(frozen=True)
class PresetSpec:
    """一类列表的预设定义。

    :param key: KeyValue 键名（各自独立，互不影响）
    :param audit_prefix: 审计 action 前缀，拼成 `{prefix}_view_preset_create` 等
    :param label: 审计 detail 里给人看的对象名（「文件」/「收件箱」/「房间」）
    :param statuses: 合法状态值（空元组表示该类列表不支持状态筛选）
    :param health_filters: 合法健康度筛选值
    :param sort_fields: 合法排序字段
    """

    key: str
    audit_prefix: str
    label: str
    statuses: tuple[str, ...]
    health_filters: tuple[str, ...]
    sort_fields: tuple[str, ...]
    max_presets: int = 20
    name_max: int = 40

    @property
    def default_sort(self) -> str:
        return "created_at"


class ViewPresetStore:
    """按 `PresetSpec` 读写一类列表的预设。"""

    def __init__(self, spec: PresetSpec) -> None:
        self.spec = spec

    async def list_presets(self) -> dict:
        # 方法名不能叫 `list`：类体里的 `list` 会遮蔽内置类型，
        # 下方 `_load(self) -> list[dict]` 的注解在类作用域求值时就会炸（TypeError）。
        presets = await self._load()
        return {"items": presets, "total": len(presets), "max": self.spec.max_presets}

    async def save(self, preset_id: str | None, name: str, filters: dict) -> dict:
        """新建或更新（`preset_id` 为空即新建）。

        名称重复时**更新同名那条**而不是拒绝：管理员的真实意图是「把当前筛选
        覆盖成这个名字」，报错只会逼他先去删一条。
        """
        presets = await self._load()
        clean_name = self._normalize_name(name)
        clean_filters = self._normalize_filters(filters)
        now = await self._now()

        target = None
        if preset_id:
            target = next((p for p in presets if p["id"] == preset_id), None)
            if target is None:
                raise HTTPException(status_code=404, detail="视图预设不存在")
        else:
            target = next((p for p in presets if p["name"] == clean_name), None)
            if target is None and len(presets) >= self.spec.max_presets:
                raise HTTPException(
                    status_code=400,
                    detail=f"最多保存 {self.spec.max_presets} 个视图预设，请先删除不用的",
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
            action = f"{self.spec.audit_prefix}_view_preset_create"
        else:
            duplicate = next(
                (p for p in presets if p["name"] == clean_name and p["id"] != target["id"]),
                None,
            )
            target["name"] = clean_name
            target["filters"] = clean_filters
            target["updated_at"] = now
            if duplicate is not None:
                presets = [p for p in presets if p["id"] != duplicate["id"]]
            action = f"{self.spec.audit_prefix}_view_preset_update"

        await self._save(presets)
        await record(
            action,
            target_type="view_preset",
            target_id=target["id"],
            result="success",
            # 只记预设名与筛选项，不写任何业务内容
            detail=f"对象：{self.spec.label}；预设名称：{clean_name}；筛选：{clean_filters}",
            actor="admin",
        )
        return target

    async def delete(self, preset_id: str) -> dict:
        presets = await self._load()
        target = next((p for p in presets if p["id"] == preset_id), None)
        if target is None:
            raise HTTPException(status_code=404, detail="视图预设不存在")
        # 审计先写后删：删完就拿不到名字了（与删除文件同一原则）
        await record(
            f"{self.spec.audit_prefix}_view_preset_delete",
            target_type="view_preset",
            target_id=preset_id,
            result="success",
            detail=f"对象：{self.spec.label}；预设名称：{target['name']}",
            actor="admin",
        )
        remaining = [p for p in presets if p["id"] != preset_id]
        await self._save(remaining)
        return {"id": preset_id, "total": len(remaining)}

    async def _load(self) -> list[dict]:
        row = await KeyValue.filter(key=self.spec.key).first()
        raw = row.value if row and isinstance(row.value, list) else []
        result = []
        for item in raw:
            normalized = self._normalize(item)
            if normalized is not None:
                result.append(normalized)
        return result

    async def _save(self, presets: list[dict]) -> None:
        # 用 update_or_create 而不是 update：首次保存时记录还不存在，
        # `filter().update()` 会静默影响 0 行（表现为「保存成功但刷新就没了」）。
        await KeyValue.update_or_create(key=self.spec.key, defaults={"value": presets})

    @staticmethod
    async def _now() -> str:
        from core.utils import get_now

        return (await get_now()).isoformat(timespec="seconds")

    def _normalize(self, item) -> dict | None:
        """把库里的历史/脏数据收敛成合法形状；认不出来的直接丢弃。

        为什么要丢弃而不是抛错：预设是「锦上添花」的功能，一条坏数据不该让
        整个列表接口 500、把管理员挡在业务页面之外。
        """
        if not isinstance(item, dict):
            return None
        name = str(item.get("name") or "").strip()[: self.spec.name_max]
        if not name:
            return None
        preset_id = str(item.get("id") or "").strip()
        if not preset_id:
            preset_id = f"vp-{uuid.uuid4().hex[:10]}"
        filters = item.get("filters") if isinstance(item.get("filters"), dict) else {}
        return {
            "id": preset_id,
            "name": name,
            "filters": self._normalize_filters(filters),
            "created_at": str(item.get("created_at") or ""),
            "updated_at": str(item.get("updated_at") or ""),
        }

    def _normalize_name(self, name: str) -> str:
        clean = str(name or "").strip()
        if not clean:
            raise HTTPException(status_code=400, detail="预设名称不能为空")
        if len(clean) > self.spec.name_max:
            raise HTTPException(
                status_code=400,
                detail=f"预设名称不能超过 {self.spec.name_max} 个字符",
            )
        return clean

    def _normalize_filters(self, filters) -> dict:
        raw = filters if isinstance(filters, dict) else {}
        allowed_status = [
            s for s in str(raw.get("status") or "").split(",") if s in self.spec.statuses
        ]
        health = str(raw.get("health") or "").strip().lower()
        if health not in self.spec.health_filters:
            health = ""
        sort_by = str(raw.get("sort_by") or self.spec.default_sort).strip().lower()
        if sort_by not in self.spec.sort_fields:
            sort_by = self.spec.default_sort
        sort_order = "asc" if str(raw.get("sort_order") or "").strip().lower() == "asc" else "desc"
        return {
            "keyword": str(raw.get("keyword") or "").strip()[:100],
            "status": ",".join(allowed_status),
            "health": health,
            "sort_by": sort_by,
            "sort_order": sort_order,
        }
