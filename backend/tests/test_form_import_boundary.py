from dataclasses import asdict, fields
import json
import unicodedata

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.demo_data.generator import _xlsx, generate, generate_vinmec_form
from app.main import create_app
from app.upload import store as store_module
from app.upload.form_mapping import (
    CandidateRecord, FORM_MATCH_MIN_HEADERS, FormMappingError, SENSITIVE_HEADERS, looks_like_form,
    map_form_rows, normalize_header, recognized_headers, serialize_records,
)


# Independent issue-contract fixture: do not import or derive the production list.
EXPECTED_HEADERS = [
    "Primary Column",
    "Ngày nộp CV",
    "Đánh giá CV",
    "Kết quả phỏng vấn",
    "Bệnh viện mong muốn làm việc:",
    "Vị trí ứng tuyển thuộc Khối:",
    "(Khối Chuyên môn) Vị trí ứng tuyển:",
    "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển",
    "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:",
    "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:",
    "Họ tên Anh/Chị:",
    "Số giấy phép hành nghề:",
    "Tóm tắt về kinh nghiệm của Anh/Chị:",
    "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:",
    "Bằng cấp cao nhất:",
    "EMAIL của Anh/Chị thường sử dụng:",
    "Số điện thoại Anh/Chị:",
    "Địa chỉ hiện tại:",
    "Anh/Chị đã có Chứng chỉ hành nghề chưa?",
    "Giới tính:",
    "Chuyên ngành đào tạo:",
    "Anh/Chị đã từng ứng tuyển vào Vinmec chưa?",
    "Ngày tháng năm sinh:",
    "Số CMT/ CCCD:",
    "Tên trường học:",
    "Thời gian dự kiến hoàn thiện Chứng chỉ hành nghề:",
    "Ngày cấp giấy phép hành nghề:",
    "CME/CNE/SPECIALIST CERTIFICATE:",
    "Thời gian có thể nhận việc:",
    "Thu nhập hiện tại của Anh/Chị? (Triệu)",
    "Thu nhập mong muốn của Anh/Chị? (Triệu)",
    "Anh/Chị biết đến tin tuyển dụng qua kênh nào?",
    "Nơi làm việc của CBNV:",
    "Thông tin CBNV:",
    "BẢO VỆ DỮ LIỆU CÁ NHÂN",
    "Hình thức làm việc Anh/Chị mong muốn:",
]


def _row(**values):
    return [values.get(header, "") for header in EXPECTED_HEADERS]


def _client(data_dir):
    app = create_app(Settings(data_dir=data_dir, ui_real_data_enabled=True))

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(local, base_url="http://127.0.0.1:8000")


def _session(api):
    response = api.post("/api/uploads", json={})
    assert response.status_code == 200
    return response.json()["session_id"]


def _upload(api, session_id, path, *, declared=None):
    content = path.read_bytes()
    headers = {"content-type": "application/octet-stream"}
    if declared is not None:
        headers["content-length"] = str(declared)
    return api.put(f"/api/uploads/{session_id}/sheet", params={"name": path.name},
        content=content, headers=headers)


def _upload_content(api, session_id, content, name="synthetic.xlsx"):
    return api.put(f"/api/uploads/{session_id}/sheet", params={"name": name},
        content=content, headers={"content-type": "application/octet-stream"})


def test_all_36_exact_headers_are_recognised():
    assert list(recognized_headers(EXPECTED_HEADERS)) == EXPECTED_HEADERS


@pytest.mark.parametrize("transform", [
    lambda value: unicodedata.normalize("NFD", value),
    lambda value: f"  {'   '.join(value.split())}  ",
    lambda value: value.swapcase(),
])
def test_all_headers_are_recognised_after_normalisation(transform):
    assert len(recognized_headers([transform(value) for value in EXPECTED_HEADERS])) == 36


@pytest.mark.parametrize("missing", ["Họ tên Anh/Chị:", "Vị trí ứng tuyển thuộc Khối:"])
def test_missing_required_header_is_coded_and_names_only_header(missing):
    headers = [header for header in EXPECTED_HEADERS if header != missing]
    with pytest.raises(FormMappingError) as caught:
        map_form_rows(headers, [["SECRET-CELL"] * len(headers)])
    assert caught.value.code == "missing_required_header"
    assert str(caught.value) == missing and "SECRET-CELL" not in str(caught.value)


def test_candidate_record_keeps_sensitive_answers_only_in_profile_mapping():
    names = {field.name for field in fields(CandidateRecord)}
    assert not {"licence_number", "email", "phone", "address", "birth_date",
        "identity_number", "current_income", "desired_income", "employee_info"} & names
    assert len(SENSITIVE_HEADERS) == 10
    assert len(names) == 26
    assert names - {"candidate_code", "full_name", "hospital", "block", "position",
        "department", "licence_present", "experience_years", "highest_degree",
        "practising_certificate", "consent"} == {"cv_evaluation", "interview_result",
        "submitted_date", "experience_summary", "school", "major", "channel",
        "work_type", "available_from", "gender", "area", "distance_km", "form_answers", "job_title", "identity_position"}


@pytest.mark.parametrize(("header", "attribute"), [
    ("Đánh giá CV", "cv_evaluation"),
    ("Kết quả phỏng vấn", "interview_result"),
])
def test_approved_evaluations_are_stripped_nfc_control_free_and_capped(header, attribute):
    raw = " \x00" + unicodedata.normalize("NFD", "Đạt") + "\n" + "x" * 80 + " "
    record = map_form_rows(EXPECTED_HEADERS, [_row(**{
        "Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        header: raw,
    })])[0]
    value = getattr(record, attribute)
    assert value.startswith("Đạt") and len(value) == 60
    assert unicodedata.is_normalized("NFC", value)
    assert not any(unicodedata.category(char).startswith("C") for char in value)


@pytest.mark.parametrize(("header", "attribute", "raw", "expected"), [
    ("Đánh giá CV", "cv_evaluation", " A\x00\u0301 ", "Á"),
    ("Kết quả phỏng vấn", "interview_result", " u\n\u0308 ", "ü"),
])
def test_control_removal_cannot_leave_new_composable_sequence(header, attribute, raw, expected):
    record = map_form_rows(EXPECTED_HEADERS, [_row(**{
        "Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        header: raw,
    })])[0]
    value = getattr(record, attribute)
    assert value == expected and unicodedata.is_normalized("NFC", value)


def test_approved_evaluations_are_empty_when_columns_are_absent():
    headers = [header for header in EXPECTED_HEADERS
        if header not in {"Đánh giá CV", "Kết quả phỏng vấn"}]
    values = {"Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ"}
    record = map_form_rows(headers, [[values.get(header, "") for header in headers]])[0]
    assert (record.cv_evaluation, record.interview_result) == ("", "")


def test_approved_evaluations_do_not_reach_mapping_errors_or_logs(caplog):
    secret = "SYNTHETIC-EVALUATION-SECRET"
    headers = [header for header in EXPECTED_HEADERS if header != "Họ tên Anh/Chị:"]
    row = [secret if header in {"Đánh giá CV", "Kết quả phỏng vấn"} else "" for header in headers]
    with pytest.raises(FormMappingError):
        map_form_rows(headers, [row])
    assert secret not in caplog.text


def test_sensitive_values_are_profile_answers_and_licence_becomes_presence():
    sensitive = {header: f"SECRET-{number}" for number, header in enumerate(SENSITIVE_HEADERS)}
    values = {**sensitive, "Họ tên Anh/Chị:": "Synthetic Person",
        "Vị trí ứng tuyển thuộc Khối:": "Chuyên môn"}
    record = map_form_rows(EXPECTED_HEADERS, [_row(**values)])[0]
    assert record.licence_present is True
    assert record.form_answers | sensitive == record.form_answers
    assert all(record.form_answers[header] == value for header, value in sensitive.items())


@pytest.mark.parametrize(("raw", "expected"), [
    ("12", 12), (" 0 ", 0), ("mười", None), ("12.5", None), ("", None),
])
def test_experience_years_are_integer_or_none(raw, expected):
    record = map_form_rows(EXPECTED_HEADERS, [_row(**{
        "Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:": raw,
    })])[0]
    assert record.experience_years == expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("Có", True), ("ĐÃ CÓ", True), ("Không", False), ("Chưa", False), ("khác", None),
])
def test_certificate_and_consent_are_tristate(raw, expected):
    record = map_form_rows(EXPECTED_HEADERS, [_row(**{
        "Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Anh/Chị đã có Chứng chỉ hành nghề chưa?": raw,
        "BẢO VỆ DỮ LIỆU CÁ NHÂN": raw,
    })])[0]
    assert (record.practising_certificate, record.consent) == (expected, expected)


@pytest.mark.parametrize(("block", "position", "department", "title"), [
    ("Chuyên môn", "Bác sĩ synthetic", "Khoa synthetic", "Bác sĩ synthetic"),
    # Support rows group by department; the free-text title stays on the applicant.
    ("Hỗ trợ", "Phòng synthetic", "Phòng synthetic", "Điều phối synthetic"),
])
def test_position_and_department_resolve_by_block(block, position, department, title):
    values = {"Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": block,
        "(Khối Chuyên môn) Vị trí ứng tuyển:": "Bác sĩ synthetic",
        "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa synthetic",
        "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": "Điều phối synthetic",
        "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:": "Phòng synthetic"}
    record = map_form_rows(EXPECTED_HEADERS, [_row(**values)])[0]
    assert (record.position, record.department, record.job_title) == (position, department, title)


def test_codes_follow_import_order_and_ignore_primary_column():
    rows = [_row(**{"Primary Column": "SOURCE-999", "Họ tên Anh/Chị:": "Synthetic",
        "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ"}) for _ in range(3)]
    assert [item.candidate_code for item in map_form_rows(EXPECTED_HEADERS, rows)] == [
        "UV-00001", "UV-00002", "UV-00003"]


def test_form_detection_requires_high_confidence_match():
    assert looks_like_form(EXPECTED_HEADERS)
    assert FORM_MATCH_MIN_HEADERS == 35


@pytest.mark.parametrize("headers", [
    ["Ngày nộp CV", "Đánh giá CV"],
    EXPECTED_HEADERS[:12],
    EXPECTED_HEADERS[:34],
])
def test_near_miss_header_sets_remain_non_form(headers):
    assert not looks_like_form(headers)


@pytest.mark.parametrize("header_count", [2, 12, 34])
def test_near_miss_uploads_keep_existing_file_behaviour(tmp_path, header_count):
    workbook = tmp_path / f"near-miss-{header_count}.xlsx"
    _xlsx(workbook, [EXPECTED_HEADERS[:header_count], ["synthetic"] * header_count])
    data_dir = tmp_path / "data"; api = _client(data_dir); session_id = _session(api)
    response = _upload(api, session_id, workbook)
    assert response.status_code == 200 and response.json()["kind"] == "sheet"
    session = data_dir / "uploads" / session_id
    assert len(list((session / "sheet").iterdir())) == 1
    assert "candidate_records" not in json.loads((session / "meta.json").read_text())


def test_one_missing_header_reaches_form_validation_boundary():
    headers = EXPECTED_HEADERS[:-1]
    assert looks_like_form(headers)
    assert len(recognized_headers(headers)) == FORM_MATCH_MIN_HEADERS


def test_serialise_records_uses_dataclass_fields_only():
    record = map_form_rows(EXPECTED_HEADERS, [_row(**{
        "Họ tên Anh/Chị:": "Synthetic", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ"})])[0]
    assert set(serialize_records([record])[0]) == {field.name for field in fields(CandidateRecord)}


@pytest.mark.parametrize("count", [30, 3000])
def test_synthetic_form_upload_stores_only_records(tmp_path, count):
    workbook = generate_vinmec_form(tmp_path / f"form-{count}.xlsx", row_count=count)
    data_dir = tmp_path / "data"
    api = _client(data_dir); session_id = _session(api)
    response = _upload(api, session_id, workbook)
    assert response.status_code == 200
    assert response.json() == {"kind": "form", "record_count": count}
    session = data_dir / "uploads" / session_id
    meta = json.loads((session / "meta.json").read_text(encoding="utf-8"))
    assert len(store_module.UploadStore(data_dir).get_session(
        session_id, touch=False)[1]["candidate_records"]) == count
    assert meta["records_file"].startswith("records-")
    assert meta["files"] == {} and list((session / "sheet").iterdir()) == []


def test_sensitive_values_are_session_only_and_absent_from_upload_api(tmp_path):
    workbook = generate_vinmec_form(tmp_path / "form.xlsx", row_count=3)
    data_dir = tmp_path / "data"; api = _client(data_dir); session_id = _session(api)
    assert _upload(api, session_id, workbook).status_code == 200
    response = api.get(f"/api/uploads/{session_id}")
    assert response.status_code == 200 and len(response.json()["candidates"]) == 3
    stored = b"".join(path.read_bytes() for path in data_dir.rglob("*") if path.is_file())
    for marker in (b"@example.invalid", b"SYN-", b"0000000001", b"CBNV"):
        assert marker in stored and marker not in response.content


def test_missing_header_upload_returns_code_only_and_logs_no_values(tmp_path, caplog):
    headers = [header for header in EXPECTED_HEADERS if header != "Họ tên Anh/Chị:"]
    secret = "SECRET-CELL-VALUE"
    workbook = tmp_path / "missing.xlsx"
    _xlsx(workbook, [headers, [secret] * len(headers)])
    api = _client(tmp_path / "data"); session_id = _session(api)
    response = _upload(api, session_id, workbook)
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "missing_required_header"}}
    assert secret not in caplog.text
    assert not any(path.is_file() and secret.encode() in path.read_bytes()
        for path in (tmp_path / "data").rglob("*"))


def test_mapping_exception_leaves_no_raw_workbook_or_sensitive_value(tmp_path, monkeypatch):
    source = generate_vinmec_form(tmp_path / "source.xlsx", row_count=1)
    content = source.read_bytes(); source.unlink()
    data_dir = tmp_path / "data"; api = _client(data_dir); session_id = _session(api)

    def fail_mapping(*args, **kwargs):
        raise RuntimeError("synthetic mapping interruption")

    monkeypatch.setattr(store_module, "map_form_rows", fail_mapping)
    with pytest.raises(RuntimeError, match="synthetic mapping interruption"):
        _upload_content(api, session_id, content)
    files = [path for path in tmp_path.rglob("*") if path.is_file()]
    assert not any(path.suffix == ".xlsx" for path in files)
    assert not any(marker in path.read_bytes() for path in files
        for marker in (b"@example.invalid", b"SYN-", b"CBNV"))


def test_oversized_sheet_uses_existing_vietnamese_error(tmp_path):
    api = _client(tmp_path / "data"); session_id = _session(api)
    content = b"PK\x03\x04" + b"x" * store_module.SHEET_MAX_BYTES
    response = _upload_content(api, session_id, content)
    assert store_module.SHEET_MAX_BYTES == 10 * 1024 * 1024
    assert len(content) > store_module.SHEET_MAX_BYTES
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "upload_too_large"
    assert "Tệp tải lên vượt giới hạn" in response.json()["error"]["message"]


def test_non_form_upload_keeps_existing_file_behaviour(tmp_path):
    root = tmp_path / "synthetic"; manifest = json.loads(generate(root).read_text())
    workbook = root / manifest["workbook"]
    data_dir = tmp_path / "data"; api = _client(data_dir); session_id = _session(api)
    response = _upload(api, session_id, workbook)
    assert response.status_code == 200 and response.json()["kind"] == "sheet"
    session = data_dir / "uploads" / session_id
    assert len(list((session / "sheet").iterdir())) == 1
    assert "candidate_records" not in json.loads((session / "meta.json").read_text())


def test_header_normalisation_is_nfc_trimmed_collapsed_and_casefolded():
    assert normalize_header("  HỌ   TÊN  ") == normalize_header("HỌ TÊN")
