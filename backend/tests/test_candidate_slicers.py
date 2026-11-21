from dataclasses import fields
from datetime import date

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.form_mapping import FORM_HEADERS, CandidateRecord, SENSITIVE_HEADERS, map_form_rows
from app.upload.store import UploadStore


def _record(number=1, **overrides):
    value = {"candidate_code": f"UV-{number:05d}", "full_name": f"Ứng Viên {number}",
        "hospital": "Times City", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": number,
        "highest_degree": "Đại học", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": "", "submitted_date": "2026-08-04",
        "experience_summary": "", "school": "Đại học Y", "major": "Điều dưỡng",
        "channel": "Website", "work_type": "Toàn thời gian", "available_from": "12/15/26"}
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


def _get(api, session_id, **params):
    return api.get("/api/candidates", params={"session_id": session_id, **params})


def test_record_maps_exact_approved_fields_with_profile_only_answers():
    values = {"Họ tên Anh/Chị:": " Test ", "Vị trí ứng tuyển thuộc Khối:": " Hỗ trợ ",
        "Tên trường học:": "  Đại học Y  ", "Chuyên ngành đào tạo:": "  Nội khoa ",
        "Anh/Chị biết đến tin tuyển dụng qua kênh nào?": "  Website  ",
        "Hình thức làm việc Anh/Chị mong muốn:": "  Toàn thời gian  ",
        "Thời gian có thể nhận việc:": "  Bất cứ khi nào có thể nhận việc  "}
    row = [values.get(header, "") for header in FORM_HEADERS]
    record = map_form_rows(list(FORM_HEADERS), [row])[0]
    assert (record.school, record.major, record.channel, record.work_type, record.available_from) == (
        "Đại học Y", "Nội khoa", "Website", "Toàn thời gian",
        "Bất cứ khi nào có thể nhận việc")
    assert {field.name for field in fields(CandidateRecord)} >= {"form_answers"}
    assert set(record.form_answers) >= SENSITIVE_HEADERS
    empty = map_form_rows(list(FORM_HEADERS), [["" for _ in FORM_HEADERS]])[0]
    assert (empty.school, empty.major, empty.channel, empty.work_type, empty.available_from) == (
        "", "", "", "", "")


@pytest.mark.parametrize(("key", "first", "second"), [
    ("school", "Đại học Y", "Đại học Dược"), ("major", "Nội", "Ngoại"),
    ("degree", "Đại học", "Cao đẳng"), ("hospital", "Times City", "Central Park"),
    ("channel", "Website", "Giới thiệu"), ("work_type", "Toàn thời gian", "Bán thời gian"),
])
def test_each_repeatable_value_filter_and_or_within_field(tmp_path, key, first, second):
    source = "highest_degree" if key == "degree" else key
    api, session = _client(tmp_path, [_record(1, **{source: first}), _record(2, **{source: second}),
        _record(3, **{source: "Khác"})])
    body = api.get("/api/candidates", params=[("session_id", session), (key, first),
        (key, second)]).json()
    assert [item["code"] for item in body["items"]] == ["UV-00001", "UV-00002"]


@pytest.mark.parametrize(("certificate", "value"), [
    ("co", True), ("chua", False), ("khong_ro", None),
])
def test_certificate_states(tmp_path, certificate, value):
    api, session = _client(tmp_path, [_record(1, practising_certificate=True),
        _record(2, practising_certificate=False), _record(3, practising_certificate=None)])
    body = _get(api, session, certificate=certificate).json()
    assert len(body["items"]) == 1
    assert body["items"][0]["code"] == f"UV-{(True, False, None).index(value) + 1:05d}"


def test_year_range_excludes_text_only_when_range_is_set(tmp_path):
    api, session = _client(tmp_path, [_record(1, experience_years=2),
        _record(2, experience_years=5), _record(3, experience_years="Trên 20 năm")])
    assert _get(api, session).json()["total"] == 3
    body = _get(api, session, years_min=3, years_max=10).json()
    assert [item["code"] for item in body["items"]] == ["UV-00002"]


def test_available_by_parses_dates_anytime_and_excludes_unknown(tmp_path):
    api, session = _client(tmp_path, [_record(1, available_from="12/15/26"),
        _record(2, available_from="Bất cứ khi nào có thể nhận việc"),
        _record(3, available_from="Trong 30 ngày")])
    body = _get(api, session, available_by=max(date.today(), date(2026, 12, 15)).isoformat()).json()
    assert [item["code"] for item in body["items"]] == ["UV-00001", "UV-00002"]


def test_new_filters_and_with_existing_filters(tmp_path):
    api, session = _client(tmp_path, [_record(1, school="A", channel="Website"),
        _record(2, school="A", channel="Giới thiệu"), _record(3, school="B", channel="Website")])
    body = _get(api, session, school="A", channel="Website", q="UV-00001").json()
    assert [item["code"] for item in body["items"]] == ["UV-00001"]


def test_no_new_filter_resets_to_all_records(tmp_path):
    api, session = _client(tmp_path, [_record(1), _record(2)])
    assert _get(api, session, school="Không có").json()["total"] == 0
    assert _get(api, session).json()["total"] == 2


@pytest.mark.parametrize(("params", "code"), [
    ({"certificate": "maybe"}, "invalid_certificate"),
    ({"years_min": "many"}, "invalid_years_min"),
    ({"years_max": "many"}, "invalid_years_max"),
    ({"years_min": 8, "years_max": 3}, "invalid_years_range"),
    ({"available_by": "15-12-2026"}, "invalid_available_by"),
    ({"available_by": "20261215"}, "invalid_available_by"),
])
def test_invalid_new_filters_have_stable_422_codes(tmp_path, params, code):
    api, session = _client(tmp_path, [_record()])
    response = _get(api, session, **params)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": code}}


def test_facets_have_whole_session_counts_not_filtered_counts(tmp_path):
    api, session = _client(tmp_path, [_record(1, school="A", channel="Website"),
        _record(2, school="A", channel="Giới thiệu"), _record(3, school="B", channel="Website")])
    facets = _get(api, session, school="B").json()["facets"]
    assert facets["school"] == [{"value": "A", "count": 2}, {"value": "B", "count": 1}]
    assert facets["channel"] == [
        {"value": "Giới thiệu", "count": 1}, {"value": "Website", "count": 2}]
    assert all(key in facets for key in ("major", "degree", "hospital", "work_type"))
