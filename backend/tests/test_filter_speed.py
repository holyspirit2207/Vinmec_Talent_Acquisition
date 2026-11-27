from unittest.mock import patch

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.upload import candidates as candidate_helpers
from app.upload.candidates import listing_from_records
from app.upload.store import UploadStore


def record(number, **values):
    item = {"candidate_code": f"UV-{number:05d}", "full_name": f"Synthetic {number}",
        "hospital": "Synthetic", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": number % 20,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": "Đạt" if number % 2 else "", "interview_result": "",
        "submitted_date": "2026-01-01", "experience_summary": "",
        "distance_km": number % 100}
    item.update(values)
    return item


def attachment(number, folder, owner_marker=False, owner=None):
    item = {"file_id": f"{number:032x}", "kind": "attachment", "state": "ready",
        "display_name": f"CV synthetic {number}.pdf", "extension": ".pdf",
        "candidate_folder": folder, "size": 9}
    if owner_marker:
        item["candidate_code"] = owner
    return item


def prepared(tmp_path, count=14_000, attachments=50):
    data = tmp_path / "synthetic-data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [record(number) for number in range(1, count + 1)]
    files = [attachment(number, f"UV-{number:05d}.") for number in range(1, attachments)]
    files.append(attachment(attachments, "UNMATCHED"))
    meta["files"] = {item["file_id"]: item for item in files}
    for item in files:
        (session / "attachments" / f"{item['file_id']}.pdf").write_bytes(b"%PDF-safe")
    store._write_meta(session, meta)

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), store, session_id, meta


def sanitize_calls(action):
    original = candidate_helpers.sanitize_name
    with patch.object(candidate_helpers, "sanitize_name", wraps=original) as mocked:
        result = action()
    return result, mocked.call_count


def test_large_list_sanitizes_14000_codes_and_50_folders_once(tmp_path):
    api, _store, session, _meta = prepared(tmp_path)
    response, calls = sanitize_calls(lambda: api.get(
        "/api/candidates", params={"session_id": session, "page_size": 1}))
    assert response.status_code == 200 and response.json()["total"] == 14_000
    assert calls == 14_050


def test_large_detail_sanitizes_14000_codes_and_50_folders_once(tmp_path):
    api, _store, session, _meta = prepared(tmp_path)
    response, calls = sanitize_calls(lambda: api.get(
        "/api/candidates/UV-00001", params={"session_id": session, "quick_view": True}))
    assert response.status_code == 200 and len(response.json()["files"]) == 1
    assert calls == 14_050


def test_large_upload_listing_sanitizes_14000_codes_and_50_folders_once(tmp_path):
    _api, _store, _session, meta = prepared(tmp_path)
    result, calls = sanitize_calls(lambda: listing_from_records(meta["candidate_records"], meta))
    assert len(result["candidates"]) == 14_000
    assert len(result["unmatched_attachments"]) == 1 and calls == 14_050


def test_evaluation_counts_match_old_requests_with_combined_filters(tmp_path):
    api, store, session, _meta = prepared(tmp_path, count=40, attachments=2)
    path, meta = store.get_session(session, touch=False)
    meta["candidate_records"][1]["cv_evaluation"] = "chua_danh_gia"
    store._write_meta(path, meta)
    params = {"session_id": session, "doc_status": "can_bo_sung", "min_fit": 0,
        "max_km": 25, "position": "Điều phối", "cv_evaluation": "Đạt"}
    result = api.get("/api/candidates", params=params).json()
    old_params = {key: value for key, value in params.items() if key != "cv_evaluation"}
    evaluated = api.get("/api/candidates", params={**old_params,
        "cv_evaluation": "da_danh_gia"}).json()["total"]
    unevaluated = api.get("/api/candidates", params={**old_params,
        "cv_evaluation": "chua_danh_gia"}).json()["total"]
    assert result["evaluation_counts"] == {
        "da_danh_gia": evaluated, "chua_danh_gia": unevaluated}


def test_read_touches_are_throttled_but_expired_session_is_deleted(tmp_path, monkeypatch):
    _api, store, session_id, _meta = prepared(tmp_path, count=2, attachments=1)
    session, meta = store.get_session(session_id, touch=False)
    writes = 0
    original = store._write_meta

    def counted(path, value):
        nonlocal writes
        writes += 1
        return original(path, value)

    monkeypatch.setattr(store, "_write_meta", counted)
    store.get_session(session_id)
    store.get_session(session_id)
    assert writes == 0
    meta["accessed_at"] = 0
    original(session, meta)
    writes = 0
    store.get_session(session_id)
    store.get_session(session_id)
    assert writes == 1
    stale = store.get_session(session_id, touch=False)[1]
    stale["accessed_at"] = 0
    original(session, stale)
    monkeypatch.setattr("app.upload.store.SESSION_IDLE_TTL_SECONDS", 1)
    store.sweep_expired()
    assert not session.exists()


def test_attachment_rules_preserve_first_duplicate_manual_unknown_and_unmatched():
    records = [record(1, candidate_code="UV-1"), record(2, candidate_code="UV-1.")]
    first = attachment(1, "UV-1")
    manual = attachment(2, "UV-1", owner_marker=True, owner="UV-1.")
    unknown = attachment(3, "UV-1", owner_marker=True, owner="UNKNOWN")
    stray = attachment(4, "STRAY")
    meta = {"files": {item["file_id"]: item for item in (first, manual, unknown, stray)}}
    result = listing_from_records(records, meta)
    assert [item["file_id"] for item in result["candidates"][0]["attachments"]] == [first["file_id"]]
    assert [item["file_id"] for item in result["candidates"][1]["attachments"]] == [manual["file_id"]]
    assert [item["file_id"] for item in result["unmatched_attachments"]] == [
        unknown["file_id"], stray["file_id"]]
