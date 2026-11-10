import asyncio
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import re
import stat
import unicodedata
import zipfile

from fastapi.testclient import TestClient

from app.config import Settings
from app.demo_data.generator import generate
from app.main import create_app
from app.upload import store as store_module
from app.upload.store import UploadStore, sanitize_display_name


def _client(data_dir, *, enabled=True, peer="127.0.0.1"):
    app = create_app(Settings(data_dir=data_dir, ui_real_data_enabled=enabled))
    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": (peer, 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000")


def _session(api):
    response = api.post("/api/uploads", json={})
    assert response.status_code == 200
    return response.json()["session_id"]


def _put(api, session_id, route, name, content, content_type="application/octet-stream"):
    return api.put(f"/api/uploads/{session_id}/{route}", params={"name": name},
        content=content, headers={"content-type": content_type})


def _data(tmp_path):
    root = tmp_path / "synthetic"
    manifest = json.loads(generate(root).read_text(encoding="utf-8"))
    return root, manifest


def _valid_docx(tmp_path):
    path = tmp_path / "valid.docx"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")
    return path.read_bytes()


async def _asgi(app, method, path, body_chunks, headers=()):
    sent = []
    messages = [{"type": "http.request", "body": chunk,
        "more_body": number < len(body_chunks) - 1}
        for number, chunk in enumerate(body_chunks)] or [
        {"type": "http.request", "body": b"", "more_body": False}]
    async def receive(): return messages.pop(0)
    async def send(message): sent.append(message)
    raw_path, _, query = path.partition("?")
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": raw_path, "raw_path": raw_path.encode(),
        "query_string": query.encode(), "root_path": "", "client": ("127.0.0.1", 50000),
        "server": ("127.0.0.1", 8000), "headers": [(b"host", b"127.0.0.1:8000"), *headers]}
    await app(scope, receive, send)
    return next(message for message in sent if message["type"] == "http.response.start")


def test_m3_upload_create_session(tmp_path):
    api = _client(tmp_path / "data")
    session_id = _session(api)
    folder = tmp_path / "data" / "uploads" / session_id
    assert re.fullmatch(r"[0-9a-f]{32}", session_id)
    assert folder.is_dir() and {p.name for p in folder.iterdir()} == {"sheet", "attachments", "meta.json"}
    if os.name == "posix":
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / "sheet").stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / "attachments").stat().st_mode) == 0o700
        assert stat.S_IMODE((folder / "meta.json").stat().st_mode) == 0o600
    assert (store_module.SHEET_MAX_BYTES, store_module.ATTACHMENT_MAX_BYTES,
        store_module.SESSION_MAX_BYTES, store_module.ATTACHMENT_MAX_COUNT,
        store_module.MAX_LIVE_SESSIONS, store_module.SESSION_IDLE_TTL_SECONDS) == (
        10485760, 10485760, 104857600, 50, 3, 3600)
    assert (store_module.ZIP_MAX_ENTRIES, store_module.ZIP_MAX_UNCOMPRESSED_BYTES) == (1000, 50 * 1024 * 1024)


def test_m3_upload_max_live_sessions(tmp_path):
    api = _client(tmp_path / "data")
    with ThreadPoolExecutor(max_workers=8) as pool:
        statuses = list(pool.map(lambda _: api.post("/api/uploads", json={}).status_code, range(8)))
    assert statuses.count(200) == 3 and statuses.count(409) == 5
    assert len(list((tmp_path / "data" / "uploads").iterdir())) == 3


def test_m3_upload_valid_files_stored(tmp_path):
    root, manifest = _data(tmp_path)
    api = _client(tmp_path / "data"); session_id = _session(api)
    names = [manifest["workbook"], manifest["expected_candidate_to_attachments"]["GIA-001"][0],
        manifest["expected_candidate_to_attachments"]["GIA-002"][0]]
    for route, name in zip(("sheet", "attachments", "attachments"), names):
        response = _put(api, session_id, route, name, (root / name).read_bytes())
        assert response.status_code == 200
        item = response.json(); stored = tmp_path / "data" / "uploads" / session_id / route / f"{item['file_id']}{item['extension']}"
        assert stored.read_bytes() == (root / name).read_bytes()
        if os.name == "posix": assert stat.S_IMODE(stored.stat().st_mode) == 0o600
    other_api = _client(tmp_path / "other")
    second = _session(other_api)
    workbook = (root / manifest["workbook"]).read_bytes()
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: _put(other_api, second, "sheet", "safe.v2.xlsx", workbook).status_code,
            range(2)))
    assert sorted(statuses) == [200, 409]


def test_m3_upload_rejects_disallowed_extensions(tmp_path):
    api = _client(tmp_path / "data"); session_id = _session(api)
    for name in ("bad.xls", "bad.xlsm", "bad.csv", "bad.doc", "bad.html", "bad.svg",
            "bad.zip", "bad.exe", "cv.pdf.exe", "cv.exe.pdf", "cv.html.pdf", "cv.docx.pdf"):
        assert _put(api, session_id, "attachments", name, b"%PDF-x").status_code == 415
    assert _put(api, session_id, "attachments", "cv.release.v2.pdf", b"%PDF-x").status_code == 200
    assert len(list((tmp_path / "data" / "uploads" / session_id / "attachments").iterdir())) == 1


def test_m3_upload_ignores_client_mime_checks_magic(tmp_path, monkeypatch):
    api = _client(tmp_path / "data"); session_id = _session(api)
    for name, content in (("cv.pdf", b"not-pdf"), ("cv.docx", b"PK\x03\x04bad"),
            ("sheet.xlsx", _valid_docx(tmp_path))):
        route = "sheet" if name.endswith("xlsx") else "attachments"
        assert _put(api, session_id, route, name, content).status_code == 415
    valid_docx = _valid_docx(tmp_path)
    with zipfile.ZipFile(tmp_path / "entries.docx", "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("word/document.xml", "<document/>")
        archive.writestr("extra.xml", "<extra/>")
    monkeypatch.setattr(store_module, "ZIP_MAX_ENTRIES", 2)
    assert _put(api, session_id, "attachments", "exact.docx", valid_docx).status_code == 200
    assert _put(api, session_id, "attachments", "entries.docx", (tmp_path / "entries.docx").read_bytes()).status_code == 415
    total = len(b"<Types/>") + len(b"<document/>")
    monkeypatch.setattr(store_module, "ZIP_MAX_UNCOMPRESSED_BYTES", total)
    assert _put(api, session_id, "attachments", "exact-size.docx", valid_docx).status_code == 200
    monkeypatch.setattr(store_module, "ZIP_MAX_UNCOMPRESSED_BYTES", total - 1)
    assert _put(api, session_id, "attachments", "bomb.docx", valid_docx).status_code == 415
    good = _put(api, session_id, "attachments", "cv.pdf", b"%PDF-synthetic",
        content_type="application/octet-stream")
    assert good.status_code == 200
    assert not any(p.name.startswith(".") for p in (tmp_path / "data" / "uploads" / session_id / "attachments").iterdir())


def test_m3_upload_per_file_size_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "ATTACHMENT_MAX_BYTES", 9)
    data = tmp_path / "data"; api = _client(data); session_id = _session(api)
    assert _put(api, session_id, "attachments", "exact.pdf", b"%PDF-xxxx").status_code == 200
    overflow_session = _session(api)
    app = api.app
    response = asyncio.run(_asgi(app, "PUT",
        f"/api/uploads/{overflow_session}/attachments?name=cv.pdf", [b"%PDF-", b"xxxxx"],
        [(b"content-type", b"application/octet-stream")]))
    assert response["status"] == 413
    folder = data / "uploads" / overflow_session / "attachments"
    assert not any(folder.iterdir())
    meta = json.loads((folder.parent / "meta.json").read_text())
    assert meta["files"] == {}


def test_m3_upload_count_limits(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "ATTACHMENT_MAX_COUNT", 1)
    api = _client(tmp_path / "data"); session_id = _session(api)
    with ThreadPoolExecutor(max_workers=4) as pool:
        statuses = list(pool.map(lambda number: _put(api, session_id, "attachments",
            f"safe-{number}.pdf", b"%PDF-one").status_code, range(4)))
    assert statuses.count(200) == 1 and statuses.count(409) == 3
    meta = json.loads((tmp_path / "data" / "uploads" / session_id / "meta.json").read_text())
    assert len(meta["files"]) == 1


def test_m3_upload_session_total_limit(tmp_path, monkeypatch):
    monkeypatch.setattr(store_module, "SESSION_MAX_BYTES", 9)
    api = _client(tmp_path / "data"); session_id = _session(api)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda number: _put(api, session_id, "attachments",
            f"safe-{number}.pdf", b"%PDF-one").status_code, range(2)))
    assert sorted(statuses) == [200, 413]
    assert len(list((tmp_path / "data" / "uploads" / session_id / "attachments").iterdir())) == 1


def test_m3_upload_filename_traversal_sanitised(tmp_path):
    api = _client(tmp_path / "data"); session_id = _session(api)
    cases = [("../outside.pdf", "outside.pdf"), (r"C:\\private\\cv.pdf", "cv.pdf"),
        ("/root/cv2.pdf", "cv2.pdf"), ("folder/\x00\x01   cv  .pdf", "cv .pdf")]
    for supplied, expected in cases:
        response = _put(api, session_id, "attachments", supplied, b"%PDF-safe")
        assert response.status_code == 200 and response.json()["display_name"] == expected
    assert not (tmp_path / "data" / "uploads" / "outside.pdf").exists()
    decomposed = "e\u0301" + "a" * 130 + ".pdf"
    item = _put(api, session_id, "attachments", decomposed, b"%PDF-safe").json()
    assert item["display_name"] == unicodedata.normalize("NFC", decomposed)[:120].strip()


def test_m3_upload_invalid_ids_404(tmp_path, monkeypatch):
    api = _client(tmp_path / "data")
    calls = []
    def forbidden(*args, **kwargs):
        calls.append((args, kwargs)); raise AssertionError("filesystem/path resolution reached")
    monkeypatch.setattr(store_module.UploadStore, "__init__", forbidden)
    for session_id in ("bad", "../etc", "A" * 32):
        assert api.get(f"/api/uploads/{session_id}").status_code == 404
    assert api.get(f"/api/uploads/{'a' * 32}/files/bad").status_code == 404
    assert calls == []
    assert not (tmp_path / "data" / "uploads").exists()


def test_m3_upload_cross_session_denied(tmp_path):
    api = _client(tmp_path / "data"); first, second = _session(api), _session(api)
    item = _put(api, first, "attachments", "cv.pdf", b"%PDF-safe").json()
    assert api.get(f"/api/uploads/{second}/files/{item['file_id']}").status_code == 404
    root = tmp_path / "data" / "uploads"
    alias_id = "f" * 32
    (root / alias_id).symlink_to(root / first, target_is_directory=True)
    assert api.get(f"/api/uploads/{alias_id}").status_code == 404
    assert api.delete(f"/api/uploads/{alias_id}").status_code == 404
    assert (root / first).is_dir()
    stored = root / first / "attachments" / f"{item['file_id']}.pdf"
    stored.unlink(); stored.symlink_to(root / second / "meta.json")
    assert api.get(f"/api/uploads/{first}/files/{item['file_id']}").status_code == 404


def test_m3_upload_download_headers(tmp_path):
    api = _client(tmp_path / "data"); session_id = _session(api)
    item = _put(api, session_id, "attachments", "Hồ sơ giả.pdf", b"%PDF-safe").json()
    response = api.get(f"/api/uploads/{session_id}/files/{item['file_id']}")
    assert response.status_code == 200 and response.headers["content-type"] == "application/pdf"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["content-security-policy"] == "sandbox; default-src 'none'"
    assert response.headers["content-disposition"].startswith("attachment; filename*=UTF-8''H%E1%BB%93")


def test_m3_upload_preview_pdf_only(tmp_path):
    api = _client(tmp_path / "data"); session_id = _session(api)
    pdf = _put(api, session_id, "attachments", "cv.pdf", b"%PDF-safe").json()
    docx = _put(api, session_id, "attachments", "cv.docx", _valid_docx(tmp_path)).json()
    root, manifest = _data(tmp_path)
    xlsx = _put(api, session_id, "sheet", manifest["workbook"], (root / manifest["workbook"]).read_bytes()).json()
    preview = api.get(f"/api/uploads/{session_id}/files/{pdf['file_id']}?mode=preview")
    assert preview.status_code == 200 and preview.headers["content-disposition"].startswith("inline;")
    assert api.get(f"/api/uploads/{session_id}/files/{docx['file_id']}?mode=preview").status_code == 415
    assert api.get(f"/api/uploads/{session_id}/files/{xlsx['file_id']}?mode=preview").status_code == 415


def test_m3_upload_candidate_attachment_listing(tmp_path):
    root, manifest = _data(tmp_path); api = _client(tmp_path / "data"); session_id = _session(api)
    _put(api, session_id, "sheet", manifest["workbook"], (root / manifest["workbook"]).read_bytes())
    for names in manifest["expected_candidate_to_attachments"].values():
        for name in names:
            assert _put(api, session_id, "attachments", name, (root / name).read_bytes()).status_code == 200
    unmatched = manifest["messy_variants"]["cv_without_matching_candidate"][0]
    _put(api, session_id, "attachments", unmatched, (root / unmatched).read_bytes())
    body = api.get(f"/api/uploads/{session_id}").json()
    actual = {item["candidate_code"]: sorted(a["display_name"] for a in item["attachments"])
        for item in body["candidates"]}
    expected = {code: sorted(sanitize_display_name(Path(name).name) for name in names)
        for code, names in manifest["expected_candidate_to_attachments"].items()}
    assert actual == expected
    assert [item["display_name"] for item in body["unmatched_attachments"]] == [Path(unmatched).name]
    bad_session = _session(api)
    malformed = tmp_path / "malformed.xlsx"
    with zipfile.ZipFile(malformed, "w") as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    assert _put(api, bad_session, "sheet", "malformed.xlsx", malformed.read_bytes()).status_code == 200
    response = api.get(f"/api/uploads/{bad_session}")
    assert response.status_code == 422 and response.json()["error"]["code"] == "invalid_uploaded_xlsx"


def test_m3_upload_delete_session(tmp_path, monkeypatch):
    api = _client(tmp_path / "data"); session_id = _session(api)
    folder = tmp_path / "data" / "uploads" / session_id
    assert api.delete(f"/api/uploads/{session_id}").status_code == 200 and not folder.exists()
    first, target = _session(api), _session(api)
    root = tmp_path / "data" / "uploads"; backup = root / ("e" * 32)
    original = store_module.shutil.rmtree
    def swap_then_delete(name, *, dir_fd=None):
        os.rename(first, backup.name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)
        os.symlink(target, first, target_is_directory=True, dir_fd=dir_fd)
        return original(name, dir_fd=dir_fd)
    monkeypatch.setattr(store_module.shutil, "rmtree", swap_then_delete)
    try:
        response = api.delete(f"/api/uploads/{first}")
        assert response.status_code == 409 and response.json()["error"]["code"] == "cleanup_conflict"
    finally:
        monkeypatch.setattr(store_module.shutil, "rmtree", original)
    assert (root / target).is_dir() and (root / backup.name).is_dir()


def test_m3_upload_ttl_and_startup_purge(tmp_path, monkeypatch, caplog, repo_root):
    data = tmp_path / "data"; api = _client(data); expired = _session(api)
    meta_path = data / "uploads" / expired / "meta.json"
    meta = json.loads(meta_path.read_text()); meta["accessed_at"] = 0
    meta_path.write_text(json.dumps(meta)); monkeypatch.setattr(store_module, "SESSION_IDLE_TTL_SECONDS", 1)
    assert api.get(f"/api/uploads/{expired}").status_code == 404 and not meta_path.parent.exists()
    leftover = _session(api); assert (data / "uploads" / leftover).exists()
    target = _session(api); alias = data / "uploads" / ("d" * 32)
    alias.symlink_to(data / "uploads" / target, target_is_directory=True)
    _client(data)
    assert not (data / "uploads" / leftover).exists() and not alias.exists()
    assert (data / "uploads" / target).exists() is False  # startup purges real sessions too
    caplog.clear(); create_app(Settings(data_dir=repo_root, ui_real_data_enabled=True))
    assert "error_code=unsafe_data_dir" in caplog.text and str(repo_root) not in caplog.text


def test_m3_upload_loopback_and_real_data_gate(tmp_path):
    assert _client(tmp_path / "one", peer="192.0.2.1").post("/api/uploads", json={}).status_code == 403
    assert _client(tmp_path / "two", enabled=False).post("/api/uploads", json={}).status_code == 403
    assert not (tmp_path / "one" / "uploads").exists() and not (tmp_path / "two" / "uploads").exists()
    app = create_app(Settings(data_dir=tmp_path / "three", ui_real_data_enabled=True))
    response = asyncio.run(_asgi(app, "POST", "/api/uploads", [b"{}"],
        [(b"content-type", b"application/json"), (b"content-length", b"2")]))
    assert response["status"] == 200
    ipv6 = _client(tmp_path / "four", peer="::1")
    assert ipv6.post("/api/uploads", json={}).status_code == 403
    assert not (tmp_path / "four" / "uploads").exists()


def test_m3_upload_refuses_data_dir_in_repo(repo_root):
    response = _client(repo_root, enabled=True).post("/api/uploads", json={})
    assert response.status_code == 503 and "ngoài repository" in response.json()["error"]["message"]
    assert not (repo_root / "uploads").exists()


def test_m3_upload_rejects_cross_origin_and_simple_content_types(tmp_path):
    api = _client(tmp_path / "data")
    assert api.post("/api/uploads", json={}, headers={"origin": "https://evil.invalid"}).status_code == 403
    assert api.post("/api/uploads", json={}, headers={"origin": "https://127.0.0.1:8000"}).status_code == 403
    assert api.post("/api/uploads", content="{}", headers={"content-type": "text/plain"}).status_code == 415
    assert api.post("/api/uploads", content="{", headers={"content-type": "application/json"}).status_code == 400
    app = create_app(Settings(data_dir=tmp_path / "lengths", ui_real_data_enabled=True))
    missing = asyncio.run(_asgi(app, "POST", "/api/uploads", [b"{}"],
        [(b"content-type", b"application/json")]))
    malformed = asyncio.run(_asgi(app, "POST", "/api/uploads", [b"{}"],
        [(b"content-type", b"application/json"), (b"content-length", b"bad")]))
    oversized = asyncio.run(_asgi(app, "POST", "/api/uploads", [b"{}"],
        [(b"content-type", b"application/json"), (b"content-length", b"65")]))
    mismatch = asyncio.run(_asgi(app, "POST", "/api/uploads", [b"{}"],
        [(b"content-type", b"application/json"), (b"content-length", b"3")]))
    assert [missing["status"], malformed["status"], oversized["status"], mismatch["status"]] == [411, 400, 413, 400]
    session_id = _session(api)
    assert _put(api, session_id, "attachments", "cv.pdf", b"%PDF-safe", "text/plain").status_code == 415
