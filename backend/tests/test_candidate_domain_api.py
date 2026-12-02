import json
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.completeness import (
    CompletenessConfigError, completeness, load_rules, type_documents,
)
from app.upload.store import UploadStore


def _record(number=1, **overrides):
    value = {"candidate_code": f"UV-{number:05d}", "full_name": f"Ứng Viên {number}",
        "hospital": "Synthetic", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": number,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": f"SECRET-INTERVIEW-{number}",
        "submitted_date": "2026-08-04", "experience_summary": ""}
    value.update(overrides)
    return value


def _client(tmp_path, records, files=None):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records
    meta["files"] = files or {}
    store._write_meta(session, meta)

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), session_id, data


def _get(api, session_id, **params):
    return api.get("/api/candidates", params={"session_id": session_id, **params})


@pytest.mark.parametrize(("block", "names", "status", "missing"), [
    ("Hỗ trợ", ["CV Nguyen.pdf"], "du_ho_so", []),
    ("Hỗ trợ", [], "can_bo_sung", ["cv"]),
    ("Chuyên môn", ["cv.pdf", "bằng cấp.pdf", "CCHN.pdf"], "du_ho_so", []),
    ("Chuyên môn", ["CV.pdf"], "can_bo_sung", ["degree", "practising_certificate"]),
])
def test_default_completeness_for_both_blocks(tmp_path, block, names, status, missing):
    result = completeness(block, "Position", names, load_rules(tmp_path))
    assert (result["doc_status"], result["missing"]) == (status, missing)


def test_position_override_wins_over_block(tmp_path):
    (tmp_path / "completeness_rules.json").write_text(json.dumps({
        "blocks": {"Hỗ trợ": ["cv", "degree"]}, "positions": {"Điều phối": []}}))
    assert completeness("Hỗ trợ", "Điều phối", [], load_rules(tmp_path))["doc_status"] == "du_ho_so"


def test_block_override_applies_without_position_override(tmp_path):
    (tmp_path / "completeness_rules.json").write_text(json.dumps({
        "blocks": {"Hỗ trợ": ["degree"]}, "positions": {}}))
    result = completeness("Hỗ trợ", "Khác", [], load_rules(tmp_path))
    assert result["missing"] == ["degree"]


def test_unknown_block_is_rule_missing(tmp_path):
    result = completeness("Không rõ", "Không rõ", [], load_rules(tmp_path))
    assert result == {"doc_status": "can_bo_sung", "missing": [], "reason": "rule_missing"}


@pytest.mark.parametrize("value", ["not json", "{}", '{"blocks":{},"positions":{"x":["bad"]}}'])
def test_invalid_override_never_falls_back(tmp_path, value):
    (tmp_path / "completeness_rules.json").write_text(value)
    with pytest.raises(CompletenessConfigError, match="completeness_config_invalid"):
        load_rules(tmp_path)


def test_document_typing_is_diacritic_insensitive_and_retains_unmatched():
    names = ["CV.pdf", "Bằng cấp.pdf", "Giấy phép hành nghề.pdf", "ảnh.pdf"]
    typed = type_documents(names)
    assert typed == {"cv": ["CV.pdf"], "degree": ["Bằng cấp.pdf"],
        "practising_certificate": ["Giấy phép hành nghề.pdf"], "unmatched": ["ảnh.pdf"]}


def test_defaults_are_marked_pending_hr_confirmation():
    value = json.loads((Path(__file__).parents[1] / "app/upload/completeness_defaults.json").read_text())
    assert value["status"] == "pending_hr_confirmation"


def test_api_defaults_and_exact_item_keys(tmp_path):
    api, session, _ = _client(tmp_path, [_record()])
    response = _get(api, session)
    assert response.status_code == 200
    body = response.json()
    assert (body["total"], body["page"], body["page_size"]) == (1, 1, 25)
    assert set(body["items"][0]) == {"code", "name", "khoi", "position", "job_title", "department",
        "years_experience", "actual_experience", "file_count", "doc_status", "cv_evaluation", "doc_done",
        "doc_total", "needs", "fit", "ai_fit", "area", "distance_km"}
    assert set(body["items"][0]["fit"]) == {"percent", "met", "known", "unknown", "level", "coverage", "code_weight", "docs_missing", "criteria"}


def test_actual_experience_list_filter_and_detail_are_derived_without_summary_leak(tmp_path):
    records = [
        _record(1, experience_years=3, submitted_date="2026-11-01",
            experience_summary="Synthetic private 01/2023 - now"),
        _record(2, experience_years=10, submitted_date="2026-11-01",
            experience_summary="Synthetic private 01/2025 - now"),
        _record(3, experience_years=None, submitted_date="2026-11-01",
            experience_summary="Synthetic private 01/2024 - 12/2024"),
    ]
    api, session, _ = _client(tmp_path, records)
    body = _get(api, session).json()
    assert [item["actual_experience"]["verdict"] for item in body["items"]] == [
        "Khớp", "Ngắn hơn số năm khai", "Chưa khai số năm"]
    assert b"Synthetic private" not in _get(api, session).content
    filtered = _get(api, session, actual_experience="ngan_hon").json()
    assert ([item["code"] for item in filtered["items"]], filtered["counts"]["all"]) == (["UV-00002"], 1)
    detail = api.get("/api/candidates/UV-00002", params={"session_id": session}).json()
    assert detail["actual_experience"] == filtered["items"][0]["actual_experience"]


def test_actual_experience_is_read_only_for_shown_rows_unless_filtered(tmp_path, monkeypatch):
    from app.web import candidates_api

    records = [_record(i, experience_years=1, submitted_date="2026-11-01",
        experience_summary="01/2024 - 12/2024" if i % 2 else "01/2018 - 12/2024") for i in range(1, 8)]
    api, session, _ = _client(tmp_path, records)
    read, real = [], candidates_api.read_actual_experience
    monkeypatch.setattr(candidates_api, "read_actual_experience",
        lambda *args: read.append(args) or real(*args))
    page = _get(api, session, page=2, page_size=3).json()
    assert [(item["code"], item["actual_experience"]["total_months"]) for item in page["items"]] == [
        ("UV-00004", 84), ("UV-00005", 12), ("UV-00006", 84)]
    assert len(read) == 3
    filtered = _get(api, session, actual_experience="khop", page_size=3).json()
    assert (filtered["total"], [item["code"] for item in filtered["items"]]) == (
        4, ["UV-00001", "UV-00003", "UV-00005"])


def test_api_pages_3000_rows_and_out_of_range(tmp_path):
    api, session, _ = _client(tmp_path, [_record(i) for i in range(1, 3001)])
    page = _get(api, session, page=2, page_size=100).json()
    assert page["total"] == 3000 and page["items"][0]["code"] == "UV-00101"
    assert _get(api, session, page=31, page_size=100).json()["items"] == []


def test_page_size_101_is_coded_422_without_echo(tmp_path):
    api, session, _ = _client(tmp_path, [_record()])
    response = _get(api, session, page_size=101)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_page_size"}} and b"101" not in response.content


@pytest.mark.parametrize("q", ["ung vien 1", "ỨNG VIÊN 1", "uv-00001"])
def test_search_name_or_code_is_case_and_diacritic_insensitive(tmp_path, q):
    api, session, _ = _client(tmp_path, [_record(1), _record(2)])
    assert _get(api, session, q=q).json()["total"] == 1


def test_filters_combine_with_and_and_facets_are_distinct(tmp_path):
    records = [_record(1, position="A", cv_evaluation="Đạt"),
        _record(2, position="A", cv_evaluation=""), _record(3, position="B")]
    api, session, _ = _client(tmp_path, records)
    body = _get(api, session, position="A", doc_status="can_bo_sung",
        cv_evaluation="chua_danh_gia").json()
    assert [item["code"] for item in body["items"]] == ["UV-00002"]
    assert body["facets"] == {"position": ["A", "B"], "doc_status": ["can_bo_sung"],
        "cv_evaluation": ["chua_danh_gia", "Đạt"], "school": [], "major": [],
        "degree": [], "hospital": [{"value": "Synthetic", "count": 3}],
        "channel": [], "work_type": []}


def test_fit_sort_filter_are_before_pagination_stable_and_null_last(tmp_path):
    records = [_record(1, position="A", experience_years=3),
        _record(2, position="A", experience_years=1),
        _record(3, position="A", experience_years=3),
        _record(4, block="Không rõ", position="Không rõ", experience_years=20)]
    api, session, data = _client(tmp_path, records)
    (data / "completeness_rules.json").write_text(json.dumps({"blocks": {}, "positions": {
        "A": {"required": [], "optional": [], "min_experience_years": 2,
            "min_education": None, "fit_criteria": [{"id": "experience", "label": "Kinh nghiệm",
                "description": "", "weight": 100, "kind": "experience_years",
                "target_years": 4}]}}, "aliases": {}}))

    # 3/4 years = 75 (Cao); 1 year fails the 2-year must-have (25, Chưa đạt); UV-4 has no rule.
    descending = _get(api, session, sort="fit_desc", page=1, page_size=2).json()
    assert [item["code"] for item in descending["items"]] == ["UV-00001", "UV-00003"]
    assert descending["total"] == 4
    everything = _get(api, session, sort="fit_desc").json()
    assert [item["code"] for item in everything["items"]] == [
        "UV-00001", "UV-00003", "UV-00004", "UV-00002"]
    ascending = _get(api, session, sort="fit_asc").json()
    assert [item["code"] for item in ascending["items"]] == [
        "UV-00002", "UV-00001", "UV-00003", "UV-00004"]
    filtered = _get(api, session, min_fit=70).json()
    assert [item["code"] for item in filtered["items"]] == ["UV-00001", "UV-00003"]


def test_ai_fit_sort_is_before_pagination_and_null_last(tmp_path):
    api, session, data = _client(tmp_path, [_record(1), _record(2), _record(3)])
    store = UploadStore(data)
    path, meta = store.get_session(session, touch=False)
    meta["ai_fits"] = {"UV-00001": {"percent": 40}, "UV-00003": {"percent": 80}}
    store._write_meta(path, meta)
    descending = _get(api, session, sort="ai_fit_desc", page_size=2).json()
    assert [item["code"] for item in descending["items"]] == ["UV-00003", "UV-00001"]
    ascending = _get(api, session, sort="ai_fit_asc").json()
    assert [item["code"] for item in ascending["items"]] == ["UV-00001", "UV-00003", "UV-00002"]
    assert ascending["items"][-1]["ai_fit"] == {"percent": None}


@pytest.mark.parametrize(("params", "code"), [
    ({"sort": "newest"}, "invalid_sort"),
    ({"min_fit": -1}, "invalid_min_fit"),
    ({"min_fit": 101}, "invalid_min_fit"),
    ({"min_fit": "many"}, "invalid_min_fit"),
])
def test_invalid_fit_query_is_coded_422(tmp_path, params, code):
    api, session, _ = _client(tmp_path, [_record()])
    response = _get(api, session, **params)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": code}}


def test_full_response_scan_never_exposes_interview_result(tmp_path):
    records = [_record(i) for i in range(1, 132)]
    sensitive = {
        "licence_number": "SENSITIVE-LICENCE", "email": "sensitive@example.invalid",
        "phone": "SENSITIVE-PHONE", "address": "SENSITIVE-ADDRESS",
        "birth_date": "SENSITIVE-BIRTH", "identity_number": "SENSITIVE-IDENTITY",
        "licence_issue_date": "SENSITIVE-LICENCE-DATE",
        "current_income": "SENSITIVE-CURRENT-INCOME",
        "desired_income": "SENSITIVE-DESIRED-INCOME", "employee_info": "SENSITIVE-EMPLOYEE",
    }
    records[0].update(sensitive)
    api, session, _ = _client(tmp_path, records)
    content = b"".join(_get(api, session, page=page, page_size=100).content for page in (1, 2))
    assert b"interview_result" not in content and b"SECRET-INTERVIEW" not in content
    assert not any(value.encode() in content for value in sensitive.values())


def test_unknown_session_is_coded_404(tmp_path):
    api, _session, _ = _client(tmp_path, [])
    response = _get(api, "0" * 32)
    assert response.status_code == 404 and response.json() == {"error": {"code": "upload_not_found"}}


@pytest.mark.parametrize("method", ["post", "put", "patch", "delete"])
def test_candidate_endpoint_is_get_only(tmp_path, method):
    api, session, _ = _client(tmp_path, [])
    assert getattr(api, method)("/api/candidates", params={"session_id": session}).status_code == 405


def test_invalid_runtime_override_returns_code_without_values(tmp_path, caplog):
    api, session, data = _client(tmp_path, [_record(cv_evaluation="PRIVATE-CELL")])
    (data / "completeness_rules.json").write_text("PRIVATE-CELL")
    response = _get(api, session)
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "completeness_config_invalid"}}
    assert "PRIVATE-CELL" not in caplog.text and b"PRIVATE-CELL" not in response.content


def test_detail_adds_row_local_experience_without_changing_existing_fields(tmp_path):
    first = _record(1, experience_years=0,
        experience_summary="Feb 2026 - Jun 2026", position="Điều phối")
    second = _record(2, experience_years="20", experience_summary="Jan 2000 - now")
    api, session, data = _client(tmp_path, [first, second])
    (data / "completeness_rules.json").write_text(json.dumps({"blocks": {}, "positions": {
        "Điều phối": {"required": [], "optional": [], "min_experience_years": 1,
            "min_education": None}}, "aliases": {}}))

    body = api.get(f"/api/candidates/{first['candidate_code']}",
        params={"session_id": session}).json()
    experience_value = body.pop("experience")
    assert experience_value == {"total_months": 5, "stated_years": 0.0,
        "status": ["matches", "below_minimum"]}
    assert body["experience_summary"] == first["experience_summary"]
    assert body["years_experience"] == first["experience_years"]
    assert second["experience_summary"] not in json.dumps(body)


def test_detail_returns_session_ai_result_or_null_without_changing_list(tmp_path):
    api, session, data = _client(tmp_path, [_record()])
    before = _get(api, session).content
    assert api.get("/api/candidates/UV-00001", params={"session_id": session}).json()[
        "ai_result"] is None
    stored = UploadStore(data).save_ai_result(session, "UV-00001", {
        "summary": "Synthetic accepted result", "evidence": [], "confidence": 0.5,
        "uncertainty": "Synthetic uncertainty", "criteria": [], "notes": {},
    })
    detail = api.get("/api/candidates/UV-00001", params={"session_id": session}).json()
    assert detail["ai_result"] == stored
    assert _get(api, session).content == before


def test_list_response_is_byte_identical_for_experience_enrichment(tmp_path):
    record = _record(experience_summary="PRIVATE-RANGE Jan 2020 - now")
    api, session, _ = _client(tmp_path, [record])
    before = _get(api, session).content
    detail = api.get(f"/api/candidates/{record['candidate_code']}", params={"session_id": session})
    after = _get(api, session).content
    assert before == after and b"experience_summary" not in before
    assert detail.status_code == 200


def test_experience_source_never_leaks_to_flags_logs_or_errors(tmp_path, caplog):
    secret = "PRIVATE-SYNTHETIC-FRAGMENT"
    record = _record(experience_summary=secret)
    api, session, _ = _client(tmp_path, [record])
    response = api.get(f"/api/candidates/{record['candidate_code']}", params={"session_id": session})
    value = response.json()["experience"]
    assert value == {"total_months": None, "stated_years": 1.0,
        "status": ["unparsed_segments"]}
    assert secret not in repr(value) and secret not in caplog.text


def test_invalid_submitted_date_keeps_stated_value_but_does_not_guess_total(tmp_path):
    record = _record(experience_years=2, experience_summary="Jan 2020 - now",
        submitted_date="not-a-date")
    api, session, _ = _client(tmp_path, [record])
    value = api.get(f"/api/candidates/{record['candidate_code']}",
        params={"session_id": session}).json()["experience"]
    assert value == {"total_months": None, "stated_years": 2.0,
        "status": ["unparsed_segments"]}
