from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.store import ATTACHMENT_MAX_BYTES, UploadStore
from app.web.candidates_api import pdf_page_count


DETAIL_KEYS = {"code", "name", "khoi", "position", "department", "years_experience",
    "highest_degree", "specialty", "practising_certificate", "licence_present",
    "licence_issue_date", "cme_cne", "availability", "submitted_date",
    "experience_summary", "previously_applied", "channel", "doc_status",
    "cv_evaluation", "interview_result", "files"}


def client(tmp_path, *, evaluation="Đạt", interview="Mời phỏng vấn", files=()):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    record = {"candidate_code": "UV-00001", "full_name": "Ứng Viên Tổng Hợp",
        "hospital": "Synthetic", "block": "Chuyên môn", "position": "Bác sĩ",
        "department": "Khoa Tổng hợp", "licence_present": True, "experience_years": 7,
        "highest_degree": "Sau đại học", "specialty": "Nội khoa",
        "practising_certificate": True, "licence_issue_date": "2024-01-02",
        "cme_cne": "CME tổng hợp", "availability": "Ngay", "submitted_date": "2026-01-03",
        "experience_summary": "Kinh nghiệm tổng hợp", "previously_applied": "Chưa",
        "channel": "Trang tuyển dụng", "consent": True,
        "cv_evaluation": evaluation, "interview_result": interview}
    meta["candidate_records"] = [record]
    meta["files"] = {}
    for number, (name, extension, content) in enumerate(files, 1):
        file_id = f"{number:032x}"
        item = {"file_id": file_id, "kind": "attachment", "state": "ready",
            "display_name": name, "extension": extension, "candidate_folder": "UV-00001",
            "size": len(content)}
        meta["files"][file_id] = item
        (session / "attachments" / f"{file_id}{extension}").write_bytes(content)
    store._write_meta(session, meta)

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), session_id, data


@pytest.mark.parametrize(("content", "expected"), [
    (b"%PDF-1.4 /Type /Page /Type /Pages /Type/Page", 2),
    (b"%PDF-1.4 malformed synthetic", None),
    (b"not a pdf /Type /Page", None),
    (b"%PDF-1.4" + b"x" * ATTACHMENT_MAX_BYTES, None),
], ids=["two-pages", "malformed", "not-pdf", "over-cap"])
def test_page_count_is_bounded_and_best_effort(content, expected):
    assert pdf_page_count(content) == expected


def test_detail_has_exact_allowlist_and_raw_values(tmp_path):
    api, session, _data = client(tmp_path)
    response = api.get("/api/candidates/UV-00001", params={"session_id": session})
    assert response.status_code == 200
    body = response.json()
    assert set(body) == DETAIL_KEYS
    assert body["cv_evaluation"] == "Đạt" and body["interview_result"] == "Mời phỏng vấn"
    assert "email" not in response.text and "phone" not in response.text


@pytest.mark.parametrize(("evaluation", "interview"), [("", ""), ("Giữ nguyên", "Kết quả gốc")])
def test_evaluation_is_exact_or_null(tmp_path, evaluation, interview):
    api, session, _data = client(tmp_path, evaluation=evaluation, interview=interview)
    body = api.get("/api/candidates/UV-00001", params={"session_id": session}).json()
    assert body["cv_evaluation"] == (evaluation or None)
    assert body["interview_result"] == (interview or None)


def test_files_reuse_typing_and_unmatched_bucket(tmp_path):
    pdf = b"%PDF-1.4 /Type /Page /Type /Page"
    api, session, _data = client(tmp_path, files=[("CV synthetic.pdf", ".pdf", pdf),
        ("ghi-chu.docx", ".docx", b"synthetic")])
    files = api.get("/api/candidates/UV-00001", params={"session_id": session}).json()["files"]
    assert [item["bucket"] for item in files] == ["cv", "unmatched"]
    assert files[0]["page_count"] == 2 and files[1]["page_count"] is None
    assert set(files[0]) == {"file_id", "display_name", "extension", "bucket", "page_count"}


def test_unknown_candidate_is_coded_404(tmp_path):
    api, session, _data = client(tmp_path)
    response = api.get("/api/candidates/UNKNOWN", params={"session_id": session})
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "candidate_not_found"}}


@pytest.mark.parametrize("method", ["post", "put", "patch"])
def test_detail_is_get_only(tmp_path, method):
    api, session, _data = client(tmp_path)
    response = getattr(api, method)("/api/candidates/UV-00001", params={"session_id": session})
    assert response.status_code == 405


def test_detail_view_writes_nothing(tmp_path):
    api, session, data = client(tmp_path, files=[("CV.pdf", ".pdf", b"%PDF-1.4 /Type/Page")])
    before = {path.relative_to(data): path.read_bytes() for path in data.rglob("*") if path.is_file()}
    assert api.get("/api/candidates/UV-00001", params={"session_id": session}).status_code == 200
    after = {path.relative_to(data): path.read_bytes() for path in data.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.parametrize("needle", [
    'id="detail-view"', 'role="tablist" aria-label="Loại tài liệu"',
    '["Trang trước", "‹"]', 'setAttribute("aria-live", "polite")',
    "Nguồn: Smartsheet · chỉ đọc", "#page=${pdfPage}&zoom=${pdfZoom}",
])
def test_detail_ui_contains_approved_accessible_controls(needle):
    static = Path(__file__).parents[1] / "app" / "web" / "static"
    content = (static / "index.html").read_text() + (static / "app.js").read_text()
    assert needle in content


def test_detail_ui_has_no_evaluation_writes_or_ai_implementation():
    static = Path(__file__).parents[1] / "app" / "web" / "static"
    html = (static / "index.html").read_text()
    assert "Lưu đánh giá" not in html and "<form" not in html
    script = (static / "app.js").read_text()
    assert "AI hỗ trợ · Chưa bật" in script and 'setAttribute("aria-disabled", "true")' in script
