import time
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.upload.form_mapping import BLOCK, CV_EVALUATION, FORM_HEADERS, HOSPITAL, NAME, SUBMITTED_DATE
from app.upload.store import SESSION_IDLE_TTL_SECONDS, UploadStore
from app.web.evaluation_api import MAX_EVALUATION_BODY_BYTES, router
from tests.test_demo_form_pack import _client
from tests.test_form_import_real_shapes import _make_xlsx


SAVED = "Phù hợp, mời phỏng vấn"
FIRST = {NAME: "Ứng viên Mẫu A", SUBMITTED_DATE: "2026-01-02",
    HOSPITAL: "Bệnh viện Mẫu", BLOCK: "Hỗ trợ"}
SECOND = {**FIRST, NAME: "Ứng viên Mẫu B"}
LIST = "/api/candidates"
FIRST_DETAIL = f"{LIST}/UV-00001"
SECOND_DETAIL = f"{LIST}/UV-00002"
WRITE = f"{FIRST_DETAIL}/evaluation"


def _upload(api, *records):
    session_id = api.post("/api/uploads", json={}).json()["session_id"]
    workbook = _make_xlsx(list(FORM_HEADERS),
        [[record.get(header, "") for header in FORM_HEADERS] for record in records])
    response = api.put(f"/api/uploads/{session_id}/sheet", params={"name": "synthetic.xlsx"},
        content=workbook, headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200
    assert response.json()["record_count"] == len(records)
    return {"session_id": session_id}


def _detail(api, path, params):
    body = api.get(path, params=params).json()
    return body["name"], body["cv_evaluation"], body["evaluation_source"]


def test_overlay_survives_expiry_restart_and_reordered_upload(tmp_path):
    with _client(tmp_path) as api:
        params = _upload(api, FIRST, SECOND)
        assert api.get(LIST, params={**params, "cv_evaluation": "chua_danh_gia"}).json()["total"] == 2
        response = api.put(WRITE, params=params, json={"evaluation": SAVED})
        assert response.status_code == 200
        assert response.json() == {"evaluation": SAVED, "source": "saved"}
        assert _detail(api, FIRST_DETAIL, params) == (FIRST[NAME], SAVED, "saved")
        listing = api.get(LIST, params=params).json()
        assert [item["cv_evaluation"] for item in listing["items"]] == [SAVED, ""]
        assert set(listing["facets"]["cv_evaluation"]) == {SAVED, "chua_danh_gia"}
        for value, code in [(SAVED, "UV-00001"), ("da_danh_gia", "UV-00001"),
                ("chua_danh_gia", "UV-00002")]:
            filtered = api.get(LIST, params={**params, "cv_evaluation": value}).json()
            assert [item["code"] for item in filtered["items"]] == [code]
            assert filtered["total"] == filtered["counts"]["all"] == 1

        UploadStore(tmp_path).sweep_expired(now=time.time() + SESSION_IDLE_TTL_SECONDS + 10)
        assert api.get(FIRST_DETAIL, params=params).status_code == 404

    with _client(tmp_path) as api:
        params = _upload(api, SECOND, {**FIRST, CV_EVALUATION: "Giá trị trong bảng"})
        assert _detail(api, FIRST_DETAIL, params) == (SECOND[NAME], None, "sheet")
        assert _detail(api, SECOND_DETAIL, params) == (FIRST[NAME], SAVED, "saved")
        reverted = api.delete(f"{SECOND_DETAIL}/evaluation", params=params)
        assert reverted.status_code == 200
        assert reverted.json() == {"evaluation": "Giá trị trong bảng", "source": "sheet"}
        assert _detail(api, SECOND_DETAIL, params) == (FIRST[NAME], "Giá trị trong bảng", "sheet")


def test_write_errors_and_corrupt_read_fallback(tmp_path):
    with _client(tmp_path) as api:
        params = _upload(api, {**FIRST, CV_EVALUATION: "Gốc"}, {**SECOND, SUBMITTED_DATE: ""})
        for path, query, payload, status, code in [
            (WRITE, {"session_id": "f" * 32}, {"evaluation": SAVED}, 404, "upload_not_found"),
            (f"{LIST}/UNKNOWN/evaluation", params, {"evaluation": SAVED}, 404, "candidate_not_found"),
            (WRITE, params, {"evaluation": 10}, 422, "invalid_evaluation"),
            (WRITE, params, {"evaluation": " \x00 "}, 422, "invalid_evaluation"),
            (f"{SECOND_DETAIL}/evaluation", params, {"evaluation": SAVED}, 422, "identity_incomplete"),
        ]:
            response = api.put(path, params=query, json=payload)
            assert response.status_code == status
            assert response.json() == {"error": {"code": code}}
        response = api.put(WRITE, params=params, json={"evaluation": SAVED},
            headers={"Origin": "https://example.invalid"})
        assert response.status_code == 403
        assert response.json() == {"error": {"code": "forbidden_origin"}}


@pytest.mark.parametrize("body", [
    b"[" * 2000 + b"]" * 2000,
    b"null",
    b'[["evaluation", "valid text"]]',
    b'{"evaluation": "valid text", "extra": true}',
    b'{"evaluation": "first", "evaluation": "second"}',
    b'{"evaluation":',
    b"\xff",
], ids=["deep-json", "null", "array", "extra-key", "duplicate-key", "invalid-json", "invalid-encoding"])
def test_invalid_put_body_returns_stable_error(tmp_path, body):
    with _client(tmp_path) as api:
        params = _upload(api, FIRST)
        response = api.put(WRITE, params=params, content=body,
            headers={"Content-Type": "application/json"})
        assert response.status_code == 422
        assert response.json() == {"error": {"code": "invalid_evaluation"}}
        assert _detail(api, FIRST_DETAIL, params) == (FIRST[NAME], None, "sheet")


def test_put_body_size_limit_counts_actual_bytes(tmp_path):
    with _client(tmp_path) as api:
        params = _upload(api, FIRST)
        body = b'{"evaluation": "valid text"}'.ljust(MAX_EVALUATION_BODY_BYTES)
        headers = {"Content-Type": "application/json"}
        response = api.put(WRITE, params=params, content=iter((body[:20], body[20:])),
            headers=headers)
        assert response.status_code == 200
        assert response.json() == {"evaluation": "valid text", "source": "saved"}

        oversized = b'{"evaluation": "different text"}'.ljust(len(body) + 1)
        response = api.put(WRITE, params=params, content=iter((oversized[:20], oversized[20:])),
            headers=headers)
        assert response.status_code == 422
        assert response.json() == {"error": {"code": "invalid_evaluation"}}
        assert _detail(api, FIRST_DETAIL, params) == (FIRST[NAME], "valid text", "saved")


@pytest.mark.parametrize("content", [b"[" * 2000 + b"]" * 2000, b"\xff"],
    ids=["deep-json", "invalid-encoding"])
def test_corrupt_store_falls_back_and_preserves_bytes(tmp_path, content):
    with _client(tmp_path) as api:
        params = _upload(api, {**FIRST, CV_EVALUATION: "Gốc"})
        data = tmp_path / "hr-evaluations.json"
        data.write_bytes(content)
        listing = api.get(LIST, params=params)
        assert listing.status_code == 200
        assert listing.json()["items"][0]["cv_evaluation"] == "Gốc"
        assert _detail(api, FIRST_DETAIL, params) == (FIRST[NAME], "Gốc", "sheet")
        for method in ("PUT", "DELETE"):
            response = api.request(method, WRITE, params=params, json={"evaluation": SAVED})
            assert response.status_code == 409
            assert response.json() == {"error": {"code": "evaluation_store_corrupt"}}
        assert data.read_bytes() == content


@pytest.mark.parametrize("value", ["chua_danh_gia", "  CHƯA  ĐA\u0301NH GIÁ  "])
def test_reserved_evaluation_is_refused_without_changing_counts(tmp_path, value):
    with _client(tmp_path) as api:
        params = _upload(api, FIRST, SECOND)
        assert api.put(WRITE, params=params, json={"evaluation": SAVED}).status_code == 200
        before = api.get(LIST, params=params).json()
        response = api.put(WRITE, params=params, json={"evaluation": value})
        assert response.status_code == 422
        assert response.json() == {"error": {"code": "invalid_evaluation"}}
        assert api.get(LIST, params=params).json() == before
        assert _detail(api, FIRST_DETAIL, params) == (FIRST[NAME], SAVED, "saved")
        for selected in ("da_danh_gia", "chua_danh_gia"):
            body = api.get(LIST, params={**params, "cv_evaluation": selected}).json()
            assert body["total"] == body["counts"]["all"] == 1


@pytest.mark.parametrize("method", ["PUT", "DELETE"])
def test_demo_rejects_evaluation_writes(tmp_path, method):
    app = FastAPI()
    app.state.settings = SimpleNamespace(data_dir=tmp_path, demo_mode=True)
    app.include_router(router)
    response = TestClient(app).request(method, WRITE, json={"evaluation": SAVED})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "demo_read_only"}}
    assert not list(tmp_path.iterdir())
