"""End-to-end regressions for server-resolved synthetic AI dossiers."""

import base64
import sqlite3

import pytest

from app.upload.store import UploadStore
from tests.redteam_corpus import docx, signed
from tests.test_ai_routes import FakeClient, TEST_KEY, analyze_body, api
from app.ai.budget import STATE_FILENAME


def preview(client, body):
    return client.post("/api/ui/ai/preview", json={
        "upload_id": body["upload_id"], "candidate_id": body["candidate_id"]})


def sent_text(fake):
    encoded = fake.calls[-1]["messages"][1]["content"].splitlines()[2]
    return base64.b64decode(encoded).decode()


def source_paths(tmp_path, body):
    store = UploadStore(tmp_path / "data")
    sheet, cv, _record = store.ai_sources(body["upload_id"], body["candidate_id"])
    return sheet, cv


def test_whitelist_and_cv_are_rebuilt_and_excluded_values_never_reach_client(tmp_path):
    fake = FakeClient()
    client, _ = api(tmp_path, fake=fake)
    body = analyze_body(tmp_path, summary="Kinh nghiệm giả", cv_text=(
        "CV invented skill; Nguyễn Giả Lập; invented.person@example.test; 0901234567; "
        "012345678901"))
    shown = preview(client, body).json()
    assert shown["sendable"] is True and "BIỂU MẪU" in shown["text"] and "CV" in shown["text"]
    assert "Kinh nghiệm giả" in shown["text"] and "Vinmec Synthetic" in shown["text"]
    assert client.post("/api/ui/ai/analyze", json=body).json()["status"] == "ok"
    sent = sent_text(fake)
    assert sent == shown["text"]
    for excluded in ("Nguyễn Giả Lập", "Nguyen Gia Lap", "invented.person@example.test",
            "0901234567", "012345678901", "0987654321", "123456789012",
            "Giới tính biểu mẫu giả", "77 triệu giả"):
        assert excluded not in sent


@pytest.mark.parametrize("kind", ["sheet", "cv"])
def test_unsigned_source_is_synthetic_only_before_client_or_budget(tmp_path, kind):
    fake = FakeClient()
    client, budget = api(tmp_path, fake=fake)
    body = analyze_body(tmp_path)
    sheet, cv = source_paths(tmp_path, body)
    target = sheet if kind == "sheet" else cv
    target.write_bytes(target.read_bytes()[:-98])
    assert preview(client, body).json() == {
        "counts": {}, "sample": [], "text": "", "sendable": False, "reason": "synthetic_only"}
    assert client.post("/api/ui/ai/analyze", json=body).json() == {
        "status": "synthetic_only", "result": None}
    assert fake.calls == []
    with sqlite3.connect(tmp_path / "data" / STATE_FILENAME) as connection:
        assert connection.execute("SELECT count(*) FROM audit").fetchone()[0] == 0


def test_artifact_path_and_text_are_rejected(tmp_path):
    client, _ = api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path)
    for field in ("artifact_path", "text"):
        response = client.post("/api/ui/ai/analyze", json={**body, field: "invented"})
        assert response.status_code == 422 and response.json() == {"error": {"code": "invalid_request"}}


def test_preview_is_byte_identical_to_analyze_input_and_result_validates(tmp_path):
    fake = FakeClient()
    client, _ = api(tmp_path, fake=fake)
    body = analyze_body(tmp_path, summary="Synthetic adjacent evidence")
    exact = preview(client, body).json()["text"]
    response = client.post("/api/ui/ai/analyze", json=body).json()
    assert response["status"] == "ok" and response["result"]["summary"] == "Synthetic skill"
    assert sent_text(fake).encode() == exact.encode()


def test_licence_date_and_derived_presence_are_sent_without_licence_number(tmp_path):
    fake = FakeClient()
    client, _ = api(tmp_path, fake=fake)
    number = "GIA-CCHN-7788"
    body = analyze_body(tmp_path, licence=number, licence_date="14/11/2026",
        block="Chuyên môn", cchn="Có")
    shown = preview(client, body).json()["text"]
    assert "Ngày cấp giấy phép hành nghề: [[DOB_" in shown
    assert "14/11/2026" not in shown
    assert shown.count("Có số giấy phép hành nghề: Có") == 1
    assert "Vị trí ứng tuyển thuộc Khối: Chuyên môn" in shown
    assert "Anh/Chị đã có Chứng chỉ hành nghề chưa? Có" in shown
    assert number not in shown
    assert client.post("/api/ui/ai/analyze", json=body).json()["status"] == "ok"
    sent = sent_text(fake)
    assert number not in sent
    assert "Vị trí ứng tuyển thuộc Khối: Chuyên môn" in sent
    assert "Anh/Chị đã có Chứng chỉ hành nghề chưa? Có" in sent


@pytest.mark.parametrize("licence", ["", "No", "nO", "Không"])
def test_blank_and_no_word_licence_derive_single_khong_line(tmp_path, licence):
    fake = FakeClient()
    client, _ = api(tmp_path, fake=fake)
    body = analyze_body(tmp_path, licence=licence)
    shown = preview(client, body).json()["text"]
    assert shown.count("Có số giấy phép hành nghề: Không") == 1
    assert "Có số giấy phép hành nghề: Có\n" not in shown
    assert client.post("/api/ui/ai/analyze", json=body).json()["status"] == "ok"
    assert sent_text(fake) == shown


def test_candidate_without_cv_is_sendable_form_only(tmp_path):
    fake = FakeClient()
    client, _ = api(tmp_path, fake=fake)
    body = analyze_body(tmp_path)
    _sheet, cv = source_paths(tmp_path, body)
    cv.unlink()
    store = UploadStore(tmp_path / "data")
    session, meta = store.get_session(body["upload_id"], touch=False)
    meta["files"].pop("2" * 32)
    store._write_meta(session, meta)
    result = preview(client, body).json()
    assert result["sendable"] is True and result["reason"] == "form_only"
    assert "Không có CV" in result["text"]


@pytest.mark.parametrize("candidate_id", ["UV-99999", "not-a-row"])
def test_unknown_candidate_identity_is_coded_404(tmp_path, candidate_id):
    client, _ = api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path)
    response = client.post("/api/ui/ai/preview", json={
        "upload_id": body["upload_id"], "candidate_id": candidate_id})
    assert response.status_code == 404 and response.json() == {"error": {"code": "candidate_not_found"}}


def test_accented_casefolded_and_folded_name_variants_are_redacted(tmp_path):
    client, _ = api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path, summary="NGUYỄN GIẢ LẬP và nguyen gia lap")
    result = preview(client, body).json()
    assert result["counts"]["name"] >= 3
    assert "NGUYỄN GIẢ LẬP" not in result["text"] and "nguyen gia lap" not in result["text"]


def test_34_column_layout_uses_normalized_headers(tmp_path):
    client, _ = api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path)
    sheet, _cv = source_paths(tmp_path, body)
    from app.upload.form_mapping import FORM_HEADERS
    from tests.test_form_import_real_shapes import _make_xlsx
    headers = [header for header in FORM_HEADERS if header not in {
        "Đánh giá CV", "Kết quả phỏng vấn"}]
    values = {"Họ tên Anh/Chị:": "Nguyễn Giả Lập",
        "Vị trí ứng tuyển thuộc Khối:": "Chuyên môn",
        "Bệnh viện mong muốn làm việc:": "Bệnh viện bố cục 34"}
    sheet.write_bytes(signed(_make_xlsx(headers, [[values.get(h, "") for h in headers]]), TEST_KEY))
    result = preview(client, body).json()
    assert result["sendable"] is True and "Bệnh viện bố cục 34" in result["text"]


def test_unknown_upload_is_coded_404(tmp_path):
    client, _ = api(tmp_path, fake=FakeClient())
    response = client.post("/api/ui/ai/preview", json={
        "upload_id": "f" * 32, "candidate_id": "UV-00001"})
    assert response.status_code == 404 and response.json()["error"]["code"] == "upload_not_found"
