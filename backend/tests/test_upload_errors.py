import random
from pathlib import Path
import zipfile

from fastapi.testclient import TestClient

from app.config import Settings
from app.demo_data.generator import generate_vinmec_form
from app.main import create_app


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


def _upload(api, session_id, content):
    return api.put(f"/api/uploads/{session_id}/sheet", params={"name": "synthetic.xlsx"},
        content=content, headers={"content-type": "application/octet-stream"})


def _padded_workbook(tmp_path, padding):
    source = generate_vinmec_form(tmp_path / "source.xlsx", row_count=2)
    target = tmp_path / "padded.xlsx"
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(
            target, "w", compression=zipfile.ZIP_DEFLATED) as rewritten:
        for info in original.infolist():
            content = original.read(info)
            if info.filename == "xl/worksheets/sheet1.xml":
                content = content.replace(b"</worksheet>", b"<!--" + padding + b"--></worksheet>")
            rewritten.writestr(info.filename, content)
    return target.read_bytes()


def _unsafe_workbook(tmp_path, *, part_name=None, workbook_xml=None):
    source = generate_vinmec_form(tmp_path / "source.xlsx", row_count=2)
    target = tmp_path / "unsafe.xlsx"
    with zipfile.ZipFile(source) as original, zipfile.ZipFile(target, "w") as rewritten:
        for info in original.infolist():
            content = original.read(info)
            if workbook_xml is not None and info.filename == "xl/workbook.xml":
                content = workbook_xml
            rewritten.writestr(info.filename, content)
        if part_name is not None:
            rewritten.writestr(part_name, "<x/>")
    return target.read_bytes()


def test_real_size_form_upload_succeeds_with_expected_count(tmp_path):
    padding = random.Random(94).randbytes(20 * 1024 * 1024).translate(
        bytes.maketrans(bytes(range(256)), (b"ACGT" * 64)))
    content = _padded_workbook(tmp_path, padding)
    api = _client(tmp_path / "data")
    response = _upload(api, _session(api), content)

    assert len(content) < 10 * 1024 * 1024
    assert response.status_code == 200
    assert response.json() == {"kind": "form", "record_count": 2}


def test_high_ratio_sheet_returns_content_free_safety_code(tmp_path):
    content = _padded_workbook(tmp_path, b"x" * (2 * 1024 * 1024))
    api = _client(tmp_path / "data")
    session_id = _session(api)
    response = _upload(api, session_id, content)

    assert response.status_code == 415
    assert response.json() == {"error": {"code": "unsafe_archive"}}
    listing = api.get(f"/api/uploads/{session_id}")
    assert listing.status_code != 422
    assert "invalid_uploaded_xlsx" not in listing.text


def test_over_limit_archive_returns_content_free_safety_code(tmp_path):
    content = _padded_workbook(tmp_path, b"x" * (65 * 1024 * 1024))
    api = _client(tmp_path / "data")
    session_id = _session(api)
    response = _upload(api, session_id, content)

    assert response.status_code == 415
    assert response.json() == {"error": {"code": "unsafe_archive"}}
    listing = api.get(f"/api/uploads/{session_id}")
    assert listing.status_code != 422
    assert "invalid_uploaded_xlsx" not in listing.text


def test_unsafe_part_name_returns_content_free_safety_code(tmp_path):
    content = _unsafe_workbook(tmp_path, part_name="../unsafe.xml")
    api = _client(tmp_path / "data")
    session_id = _session(api)

    response = _upload(api, session_id, content)

    assert response.status_code == 415
    assert response.json() == {"error": {"code": "unsafe_archive"}}
    assert "invalid_uploaded_xlsx" not in api.get(f"/api/uploads/{session_id}").text


def test_unsafe_xml_declaration_returns_content_free_safety_code(tmp_path):
    content = _unsafe_workbook(tmp_path,
        workbook_xml=b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///synthetic">]><workbook/>')
    api = _client(tmp_path / "data")
    session_id = _session(api)

    response = _upload(api, session_id, content)

    assert response.status_code == 415
    assert response.json() == {"error": {"code": "unsafe_archive"}}
    assert "invalid_uploaded_xlsx" not in api.get(f"/api/uploads/{session_id}").text


def test_upload_messages_are_specific_and_never_echo_server_text():
    script = (Path(__file__).parents[1] / "app/web/static/app.js").read_text(encoding="utf-8")
    for entry in (
        'xlsx_too_large: "Bảng tính vượt giới hạn an toàn."',
        'real_data_disabled: "Tính năng tải dữ liệu thật chưa được bật."',
        'unsafe_data_dir: "Không thể sử dụng thư mục dữ liệu đã cấu hình."',
        '"Failed to fetch": "Không kết nối được ứng dụng. Hãy kiểm tra cửa sổ đang chạy ứng dụng."',
    ):
        assert entry in script
    assert 'uploadMessages[error.message] || "Không thể hoàn thành tải lên. Vui lòng thử lại."' in script
    assert "body.error.message" not in script
