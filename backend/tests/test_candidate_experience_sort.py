"""Regression coverage for stated-experience sorting (Part of #127)."""

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.store import UploadStore


def _record(number, years, evaluation=""):
    return {"candidate_code": f"UV-{number:05d}", "full_name": f"Ứng viên {number}",
        "hospital": "Synthetic", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": years,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": evaluation, "interview_result": "", "submitted_date": "2026-08-04",
        "experience_summary": ""}


def _client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ui_real_data_enabled=True))
    store = UploadStore(tmp_path)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [
        _record(1, 5), _record(2, "không rõ"), _record(3, 2),
        _record(4, None), _record(5, 5),
    ]
    store._write_meta(session, meta)
    return TestClient(app), session_id


def _get(api, session_id, **params):
    return api.get("/api/candidates", params={"session_id": session_id, **params})


def test_years_sort_both_directions_is_stable_and_unknown_last(tmp_path):
    api, session = _client(tmp_path)
    descending = _get(api, session, sort="years_desc").json()["items"]
    ascending = _get(api, session, sort="years_asc").json()["items"]
    assert [item["code"] for item in descending] == [
        "UV-00001", "UV-00005", "UV-00003", "UV-00002", "UV-00004"]
    assert [item["code"] for item in ascending] == [
        "UV-00003", "UV-00001", "UV-00005", "UV-00002", "UV-00004"]


def test_years_filters_include_special_stated_experience_values(tmp_path):
    api, session = _client(tmp_path)
    store = UploadStore(tmp_path)
    path, meta = store.get_session(session, touch=False)
    meta["candidate_records"] = [_record(1, "Dưới 1 năm"), _record(2, "Trên 20 năm")]
    store._write_meta(path, meta)

    def codes(**params):
        return [item["code"] for item in _get(api, session, **params).json()["items"]]

    assert codes(years_min=1) == ["UV-00002"]
    assert codes(years_min=0) == ["UV-00001", "UV-00002"]
    assert codes(years_max=0) == []
    assert codes(years_max=2) == ["UV-00001"]
    assert codes(years_min=5) == codes(years_min=20) == ["UV-00002"]
    assert codes(years_min=21) == []
    assert codes(years_max=25) == ["UV-00001", "UV-00002"]
    assert codes(years_max=20) == ["UV-00001"]


def test_years_sort_orders_special_stated_values_and_keeps_unknown_last(tmp_path):
    api, session = _client(tmp_path)
    store = UploadStore(tmp_path)
    path, meta = store.get_session(session, touch=False)
    meta["candidate_records"] = [_record(1, 0), _record(2, "Dưới 1 năm"), _record(3, 1),
        _record(4, 20), _record(5, "Trên 20 năm"), _record(6, ""),
        _record(7, "không rõ"), _record(8, "")]
    store._write_meta(path, meta)
    assert [item["code"] for item in _get(api, session, sort="years_asc").json()["items"]] == [
        "UV-00001", "UV-00002", "UV-00003", "UV-00004", "UV-00005", "UV-00006",
        "UV-00007", "UV-00008"]
    assert [item["code"] for item in _get(api, session, sort="years_desc").json()["items"]] == [
        "UV-00005", "UV-00004", "UV-00003", "UV-00002", "UV-00001", "UV-00006",
        "UV-00007", "UV-00008"]
    assert [item["code"] for item in _get(api, session, years_min=0).json()["items"]] == [
        "UV-00001", "UV-00002", "UV-00003", "UV-00004", "UV-00005"]


def test_years_filter_preserves_displayed_values_and_response_counts(tmp_path):
    api, session = _client(tmp_path)
    store = UploadStore(tmp_path)
    path, meta = store.get_session(session, touch=False)
    meta["candidate_records"] = [_record(1, "Dưới 1 năm", "dat"),
        _record(2, "Trên 20 năm"), _record(3, 6, "dat"), _record(4, "không rõ")]
    meta["candidate_records"][0]["school"] = meta["candidate_records"][1]["school"] = "A"
    meta["candidate_records"][2]["school"] = "B"
    meta["candidate_records"][3]["school"] = "A"
    store._write_meta(path, meta)
    body = _get(api, session, years_min=5, school="A").json()
    assert [item["years_experience"] for item in body["items"]] == ["Trên 20 năm"]
    assert body["total"] == body["counts"]["all"] == 1
    assert body["counts"]["du_ho_so"] + body["counts"]["can_bo_sung"] == 1
    assert body["evaluation_counts"] == {"da_danh_gia": 0, "chua_danh_gia": 1}
    assert body["facets"]["school"] == [{"value": "A", "count": 3}, {"value": "B", "count": 1}]


def test_years_sort_happens_before_pagination(tmp_path):
    api, session = _client(tmp_path)
    page = _get(api, session, sort="years_desc", page=2, page_size=2).json()
    assert page["total"] == 5
    assert [item["code"] for item in page["items"]] == ["UV-00003", "UV-00002"]


@pytest.mark.parametrize("value", ["years", "experience_desc", "years_newest"])
def test_other_experience_sort_values_remain_invalid(tmp_path, value):
    api, session = _client(tmp_path)
    response = _get(api, session, sort=value)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_sort"}}


def test_evaluated_and_unevaluated_filters_partition_all_and_preserve_exact_dat(tmp_path):
    api, session = _client(tmp_path)
    store = UploadStore(tmp_path)
    path, meta = store.get_session(session, touch=False)
    meta["candidate_records"] = [
        _record(1, 1, "dat"), _record(2, 2, "Phù hợp, mời phỏng vấn"),
        _record(3, 3, ""), _record(4, 4, "chua_danh_gia"),
    ]
    store._write_meta(path, meta)
    all_total = _get(api, session).json()["total"]
    evaluated = _get(api, session, cv_evaluation="da_danh_gia").json()
    unevaluated = _get(api, session, cv_evaluation="chua_danh_gia").json()
    exact_dat = _get(api, session, cv_evaluation="dat").json()
    assert evaluated["total"] + unevaluated["total"] == all_total == 4
    assert [item["code"] for item in evaluated["items"]] == ["UV-00001", "UV-00002"]
    assert [item["code"] for item in exact_dat["items"]] == ["UV-00001"]
