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
