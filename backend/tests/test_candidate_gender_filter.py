import json
from pathlib import Path
import re

from fastapi.testclient import TestClient

from app.ai.injection import InjectionDecision, InjectionResult
from app.ai.prompt import build_prompt_request
from app.ai.redact import redact_text
from app.ai.synthetic_gate import SyntheticGateResult
from app.config import Settings
from app.main import create_app
from app.upload.form_mapping import FORM_HEADERS, map_form_rows
from app.upload.store import UploadStore


LEGAL_NOTE = ("Lưu ý pháp lý: không dùng giới tính để loại ứng viên (BLLĐ 2019 Điều 8, "
    "Luật Bình đẳng giới). Cần bộ phận pháp chế/nhân sự Vinmec xác nhận.")


def _record(number, **overrides):
    value = {"candidate_code": f"UV-{number:05d}", "full_name": f"Ứng viên {number}",
        "hospital": "Times City", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Nhân sự", "licence_present": False, "experience_years": 3,
        "highest_degree": "Đại học", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": "", "submitted_date": "2026-11-17",
        "experience_summary": "", "school": "Đại học Y", "major": "Điều dưỡng",
        "channel": "Website", "work_type": "Toàn thời gian", "available_from": "",
        "gender": "Không rõ"}
    value.update(overrides)
    return value


def _client(tmp_path, records):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records
    store._write_meta(session, meta)
    return TestClient(app), session_id


def test_gender_mapping_trims_and_empty_becomes_unknown():
    def mapped(raw):
        values = {"Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
            "Giới tính:": raw}
        return map_form_rows(list(FORM_HEADERS),
            [[values.get(header, "") for header in FORM_HEADERS]])[0].gender

    assert mapped("  Nữ  ") == "Nữ"
    assert mapped("   ") == "Không rõ"


def test_repeatable_gender_filter_ors_values_and_ands_existing_filters(tmp_path):
    api, session = _client(tmp_path, [_record(1, gender="Nữ", school="A"),
        _record(2, gender="Nam", school="A"), _record(3, gender="Nữ", school="B")])
    response = api.get("/api/candidates", params=[("session_id", session), ("gender", "Nữ"),
        ("gender", "Nam"), ("school", "A")])
    assert response.status_code == 200
    assert [item["code"] for item in response.json()["items"]] == ["UV-00001", "UV-00002"]


def test_gender_facet_counts_whole_session(tmp_path):
    api, session = _client(tmp_path, [_record(1, gender="Nữ", school="A"),
        _record(2, gender="Nữ", school="B"), _record(3, gender="Nam", school="B")])
    facets = api.get("/api/candidates", params={"session_id": session, "school": "A"}).json()["facets"]
    assert facets["gender"] == [{"value": "Nam", "count": 1}, {"value": "Nữ", "count": 2}]


def test_gender_is_not_a_sort_option(tmp_path):
    api, session = _client(tmp_path, [_record(1)])
    response = api.get("/api/candidates", params={"session_id": session, "sort": "gender"})
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_sort"}}


def test_advanced_filter_shows_exact_legal_note():
    page = (Path(__file__).parents[1] / "app/web/static/index.html").read_text(encoding="utf-8")
    assert 'id="gender" class="facet-options"' in page
    assert LEGAL_NOTE not in re.sub(r"\s+", " ", page)
    assert "gender-legal-note" not in page


def test_gender_is_only_present_when_already_in_dossier_prompt_text():
    injection = InjectionResult(InjectionDecision.ALLOW, (), ())
    gate = SyntheticGateResult(allowed=True, code="synthetic_gate_allowed")
    text = "Synthetic dossier without protected-trait metadata."
    request = build_prompt_request(redact_text(text), injection, gate,
        "Synthetic_Request_Nonce_00000001")
    candidate_text = json.loads(request["messages"][1]["content"].splitlines()[2])
    assert candidate_text == text
    assert "Giới tính" not in candidate_text
