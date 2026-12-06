"""上传文件的「内容与扩展名是否相符」校验（magic bytes）。

## 问题
后台的类型白名单（`fileTypeWhitelist`）只看**文件名后缀**，而请求里的文件名、
Content-Type 全由客户端声明。改个后缀就能把任意可执行文件伪装成图片：
`evil.exe` → `evil.jpg`，白名单放行、取件人双击打开，剩下的交给操作系统判断。
这不是理论风险——开放游客上传的站点必然是自动化扫描的目标。

## 方案
维护一张「已知类型 → 文件头特征」表，取文件开头 64 字节比对：
- **只校验表里登记过的类型**。表外的扩展名（.psd/.dwg/.epub…）一律放行，
  因为猜错一个冷门格式比放过一个伪装文件的代价大得多（前者是功能故障，
  后者才是安全问题）；真要收紧，收紧的是 `fileTypeWhitelist`，不是这张表。
- 判定为「扩展名声称的族」与「实际检测到的族」不一致就 403。族（kind）
  按格式家族聚合：`.docx/.xlsx/.pptx/.apk/.jar` 都是 ZIP 容器，共用 `zip` 族，
  否则光是给 Office 系列各写一份签名就会写错。
- **读多少都复位**：校验用的是 `UploadFile` 的预读缓冲，读完必须 `seek(0)`，
  否则后续落盘会少掉开头这几十字节（表现为"下载下来的文件损坏、且大小对不上"）。

## 刻意的边界
- 不看 Content-Type：浏览器对 `.md`、`.csv` 给的 MIME 五花八门，按它判定误伤率高；
  扩展名才是用户和后台白名单共同的契约。
- 不在分片上传的**每片**上校验：分片不是完整文件，第二片的开头不是文件头。
  分片走合并后对落盘文件校验（见 `verify_saved_file`）。
- 不是病毒扫描：这里只回答"这个字节流像不像它自称的格式"，
  真正的恶意内容检测见 `core/scan.py`（可选钩子）。
"""
from __future__ import annotations

import os
from dataclasses import dataclass

from fastapi import HTTPException, UploadFile

from core.settings import data_root, settings


@dataclass(frozen=True)
class FileKind:
    """一个格式家族：扩展名、MIME 与可能的文件头。"""

    name: str
    extensions: tuple[str, ...]
    signatures: tuple[bytes, ...]


# `signatures` 为空 = 该族没有稳定文件头（如 mp4 的 ftyp 在偏移 4、webp 在偏移 8），
# 由 _detect() 单独处理。宁可留空走"检测不到"，也不要写一个必然误判的签名。
FILE_KINDS: tuple[FileKind, ...] = (
    FileKind("png", (".png",), (b"\x89PNG\r\n\x1a\n",)),
    FileKind("jpg", (".jpg", ".jpeg", ".jpe", ".jfif"), (b"\xff\xd8\xff",)),
    FileKind("gif", (".gif",), (b"GIF87a", b"GIF89a")),
    FileKind("bmp", (".bmp", ".dib"), (b"BM",)),
    FileKind("webp", (".webp",), ()),
    FileKind("ico", (".ico",), (b"\x00\x00\x01\x00",)),
    FileKind("tif", (".tif", ".tiff"), (b"II*\x00", b"MM\x00*")),
    FileKind("pdf", (".pdf",), (b"%PDF",)),
    # Office 的 OOXML / OpenDocument 与 apk/jar 都是 ZIP 容器
    FileKind(
        "zip",
        (".zip", ".docx", ".xlsx", ".pptx", ".odt", ".ods", ".odp", ".apk", ".jar", ".epub"),
        (b"PK\x03\x04", b"PK\x05\x06", b"PK\x07\x08"),
    ),
    FileKind("rar", (".rar",), (b"Rar!\x1a\x07\x00", b"Rar!\x1a\x07\x01\x00")),
    FileKind("7z", (".7z",), (b"7z\xbc\xaf\x27\x1c",)),
    # gzip 头两个字节就够：1f 8b 后面是压缩方法，不同工具写的不一样
    FileKind("gz", (".gz", ".tgz"), (b"\x1f\x8b",)),
    FileKind("bz2", (".bz2",), (b"BZh",)),
    FileKind("xz", (".xz",), (b"\xfd7zXZ\x00",)),
    # 旧版 doc/xls/ppt 与 msg 都是 OLE 复合文档
    FileKind("ole", (".doc", ".xls", ".ppt", ".msg"), (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",)),
    FileKind("rtf", (".rtf",), (b"{\\rtf",)),
    FileKind("mp3", (".mp3",), (b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2", b"\xff\xfa")),
    FileKind("flac", (".flac",), (b"fLaC",)),
    FileKind("ogg", (".ogg", ".oga", ".opus"), (b"OggS",)),
    FileKind("wav", (".wav",), ()),
    FileKind("avi", (".avi",), ()),
    FileKind("mp4", (".mp4", ".m4a", ".m4v", ".mov", ".3gp"), ()),
    FileKind("mkv", (".mkv", ".webm"), (b"\x1aE\xdf\xa3",)),
    FileKind("flv", (".flv",), (b"FLV\x01",)),
    FileKind("exe", (".exe", ".dll", ".sys", ".scr", ".com"), (b"MZ",)),
    FileKind("elf", (".elf", ".so"), (b"\x7fELF",)),
    FileKind("deb", (".deb",), (b"!<arch>\ndebian",)),
)

# 扩展名 → 族。同时被"这个扩展名需不需要校验"和"检测结果属于哪族"使用。
EXTENSION_KINDS: dict[str, FileKind] = {
    ext: kind for kind in FILE_KINDS for ext in kind.extensions
}

# 读多少字节判头。RIFF 系列（wav/avi/webp）与 mp4 的标记都在偏移 8 以内，
# 64 字节足够，同时不至于为了校验阻塞大文件的第一块读取。
HEADER_SIZE = 64


def _magic_check_enabled() -> bool:
    """后台开关 `fileMagicCheck`（1=开启，默认开）。

    为什么失败方向选"开启"：这个校验只对已知扩展名生效、表外一律放行，
    误伤面已经很小；而它拦的是"伪装类型"这条明确的攻击路径。管理员真被误伤，
    后台可以关掉，代价可见；反之若默认关闭，被滥用的代价不可见。
    """
    value = getattr(settings, "fileMagicCheck", 1)
    if isinstance(value, bool):
        return value
    try:
        return int(str(value).strip()) != 0
    except (TypeError, ValueError):
        return str(value).strip().lower() in {"true", "on", "yes", "enabled"}


def detect_kind(header: bytes) -> FileKind | None:
    """按文件头判断格式族；认不出来返回 None。"""
    if not header:
        return None
    # RIFF 容器：前 4 字节 RIFF，偏移 8 起是具体类型
    if len(header) >= 12 and header.startswith(b"RIFF"):
        riff_type = header[8:12]
        if riff_type == b"WEBP":
            return EXTENSION_KINDS[".webp"]
        if riff_type == b"WAVE":
            return EXTENSION_KINDS[".wav"]
        if riff_type == b"AVI ":
            return EXTENSION_KINDS[".avi"]
        return None
    # ISO BMFF（mp4/mov）：偏移 4 是 'ftyp'，前面是 box 长度
    if len(header) >= 12 and header[4:8] == b"ftyp":
        return EXTENSION_KINDS[".mp4"]
    # 多个签名可能同时命中（如 1f 8b 与别的短签名），取最长的那条：
    # 签名越长越具体，短签名只是它的前缀时应以长的为准。
    best: tuple[int, FileKind] | None = None
    for kind in FILE_KINDS:
        for signature in kind.signatures:
            if signature and header.startswith(signature):
                if best is None or len(signature) > best[0]:
                    best = (len(signature), kind)
    return best[1] if best else None


def _extension_of(filename: str) -> str:
    return os.path.splitext(filename or "")[1].lower()


def validate_header(filename: str, header: bytes) -> None:
    """核心判定：扩展名声称的族 vs 实际检测到的族。

    只在「扩展名已登记」时判定不一致。检测不到（None）也算不一致——
    一个 `.png` 文件的开头不对，本身就是"这不是 png"的证据；
    反过来 `.xyz` 的扩展名没登记，检测到什么都不会被拦。
    """
    if not _magic_check_enabled():
        return
    ext = _extension_of(filename)
    claimed = EXTENSION_KINDS.get(ext)
    if claimed is None:
        return
    if not header:
        return
    detected = detect_kind(header)
    if detected is None or detected.name != claimed.name:
        raise HTTPException(
            status_code=403,
            detail=f"文件内容与扩展名 {ext} 不匹配，疑似伪造类型",
        )


async def verify_upload(upload: UploadFile, filename: str | None = None) -> None:
    """校验一个 `UploadFile`，读头后**复位到 0**。

    调用点必须在任何读取/落盘之前。`seek(0)` 失败的处理是直接放行而不是报错：
    某些存储后端拿到的是不可 seek 的流，此时拒绝上传会把功能打坏，
    而我们已经拿不到可靠判定，宁可退回"只按扩展名"的旧行为。
    """
    if not _magic_check_enabled():
        return
    name = filename or upload.filename or ""
    if _extension_of(name) not in EXTENSION_KINDS:
        return
    try:
        await upload.seek(0)
        header = await upload.read(HEADER_SIZE)
        await upload.seek(0)
    except (OSError, ValueError):
        return
    validate_header(name, header or b"")


def verify_saved_file(path: str, filename: str | None = None) -> None:
    """校验已经落盘的完整文件（分片合并 / 服务端转存后调用）。

    读不到文件直接放行：这里的职责是"能判就判"，把 IO 异常升级成上传失败
    只会让排查方向跑偏（真实故障是磁盘，不是类型）。
    """
    if not _magic_check_enabled():
        return
    name = filename or os.path.basename(path or "")
    if _extension_of(name) not in EXTENSION_KINDS:
        return
    try:
        with open(path, "rb") as fh:
            header = fh.read(HEADER_SIZE)
    except OSError:
        return
    validate_header(name, header)


def verify_merged_file(storage_path: str, filename: str) -> None:
    """分片合并完成后的校验（`storage_path` 是相对存储根的完整路径）。

    为什么只在本地后端做：S3 / OneDrive / WebDAV 的合并结果直接落在远端，
    服务端手上没有可读的本地文件；为了校验再把整个文件拉回来，等于用一次
    全量下行换一次魔数检查，成本远超收益。远端后端仍受 `fileTypeWhitelist`
    的后缀限制，只是少了这一层内容核对——这个取舍要写在文档里，不能让人以为
    所有后端都做了同等校验。
    """
    if str(getattr(settings, "file_storage", "local")) != "local":
        return
    verify_saved_file(str(data_root / (storage_path or "")), filename)
