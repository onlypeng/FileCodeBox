"""本地文件（NAS 式）管理：浏览、把磁盘上的文件变成分享、删除。

## 问题
有些部署会把文件预先放进服务器目录（运维同步、别的系统落盘），管理员需要的
不是"再上传一遍"，而是"把这个已有文件变成一个取件码"。直接让后台填绝对路径
是不行的：路径穿越、误删系统文件、以及"删除分享时把原始文件一起删了"。

## 方案
- **根目录固定为 `<data>/local`**，所有路径都相对它解析，且 resolve 后必须仍在
  根内（`relative_to` 校验）。这一层不做任何例外。
- **分享 = 生成一份新实体**：优先 `os.link`（同一文件系统零拷贝），跨盘或权限
  不允许时退化为复制。得到的文件落在正常的分享目录里，于是下载、过期清理、
  去重、删除引用检查全部复用现有链路，存储层一行都不用改。
  **原始文件与分享从此互不影响**——删分享不会动原文件，删原文件也不会让分享变死链。
- **删除原文件前查引用**：虽然当前方案不会产生"记录直接指向 local 文件"的情况，
  但仍然查一遍。这样做是为了不给未来留坑：一旦有人改成引用式分享，
  这里的检查会把它挡住，而不是静默删掉别人正用着的文件。

## 刻意不做
- **不做上传/新建目录**：这个入口的定位是"管理已经在磁盘上的文件"，
  加上写操作就变成了一个没有审计边界的网盘。
- **不递归遍历**：只列当前目录，避免一次请求扫出几十万条把后台卡死。
"""
from __future__ import annotations

import os
import shutil
import time
import uuid
from pathlib import Path

from fastapi import HTTPException

from apps.base.models import FileCodes
from apps.base.utils import get_expire_info
from core.audit import record
from core import settings as settings_module
from core.utils import sanitize_filename


MAX_LIST_ENTRIES = 500
MAX_RELPATH_LEN = 255


def data_root_path() -> Path:
    """取当前生效的 data 根目录。

    **不要 `from core.settings import data_root`**：那是 import 时的值快照，
    测试/多实例会整体替换 `core.settings.data_root`（见 e2e 启动器），
    快照会继续指向旧目录，实测表现为"测试把文件写进了真实数据目录"。
    """
    return Path(settings_module.data_root)


def local_root() -> Path:
    """本地文件根目录（惰性创建）。

    刻意不在 import 期建目录：这个功能可能永远不被使用，冷启动时多建一个
    空目录会让"data 目录里为什么有 local"变成一个需要解释的问题。
    """
    root = (data_root_path() / "local").resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def normalize_relpath(raw: str, allow_empty: bool = False) -> str:
    """把用户给的相对路径收敛成 `a/b/c` 形式；任何可疑形态直接 400。

    拦截点不是"有没有 .."，而是**先规范化再校验每一段**：
    `a/./b`、`a//b`、`a\\b` 都收敛成同一形态，避免同一文件出现多个键。
    """
    text = str(raw or "").replace("\\", "/").strip()
    if not text:
        if allow_empty:
            return ""
        raise HTTPException(status_code=400, detail="非法文件名")
    if (
        text.startswith("/")
        or text.startswith("~")
        or "\x00" in text
        # Windows 盘符（C:）只在第一段里有意义，出现即视为绝对路径
        or ":" in text.split("/", 1)[0]
    ):
        raise HTTPException(status_code=400, detail="非法文件名")

    parts = [part for part in text.split("/") if part not in {"", "."}]
    if not parts or any(part == ".." for part in parts):
        raise HTTPException(status_code=400, detail="非法文件名")

    relpath = "/".join(parts)
    if len(relpath) > MAX_RELPATH_LEN:
        raise HTTPException(status_code=400, detail="路径过长")
    return relpath


def resolve_under_local(relpath: str) -> Path:
    root = local_root()
    if not relpath:
        return root
    candidate = (root / relpath).resolve()
    try:
        candidate.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="非法文件路径")
    return candidate


def _format_ctime(path: Path) -> str | None:
    try:
        return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(path.stat().st_ctime))
    except OSError:
        return None


class LocalFileService:
    """本地文件浏览 / 分享 / 删除。"""

    async def list_files(self, path: str = "") -> dict:
        relpath = normalize_relpath(path, allow_empty=True)
        directory = resolve_under_local(relpath)
        if not directory.exists() or not directory.is_dir():
            raise HTTPException(status_code=404, detail="目录不存在")

        try:
            children = list(directory.iterdir())
        except OSError:
            raise HTTPException(status_code=500, detail="无法读取目录")

        # 目录优先、再按名字排序：与文件管理器的心智一致
        children.sort(key=lambda p: (not p.is_dir(), p.name.lower()))
        items = []
        truncated = False
        root = local_root()
        for child in children:
            if len(items) >= MAX_LIST_ENTRIES:
                truncated = True
                break
            try:
                resolved = child.resolve()
                resolved.relative_to(root)
            except (OSError, ValueError):
                # 符号链接指向根外：不展示，也不允许通过它操作外部文件
                continue
            if not resolved.is_file() and not resolved.is_dir():
                continue
            child_rel = child.name if not relpath else f"{relpath}/{child.name}"
            is_dir = resolved.is_dir()
            items.append({
                "name": child.name,
                "path": child_rel,
                "type": "dir" if is_dir else "file",
                "size": None if is_dir else resolved.stat().st_size,
                "ctime": _format_ctime(resolved),
            })

        parent = ""
        if relpath:
            parent_path = Path(relpath).parent.as_posix()
            parent = "" if parent_path == "." else parent_path
        return {
            "root": "local",
            "path": relpath,
            "parent": parent,
            "truncated": truncated,
            "items": items,
        }

    async def share_file(self, filename: str, expire_style: str, expire_value: int,
                         remark: str = "") -> dict:
        """把一个本地文件变成分享，返回取件码。

        **生成新实体而不是引用**：硬链接失败时退化为复制。这样下载、过期清理、
        删除引用检查全部走既有链路，存储层不需要认识"local-ref"这种哨兵值。
        """
        relpath = normalize_relpath(filename)
        source = resolve_under_local(relpath)
        if not source.is_file():
            raise HTTPException(status_code=404, detail="文件不存在")

        from core.settings import settings

        if expire_style not in settings.expireStyle:
            raise HTTPException(status_code=400, detail="过期时间类型错误")

        name = await sanitize_filename(source.name)
        prefix, suffix = os.path.splitext(name)
        directory = f"share/data/local/{time.strftime('%Y/%m/%d')}/{uuid.uuid4().hex}"
        target_dir = data_root_path() / directory
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / name

        try:
            os.link(source, target)
            mode = "link"
        except OSError:
            # 跨盘（EXDEV）、文件系统不支持硬链接、权限不足：退化为复制。
            # 复制是唯一在所有平台上都成立的保底手段。
            try:
                shutil.copy2(source, target)
                mode = "copy"
            except OSError as exc:
                raise HTTPException(status_code=500, detail=f"创建分享失败：{exc}") from exc

        size = target.stat().st_size
        expired_at, expired_count, used_count, code = await get_expire_info(
            expire_value, expire_style
        )
        record_row = await FileCodes.create(
            code=code,
            prefix=prefix,
            suffix=suffix,
            uuid_file_name=name,
            file_path=directory,
            size=size,
            remark=(remark or None),
            expired_at=expired_at,
            expired_count=expired_count,
            used_count=used_count,
            expire_style=expire_style,
            expire_value=expire_value,
            is_multi_file=False,
        )
        await record(
            "local_file_share",
            target_type="filecode",
            target_id=code,
            result="success",
            # 只记相对路径与方式，不写文件内容
            detail=f"本地文件：{relpath}；方式：{mode}",
            actor="admin",
        )
        return {"id": record_row.id, "code": code, "name": name, "path": relpath, "mode": mode}

    async def delete_file(self, filename: str) -> dict:
        """删除本地文件。

        先查引用：只要还有分享记录指向这个物理实体，就拒绝删除并说明原因。
        当前分享是复制出来的，正常情况下查不到引用；这条检查是为了在
        "将来有人改成引用式分享"时把误删挡在删之前，而不是事后补数据。
        """
        relpath = normalize_relpath(filename)
        path = resolve_under_local(relpath)
        if not path.is_file():
            raise HTTPException(status_code=404, detail="文件不存在")

        parent = path.parent.name
        referenced = await FileCodes.filter(uuid_file_name=path.name, file_path__contains=parent).count()
        if referenced:
            raise HTTPException(
                status_code=409,
                detail="该文件仍被分享记录引用，请先删除对应分享再删本地文件",
            )

        size = 0
        try:
            size = path.stat().st_size
        except OSError:
            pass
        try:
            path.unlink()
        except OSError as exc:
            raise HTTPException(status_code=500, detail=f"删除失败：{exc}") from exc

        await record(
            "local_file_delete",
            target_type="local_file",
            target_id=relpath,
            result="success",
            detail=f"删除本地文件，大小 {size} 字节",
            actor="admin",
        )
        return {"path": relpath, "size": size}
