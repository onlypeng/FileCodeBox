# 上传文件类型白名单（fileTypeWhitelist）：5 个上传入口全部生效
#
# 注意：`fileMagicCheck` 默认开启，会用文件头核对扩展名，因此这里的"合法"样本
# 必须带真实文件头（只写 b"png" 会被当成伪装类型拒掉——那是校验在做它该做的事，
# 不是测试写错了产品）。
from core.settings import settings

PNG_HEADER = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


async def _enable_whitelist(monkeypatch):
    monkeypatch.setattr(settings, "fileTypeWhitelist", "jpg,png,pdf")


async def _create_collection(client) -> str:
    resp = await client.post(
        "/collection/create/",
        json={"title": "t", "max_files": 10, "expire_style": "day", "expire_value": 7},
    )
    assert resp.status_code == 200
    return resp.json()["detail"]["delivery_code"]


async def test_share_file_rejects_disallowed(client, monkeypatch):
    """普通分享：白名单外类型被拒（403），白名单内通过（200）。"""
    await _enable_whitelist(monkeypatch)
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
    )
    assert resp.status_code == 403
    assert "不允许上传" in resp.text

    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("img.png", PNG_HEADER, "image/png")},
    )
    assert resp.status_code == 200


async def test_share_file_multi_rejects(client, monkeypatch):
    """多文件分享：任一文件超白名单即整体拒绝。"""
    await _enable_whitelist(monkeypatch)
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files=[
            ("files", ("a.png", PNG_HEADER, "image/png")),
            ("files", ("b.exe", b"MZ", "application/octet-stream")),
        ],
    )
    assert resp.status_code == 403


async def test_chunk_init_rejects(client, monkeypatch):
    """分片上传 init：白名单外文件名被拒。"""
    await _enable_whitelist(monkeypatch)
    resp = await client.post(
        "/chunk/upload/init/",
        json={"file_name": "evil.exe", "file_size": 1024, "chunk_size": 1024, "file_hash": "h"},
    )
    assert resp.status_code == 403


async def test_presign_init_rejects(client, monkeypatch):
    """预签名上传 init：白名单外文件名被拒（此前漏校验的入口）。"""
    await _enable_whitelist(monkeypatch)
    resp = await client.post(
        "/presign/upload/init",
        json={"file_name": "evil.exe", "file_size": 1024, "expire_value": 1, "expire_style": "day"},
    )
    assert resp.status_code == 403


async def test_delivery_upload_rejects(client, monkeypatch):
    """投递直传：白名单外文件被拒。"""
    await _enable_whitelist(monkeypatch)
    dcode = await _create_collection(client)
    resp = await client.post(
        "/delivery/upload/",
        data={"delivery_code": dcode, "uploader_name": "t"},
        files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
    )
    assert resp.status_code == 403


async def test_delivery_chunk_init_rejects(client, monkeypatch):
    """投递分片 init：白名单外文件名被拒。"""
    await _enable_whitelist(monkeypatch)
    dcode = await _create_collection(client)
    resp = await client.post(
        "/delivery/chunk/init/",
        json={
            "delivery_code": dcode, "uploader_name": "t",
            "file_name": "evil.exe", "file_size": 1024,
            "chunk_size": 1024, "file_hash": "h",
        },
    )
    assert resp.status_code == 403


async def test_whitelist_disabled_allows_all(client, monkeypatch):
    """白名单留空（默认）时不限制任何类型。"""
    monkeypatch.setattr(settings, "fileTypeWhitelist", "")
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("evil.exe", b"MZ", "application/octet-stream")},
    )
    assert resp.status_code == 200


# ===== 文件头（magic bytes）校验：白名单只看后缀，这里补内容核对 =====

async def test_share_file_rejects_fake_magic(client, monkeypatch):
    """扩展名与内容不符必须拒绝；关闭开关后放行。

    这是白名单之外的**第二道**检查：`evil.jpg` 的后缀能骗过白名单，
    但文件头是 PE 可执行文件（MZ），取件人双击就会运行。
    """
    monkeypatch.setattr(settings, "fileTypeWhitelist", "")
    monkeypatch.setattr(settings, "fileMagicCheck", 1)
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("evil.jpg", b"MZ\x90\x00" + b"\x00" * 64, "image/jpeg")},
    )
    assert resp.status_code == 403
    assert "不匹配" in resp.text

    # 关闭开关：同一份内容应放行（管理员显式承担的取舍）
    monkeypatch.setattr(settings, "fileMagicCheck", 0)
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("evil.jpg", b"MZ\x90\x00" + b"\x00" * 64, "image/jpeg")},
    )
    assert resp.status_code == 200


async def test_share_file_allows_unknown_extension(client, monkeypatch):
    """未登记的扩展名一律放行：猜错冷门格式的代价比放过更大。"""
    monkeypatch.setattr(settings, "fileMagicCheck", 1)
    resp = await client.post(
        "/share/file/",
        data={"expire_value": "1", "expire_style": "day"},
        files={"file": ("data.weird", b"MZ\x90\x00", "application/octet-stream")},
    )
    assert resp.status_code == 200


async def test_delivery_rejects_fake_magic(client, monkeypatch):
    """投递入口同样校验：投件是无账号入口，伪装类型的可信度更高。"""
    monkeypatch.setattr(settings, "fileTypeWhitelist", "")
    monkeypatch.setattr(settings, "fileMagicCheck", 1)
    dcode = await _create_collection(client)
    resp = await client.post(
        "/delivery/upload/",
        data={"delivery_code": dcode, "uploader_name": "t"},
        files={"file": ("fake.pdf", b"MZ\x90\x00" + b"\x00" * 64, "application/pdf")},
    )
    assert resp.status_code == 403
