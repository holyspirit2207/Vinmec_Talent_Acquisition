from pathlib import Path
import json
import subprocess

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.main import create_app
from app.upload.store import ATTACHMENT_MAX_BYTES, UploadStore
from app.web.candidates_api import pdf_page_count


DETAIL_KEYS = {"code", "name", "khoi", "position", "job_title", "department", "years_experience", "actual_experience",
    "highest_degree", "specialty", "practising_certificate", "licence_present",
    "licence_issue_date", "cme_cne", "availability", "submitted_date",
    "experience_summary", "previously_applied", "channel", "doc_status",
    "hospital", "school", "major", "work_type", "form_answers",
    "cv_evaluation", "evaluation_source", "interview_result", "files", "experience", "checklist", "requirements",
    "fit", "ai_fit", "ai_result"}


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
    assert body["evaluation_source"] == "sheet"
    assert body["cv_evaluation"] == "Đạt" and body["interview_result"] == "Mời phỏng vấn"
    assert body["ai_fit"] is None and body["ai_result"] is None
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
    "Chưa đồng bộ lên Smartsheet",
    'byId("hr-evaluation-storage-note").hidden = demoMode', "#page=${pdfPage}&zoom=${pdfZoom}",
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
    assert "AI hỗ trợ · Chưa bật" in html + script
    assert 'setAttribute("aria-disabled", "true")' in script


def run_pdf_controls(page_count, actions):
    script = (Path(__file__).parents[1] / "app" / "web" / "static" / "app.js").read_text()
    update = script[script.index("function updatePdf("):script.index("function showDocument(")]
    listeners = script[script.index("const pdfControls ="):script.index(
        'window.addEventListener("hashchange"')]
    harness = r'''
const elements = {
  "document-download": {href: "/file?mode=download"},
  "page-status": {textContent: ""}, "zoom-status": {textContent: ""}
};
let replacements = 0;
elements["pdf-frame"] = {
  src: "", cloneNode() { return {...this}; },
  replaceWith(next) { elements["pdf-frame"] = next; replacements += 1; }
};
const byId = (id) => elements[id];
const controls = Array.from({length: 5}, () => ({
  addEventListener(_name, handler) { this.handler = handler; }, click() { this.handler(); }
}));
elements["pdf-toolbar"] = {querySelectorAll() { return controls; }};
let activeFile = {extension: ".pdf", page_count: PAGE_COUNT};
let pdfPage = 1;
let pdfZoom = 100;
'''.replace("PAGE_COUNT", json.dumps(page_count))
    cases = "\n".join(f"controls[{index}].click();" for index in actions)
    report = r'''
process.stdout.write(JSON.stringify({page: pdfPage, zoom: pdfZoom,
  pageStatus: elements["page-status"].textContent,
  zoomStatus: elements["zoom-status"].textContent,
  src: elements["pdf-frame"].src, replacements}));
'''
    result = subprocess.run(["node", "-e", harness + update + listeners + cases + report],
        text=True, capture_output=True, check=True)
    return json.loads(result.stdout)


def test_pdf_controls_reload_viewer_and_keep_toolbar_fragment_in_sync():
    states = [run_pdf_controls(2, actions) for actions in ([1], [1, 0], [3, 3], [2], [4])]
    assert states[0] == {"page": 2, "zoom": 100, "pageStatus": "2 / 2",
        "zoomStatus": "100%", "src": "/file?mode=preview#page=2&zoom=100", "replacements": 1}
    assert states[1]["pageStatus"] == "1 / 2" and "#page=1&zoom=100" in states[1]["src"]
    assert states[2]["zoomStatus"] == "120%" and states[2]["src"].endswith("zoom=120")
    assert states[3]["zoomStatus"] == "90%" and states[3]["src"].endswith("zoom=90")
    assert states[4]["zoomStatus"] == "Vừa khung" and states[4]["src"].endswith("zoom=page-width")
    assert [state["replacements"] for state in states] == [1, 2, 2, 1, 1]


def test_pdf_controls_bound_known_unknown_pages_and_zoom():
    upper = run_pdf_controls(2, [1, 1] + [3] * 11)
    lower = run_pdf_controls(None, [0] + [2] * 6)
    assert (upper["page"], upper["zoom"], upper["pageStatus"]) == (2, 200, "2 / 2")
    assert upper["src"].endswith("#page=2&zoom=200") and upper["replacements"] == 13
    assert (lower["page"], lower["zoom"], lower["pageStatus"]) == (1, 50, "1 / ?")
    assert lower["src"].endswith("#page=1&zoom=50") and lower["replacements"] == 7
