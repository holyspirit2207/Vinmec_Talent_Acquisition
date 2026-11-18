from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.upload.store import UploadStore


STATIC = Path(__file__).parents[1] / "app/web/static"


def _record(number, gender, evaluation=""):
    return {"candidate_code": f"UV-{number:05d}", "full_name": f"Ứng viên {number}",
        "hospital": "Times City", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": number,
        "highest_degree": "Đại học", "practising_certificate": None, "consent": True,
        "cv_evaluation": evaluation, "interview_result": "", "submitted_date": "2026-01-01",
        "experience_summary": "", "school": "Đại học Y", "major": "Điều dưỡng",
        "channel": "Website", "work_type": "", "available_from": "", "gender": gender}


def _client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ui_real_data_enabled=True))
    store = UploadStore(tmp_path)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [_record(1, "Nam", "dat"), _record(2, "Nữ"),
        _record(3, "Nam")]
    store._write_meta(session, meta)
    return TestClient(app), session_id


def test_checkbox_facets_use_native_accessible_controls_and_hide_empty_facets():
    html = (STATIC / "index.html").read_text(encoding="utf-8")
    script = (STATIC / "app.js").read_text(encoding="utf-8")
    assert html.count('class="facet-options" role="group"') == 7
    assert html.count("<details><summary>") == 7
    assert 'checkbox.type = "checkbox"' in script
    assert "(${count} đã chọn)" in script
    assert 'closest("[data-facet-filter]").hidden = facets.length === 0' in script
    assert "params.append(key, value)" in script


def test_status_counts_follow_gender_but_ignore_doc_status(tmp_path):
    api, session = _client(tmp_path)
    body = api.get("/api/candidates", params={"session_id": session, "gender": "Nam",
        "doc_status": "du_ho_so"}).json()
    assert body["counts"]["all"] == 2
    assert body["counts"]["du_ho_so"] + body["counts"]["can_bo_sung"] == 2


def test_status_counts_follow_adjacent_evaluation_filter(tmp_path):
    api, session = _client(tmp_path)
    counts = api.get("/api/candidates", params={"session_id": session,
        "cv_evaluation": "dat"}).json()["counts"]
    assert counts["all"] == 1
    assert counts["du_ho_so"] + counts["can_bo_sung"] == 1
