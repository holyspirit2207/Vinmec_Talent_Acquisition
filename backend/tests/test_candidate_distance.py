import json
import logging

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.upload.form_mapping import FORM_HEADERS, map_form_rows, serialize_records
from app.upload.store import UploadStore


def _record(number, distance):
    return {"candidate_code": f"UV-{number:05d}", "full_name": f"Synthetic {number}",
        "hospital": "Times City", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": 1,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": "", "submitted_date": "2026-01-01",
        "experience_summary": "", "area": "Hà Nội · Cầu Giấy", "distance_km": distance}


def _client(tmp_path, records):
    app = create_app(Settings(data_dir=tmp_path, ui_real_data_enabled=True))
    store = UploadStore(tmp_path); session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records; meta["files"] = {}; store._write_meta(session, meta)
    return TestClient(app), session_id


def test_filter_sort_unknown_last_and_adjacent_inputs(tmp_path):
    api, session = _client(tmp_path, [_record(1, 30), _record(2, None), _record(3, 5)])
    base = {"session_id": session}
    assert [x["code"] for x in api.get("/api/candidates", params={**base,
        "sort": "distance_asc"}).json()["items"]] == ["UV-00003", "UV-00001", "UV-00002"]
    assert [x["code"] for x in api.get("/api/candidates", params={**base,
        "sort": "distance_desc"}).json()["items"]] == ["UV-00001", "UV-00003", "UV-00002"]
    assert [x["code"] for x in api.get("/api/candidates", params={**base,
        "max_km": "20"}).json()["items"]] == ["UV-00003"]
    assert api.get("/api/candidates", params=base).json()["total"] == 3
    assert api.get("/api/candidates", params={**base, "max_km": "near"}).status_code == 422


def test_raw_address_is_discarded_from_records_api_errors_and_logs(tmp_path, caplog):
    street = "UNIQUE-STREET-FRAGMENT-91"
    values = {"Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Bệnh viện mong muốn làm việc:": "Vinmec Times City",
        "Địa chỉ hiện tại:": f"{street}, P. Cầu Giấy, Hà Nội"}
    row = [values.get(header, "") for header in FORM_HEADERS]
    with caplog.at_level(logging.DEBUG):
        record = map_form_rows(list(FORM_HEADERS), [row])[0]
    serialized = json.dumps(serialize_records([record]), ensure_ascii=False)
    api, session = _client(tmp_path, serialize_records([record]))
    response = api.get("/api/candidates", params={"session_id": session})
    error = api.get("/api/candidates", params={"session_id": session, "max_km": street})
    assert record.area == "Hà Nội · Cầu Giấy" and record.distance_km == 8
    assert street in serialized
    assert all(street not in value for value in (response.text, error.text, caplog.text))
