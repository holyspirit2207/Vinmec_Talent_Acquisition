import json

from fastapi.testclient import TestClient
import pytest

from app.config import Settings
from app.demo_data.generator import REPOSITORY_ROOT, generate_form_demo
from app.filesource import read_xlsx
from app.main import create_app
from app.upload.completeness import DOCUMENT_TYPES, load_rules, type_documents
from app.upload.form_mapping import FORM_HEADERS, SENSITIVE_HEADERS, looks_like_form, map_form_rows


def _row(**values):
    return [values.get(header, "") for header in FORM_HEADERS]


def _client(data_dir):
    app = create_app(Settings(data_dir=data_dir, ui_real_data_enabled=True))
    async def local(scope, receive, send):
        if scope["type"] == "http": scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000")


@pytest.mark.parametrize(("raw", "expected"), [
    ("2026-11-12", "2026-11-12"), ("12/11/2026", "2026-11-12"),
    ("46338", "2026-11-12"), ("not-a-date", ""), ("31/02/2026", ""),
])
def test_submitted_date_normalisation(raw, expected):
    record = map_form_rows(list(FORM_HEADERS), [_row(**{
        "Họ tên Anh/Chị:": "GIA ứng viên", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Ngày nộp CV": raw})])[0]
    assert record.submitted_date == expected


def test_experience_summary_is_carried_unchanged():
    summary = "  Jan 2020 - Dec 2024  "
    record = map_form_rows(list(FORM_HEADERS), [_row(**{
        "Họ tên Anh/Chị:": "GIA ứng viên", "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Tóm tắt về kinh nghiệm của Anh/Chị:": summary})])[0]
    assert record.experience_summary == summary


def test_generated_pack_layout_types_and_rules(tmp_path):
    root = tmp_path / "form-demo"; workbook = generate_form_demo(root, seed=7)
    headers, rows = read_xlsx(workbook)
    assert looks_like_form(headers) and len(rows) == 5
    assert {path.name for path in root.iterdir() if path.is_dir()} == {
        *(f"UV-{number:05d}" for number in range(1, 6)), "GIA-KHONG-KHOP"}
    filenames = [path.name for path in root.glob("UV-*/*")]
    assert DOCUMENT_TYPES <= set(type_documents(filenames))
    rules = load_rules(root)
    assert set(rules["positions"]) == {"Điều dưỡng", "Bác sĩ"}
    assert rules["aliases"] == {"y ta": "Điều dưỡng"}
    assert all("GIA-" in path.name for path in root.glob("UV-*/*"))


def test_generated_pack_is_deterministic(tmp_path):
    first, second = tmp_path / "one", tmp_path / "two"
    generate_form_demo(first, 9); generate_form_demo(second, 9)
    def snapshot(root):
        return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}
    assert snapshot(first) == snapshot(second)


def test_form_demo_refuses_repository_output():
    with pytest.raises(ValueError, match="ngoài repository"):
        generate_form_demo(REPOSITORY_ROOT / "GIA-refused")


def test_real_upload_routes_cover_every_demo_case(tmp_path):
    pack = tmp_path / "pack"; workbook = generate_form_demo(pack)
    api = _client(tmp_path / "data"); session = api.post("/api/uploads", json={}).json()["session_id"]
    response = api.put(f"/api/uploads/{session}/sheet", params={"name": workbook.name},
        content=workbook.read_bytes(), headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200 and response.json() == {"kind": "form", "record_count": 5}
    for path in sorted(pack.glob("*/*")):
        response = api.put(f"/api/uploads/{session}/attachments",
            params={"name": f"{path.parent.name}/{path.name}"}, content=path.read_bytes(),
            headers={"content-type": "application/octet-stream"})
        assert response.status_code == 200
    rules = json.loads((pack / "completeness_rules.json").read_text(encoding="utf-8"))
    assert api.put("/api/rules", json=rules).status_code == 200
    listing = api.get("/api/candidates", params={"session_id": session}).json()
    assert listing["total"] == 5
    assert listing["counts"] == {"all": 5, "du_ho_so": 4, "can_bo_sung": 1}
    expected = {"UV-00001": (2, 2, [], ["matches", "meets_minimum"]),
        "UV-00002": (1, 2, ["degree"], ["matches", "meets_minimum"]),
        "UV-00003": (3, 3, [], ["differs_over", "meets_minimum"]),
        "UV-00004": (3, 3, [], ["unparsed_segments"]),
        "UV-00005": (2, 2, [], ["matches", "below_minimum"])}
    for item in listing["items"]:
        done, total, needs, statuses = expected[item["code"]]
        assert (item["doc_done"], item["doc_total"], item["needs"]) == (done, total, needs)
        detail = api.get(f"/api/candidates/{item['code']}", params={"session_id": session}).json()
        assert len(detail["checklist"]) == (3 if item["position"] in {"Điều dưỡng", "Y tá"} else 4)
        assert detail["experience"]["status"] == statuses
    upload = api.get(f"/api/uploads/{session}").json()
    assert sum(item["candidate_folder"] == "GIA-KHONG-KHOP"
        for item in upload["unmatched_attachments"]) == 1


def test_sensitive_headers_constant_is_unchanged():
    assert len(SENSITIVE_HEADERS) == 10
    assert "Ngày nộp CV" not in SENSITIVE_HEADERS
    assert "Tóm tắt về kinh nghiệm của Anh/Chị:" not in SENSITIVE_HEADERS
