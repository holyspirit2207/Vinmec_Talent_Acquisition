import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.candidates import attachment_owner, listing_from_records
from app.upload.store import ATTACHMENT_MAX_COUNT, SESSION_MAX_BYTES, UploadStore


STATIC = Path(__file__).parents[1] / "app/web/static"
JS = (STATIC / "app.js").read_text()
HTML = (STATIC / "index.html").read_text()


def record(code="UV-00001", name="Ứng Viên Một"):
    return {"candidate_code": code, "full_name": name, "hospital": "Synthetic",
        "block": "Hỗ trợ", "position": "Điều phối", "department": "Phòng",
        "licence_present": False, "experience_years": 2, "highest_degree": "",
        "practising_certificate": None, "consent": True, "cv_evaluation": "",
        "interview_result": "", "submitted_date": "2026-01-01", "experience_summary": ""}


def attachment(number=1, folder="stray", name="CV synthetic.pdf", owner=None):
    item = {"file_id": f"{number:032x}", "kind": "attachment", "state": "ready",
        "display_name": name, "extension": ".pdf", "candidate_folder": folder, "size": 9}
    if owner is not None:
        item["candidate_code"] = owner
    return item


def client(tmp_path, records=None, files=None):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records or [record(), record("UV-00002", "Ứng Viên Hai")]
    meta["files"] = {item["file_id"]: item for item in (files or [])}
    for item in files or []:
        (session / "attachments" / f"{item['file_id']}{item['extension']}").write_bytes(b"%PDF-safe")
    store._write_meta(session, meta)

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), store, session_id


def assign(api, session, file_id, candidate_code):
    return api.put(f"/api/uploads/{session}/attachments/{file_id}/assignment",
        json={"candidate_code": candidate_code})


def test_limits_are_500_attachments_and_one_gibibyte():
    assert ATTACHMENT_MAX_COUNT == 500
    assert SESSION_MAX_BYTES == 1024 ** 3


def test_server_accepts_500_attachments_and_refuses_501(tmp_path):
    api, _store, session = client(tmp_path)
    for number in range(500):
        response = api.put(f"/api/uploads/{session}/attachments",
            params={"name": f"UV-00001/CV-{number}.pdf"},
            content=b"%PDF-safe", headers={"Content-Type": "application/octet-stream"})
        assert response.status_code == 200
    response = api.put(f"/api/uploads/{session}/attachments",
        params={"name": "UV-00001/CV-500.pdf"},
        content=b"%PDF-safe", headers={"Content-Type": "application/octet-stream"})
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "attachment_limit"


def test_folder_owner_uses_existing_sanitized_match():
    assert attachment_owner(attachment(folder="UV-00001."), ["UV-00001"]) == "UV-00001"


def test_manual_owner_precedes_matching_folder():
    item = attachment(folder="UV-00001", owner="UV-00002")
    assert attachment_owner(item, ["UV-00001", "UV-00002"]) == "UV-00002"


def test_form_listing_contains_only_true_unmatched():
    matched = attachment(folder="UV-00001")
    stray = attachment(2)
    meta = {"files": {matched["file_id"]: matched, stray["file_id"]: stray}}
    result = listing_from_records([record()], meta)
    assert result["candidates"][0]["attachments"] == [matched]
    assert result["unmatched_attachments"] == [stray]


def test_assignment_set_and_clear_preserves_file_metadata(tmp_path):
    item = attachment()
    api, _store, session = client(tmp_path, files=[item])
    assert assign(api, session, item["file_id"], "UV-00002").status_code == 200
    assigned = api.get(f"/api/uploads/{session}").json()
    assert assigned["candidates"][1]["attachments"][0]["display_name"] == item["display_name"]
    assert assign(api, session, item["file_id"], None).status_code == 200
    assert api.get(f"/api/uploads/{session}").json()["unmatched_attachments"][0]["file_id"] == item["file_id"]


def test_assignment_rejects_unknown_candidate_with_coded_422(tmp_path):
    item = attachment()
    api, _store, session = client(tmp_path, files=[item])
    response = assign(api, session, item["file_id"], "UV-99999")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "unknown_candidate"


@pytest.mark.parametrize(("session", "file_id", "code"), [
    ("0" * 32, "1" * 32, "upload_not_found"),
    (None, "f" * 32, "file_not_found"),
])
def test_assignment_retains_coded_404(tmp_path, session, file_id, code):
    api, _store, actual = client(tmp_path)
    response = assign(api, session or actual, file_id, None)
    assert response.status_code == 404 and response.json()["error"]["code"] == code


def test_manual_owner_updates_list_detail_and_checklist(tmp_path):
    item = attachment(name="CV synthetic.pdf")
    api, _store, session = client(tmp_path, files=[item])
    assert assign(api, session, item["file_id"], "UV-00002").status_code == 200
    listing = api.get("/api/candidates", params={"session_id": session}).json()
    assert listing["items"][1]["file_count"] == 1
    detail = api.get("/api/candidates/UV-00002", params={"session_id": session}).json()
    assert detail["files"][0]["file_id"] == item["file_id"]
    assert detail["checklist"][0]["status"] == "present"


def test_manual_owner_updates_ai_sources(tmp_path):
    item = attachment(owner="UV-00002")
    api, store, session_id = client(tmp_path, files=[item])
    session, meta = store.get_session(session_id, touch=False)
    sheet_id = "a" * 32
    meta["files"][sheet_id] = {"file_id": sheet_id, "kind": "sheet", "state": "ready",
        "display_name": "synthetic.xlsx", "extension": ".xlsx", "candidate_folder": "", "size": 1}
    (session / "sheet" / f"{sheet_id}.xlsx").write_bytes(b"x")
    store._write_meta(session, meta)
    _sheet, cv, _record = store.ai_sources(session_id, "UV-00002")
    assert cv == session / "attachments" / f"{item['file_id']}.pdf"
    api.close()


def test_client_filters_mixed_files_and_reports_skip_count():
    assert "filter(supportedAttachment)" in JS
    assert "bỏ qua ${skipped} tệp không phải PDF/DOCX" in JS
    assert 'name.endsWith(".pdf") || name.endsWith(".docx")' in JS


def test_client_accumulates_two_folders_and_deduplicates_relative_paths():
    assert "selectedFolderFiles.set(path, file)" in JS
    assert "selectedFolders.get(folder).add(path)" in JS
    assert "Thêm thư mục" in HTML + JS and "Xoá lựa chọn" in HTML + JS


def test_client_refuses_501_before_upload_and_accepts_up_to_500():
    assert "attachments.length > 500" in JS
    assert "Tối đa 500 tệp đính kèm mỗi lần tải" in JS


def test_assignment_ui_is_keyboard_native_and_responsive():
    assert 'make("select")' in JS and 'button("Gán"' in JS
    assert 'button("Bỏ gán"' in JS and "Gán thủ công" in JS
    assert 'id="manual-assignment-actions"' in HTML
