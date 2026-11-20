import hashlib
import hmac
from pathlib import Path

from fastapi.testclient import TestClient

from app.ai.pipeline import prepare_dossier
from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX
from app.config import Settings
from app.demo_data.generator import _xlsx
from app.main import create_app
from app.upload.form_mapping import FORM_HEADERS, map_form_rows, serialize_records
from app.upload.store import UploadStore


EXCLUDED = {"Primary Column", "Đánh giá CV", "Kết quả phỏng vấn"}


def _values():
    values = {header: f"DISTINCT-{number:02d}" for number, header in enumerate(FORM_HEADERS)}
    values.update({
        "Họ tên Anh/Chị:": "Ứng viên form answers",
        "Vị trí ứng tuyển thuộc Khối:": "Chuyên môn",
        "(Khối Chuyên môn) Vị trí ứng tuyển:": "Bác sĩ form",
        "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa form",
        "Bệnh viện mong muốn làm việc:": "Bệnh viện form",
        "Tên trường học:": "Trường form",
        "Chuyên ngành đào tạo:": "Chuyên ngành form",
        "Hình thức làm việc Anh/Chị mong muốn:": "Toàn thời gian form",
        "Thời gian có thể nhận việc:": "Ngay trong tháng form",
    })
    return values


def _api(tmp_path, record):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    store = UploadStore(data)
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [record]
    store._write_meta(session, meta)
    return TestClient(app), session_id, data


def test_detail_returns_every_form_answer(tmp_path):
    values = _values()
    row = [values[header] for header in FORM_HEADERS]
    record = serialize_records(map_form_rows(list(FORM_HEADERS), [row]))[0]
    api, session, _data = _api(tmp_path, record)

    response = api.get("/api/candidates/UV-00001", params={"session_id": session})
    assert response.status_code == 200
    body = response.json()
    assert body["form_answers"] == {
        header: values[header] for header in FORM_HEADERS if header not in EXCLUDED}
    assert (body["hospital"], body["school"], body["major"], body["work_type"]) == (
        "Bệnh viện form", "Trường form", "Chuyên ngành form", "Toàn thời gian form")
    assert body["availability"] == record["available_from"] == "Ngay trong tháng form"
    for existing in ("specialty", "cme_cne", "previously_applied", "licence_issue_date"):
        assert existing in body


def _signed_workbook(path, data_dir, values):
    _xlsx(path, [list(FORM_HEADERS), [values[header] for header in FORM_HEADERS]])
    key = b"f" * 32
    data_dir.mkdir(parents=True, exist_ok=True)
    key_path = data_dir / KEY_FILENAME
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    payload = path.read_bytes()
    signature = hmac.new(key, payload, hashlib.sha256).hexdigest().encode("ascii")
    path.write_bytes(payload + MARKER_PREFIX + signature + b"\n")


def test_personal_answers_only_in_detail(tmp_path, caplog):
    values = _values()
    personal_headers = (
        "EMAIL của Anh/Chị thường sử dụng:", "Số điện thoại Anh/Chị:",
        "Địa chỉ hiện tại:", "Ngày tháng năm sinh:", "Số CMT/ CCCD:",
        "Thu nhập hiện tại của Anh/Chị? (Triệu)",
        "Thu nhập mong muốn của Anh/Chị? (Triệu)", "Số giấy phép hành nghề:",
        "Thông tin CBNV:",
    )
    secrets = [f"PROFILE-ONLY-{number}" for number in range(len(personal_headers))]
    values.update(dict(zip(personal_headers, secrets)))
    record = serialize_records(map_form_rows(list(FORM_HEADERS), [
        [values[header] for header in FORM_HEADERS]]))[0]
    api, session, data = _api(tmp_path, record)

    detail = api.get("/api/candidates/UV-00001", params={"session_id": session})
    assert all(secret in detail.text for secret in secrets)
    responses = [
        api.get("/api/candidates", params={"session_id": session}),
        api.get("/api/candidates", params={"session_id": session, "q": secrets[0]}),
        api.get("/api/candidates/UV-00001",
            params={"session_id": session, "quick_view": "true"}),
        api.get(f"/api/uploads/{session}"),
    ]
    assert all("form_answers" not in response.text for response in responses)
    assert all(secret not in response.text for response in responses for secret in secrets)

    workbook = tmp_path / "synthetic.xlsx"
    _signed_workbook(workbook, data, values)
    prepared = prepare_dossier(workbook, None, data, "UV-00001")
    assert prepared.redacted is not None
    assert all(secret not in prepared.redacted.text for secret in secrets)
    assert all(secret not in caplog.text for secret in secrets)


def test_form_answers_tab_markup_and_render():
    static = Path(__file__).parents[1] / "app" / "web" / "static"
    html = (static / "index.html").read_text()
    script = (static / "app.js").read_text()
    style = (static / "app.css").read_text()

    assert html.index('id="detail-form-tab"') < html.index('id="detail-answers-tab"') \
        < html.index('id="detail-ai-tab"')
    assert 'id="detail-answers-tab" class="tab" role="tab" tabindex="-1"' in html
    assert 'aria-controls="detail-answers-panel">Câu trả lời trong form' in html
    assert 'id="detail-answers-panel" class="detail-tab-panel" role="tabpanel"' in html
    assert 'aria-labelledby="detail-answers-tab" tabindex="0" hidden' in html
    for group in ("Thông tin cá nhân", "Ứng tuyển", "Học vấn", "Hành nghề",
            "Kinh nghiệm", "Thu nhập", "Khác"):
        assert f'["{group}",' in script
    for label in ("Giới tính", "Ngày sinh", "Số CMT/CCCD", "Email", "Số điện thoại",
            "Địa chỉ hiện tại", "Bệnh viện mong muốn", "Khối",
            "Vị trí (Khối Chuyên môn)", "Vị trí (Khối Hỗ trợ)",
            "Khoa (Khối Chuyên môn)", "Phòng ban (Khối Hỗ trợ)",
            "Hình thức làm việc", "Thời gian có thể nhận việc", "Ngày nộp CV",
            "Kênh biết tin tuyển dụng", "Đã từng ứng tuyển Vinmec", "Bằng cấp cao nhất",
            "Tên trường", "Chuyên ngành", "Chứng chỉ hành nghề", "Số giấy phép hành nghề",
            "Ngày cấp giấy phép", "Dự kiến hoàn thiện CCHN", "CME/CNE/Specialist",
            "Số năm kinh nghiệm đã khai", "Tóm tắt kinh nghiệm", "Hiện tại (triệu)",
            "Mong muốn (triệu)", "Nơi làm việc của CBNV", "Thông tin CBNV",
            "Đồng ý bảo vệ dữ liệu cá nhân"):
        assert f'"{label}"' in script
    renderer = script[script.index("function renderFormAnswers"):script.index(
        "function selectDetailSummaryTab")]
    for field in (
            '["(Khối Chuyên môn) Vị trí ứng tuyển:", "Vị trí (Khối Chuyên môn)", undefined, true]',
            '["Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:", "Vị trí (Khối Hỗ trợ)", undefined, true]',
            '["(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển", "Khoa (Khối Chuyên môn)", undefined, true]',
            '["(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:", "Phòng ban (Khối Hỗ trợ)", undefined, true]',
    ):
        assert field in script
    assert "if (omitWhenEmpty && !answers[header]) continue;" in renderer
    assert 'answers[header] || "Không trả lời"' in renderer
    assert "Object.keys(answers)" in renderer and ".textContent" not in renderer
    assert "make(\"dd\", answers[header]" in renderer and ".innerHTML" not in renderer
    assert "white-space: pre-line" in style and "overflow-wrap: anywhere" in style
    assert "Thông tin cá nhân chỉ hiển thị trong hồ sơ này; không gửi cho AI và không xuất ra danh sách." \
        in " ".join(html.split())
    assert 'querySelectorAll(\'[role="tab"]\')' in script
