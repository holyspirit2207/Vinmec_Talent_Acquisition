"""Large-list regressions for bounded rules and AI batch work."""

import os

import app.web.ai as ai_web
from app.ai.batch import BatchManager
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadStore
from fastapi.testclient import TestClient
import pytest
from tests.test_ai_routes import FakeClient, analyze_body, api as ai_api


class Budget:
    ready = True


@pytest.fixture
def database_url():
    value = os.environ.get("TEST_DATABASE_URL")
    if value:
        return value
    if os.environ.get("REQUIRE_TEST_DATABASE") == "1":
        pytest.fail("TEST_DATABASE_URL is required")
    pytest.skip("TEST_DATABASE_URL is not configured")


def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data", ai_enabled=True),
        ai_client=lambda _prompt: "{}", ai_budget=Budget())

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def large_session(tmp_path, size=14_000):
    store = UploadStore(tmp_path / "data")
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"candidate_code": f"UV-{index:05d}",
        "position": "Điều dưỡng" if index % 3 else "Bác sĩ"}
        for index in range(1, size + 1)]
    store._write_meta(session, meta)
    return store, session_id


def test_position_counts_are_exact_for_14000_without_candidate_pages(tmp_path):
    api = client(tmp_path)
    store, session_id = large_session(tmp_path)
    response = api.get("/api/candidates/position-counts",
        params={"session_id": session_id})
    assert response.status_code == 200, response.json()
    assert response.json() == {"counts": {"Điều dưỡng": 9334, "Bác sĩ": 4666}}
    assert store.ai_candidate_codes(session_id)[0] == "UV-00001"


def test_unsigned_14000_preview_reads_once_and_never_prepares(tmp_path, monkeypatch):
    api = client(tmp_path)
    _store, session_id = large_session(tmp_path)
    reads = {"count": 0}
    original = UploadStore.get_session

    def counted(self, *args, **kwargs):
        reads["count"] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(UploadStore, "get_session", counted)
    monkeypatch.setattr(ai_web, "prepare_dossier",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("prepared")))
    result = api.post("/api/ui/ai/batch/preview",
        json={"session_id": session_id}).json()
    assert "eligible" in result, result
    assert result["eligible"] == 14_000 and result["reason"] == "synthetic_only"
    assert result["sendable"] is False and reads["count"] == 1


def test_unsigned_14000_start_reads_once_and_completes_without_preparation(
        tmp_path, monkeypatch):
    api = client(tmp_path)
    _store, session_id = large_session(tmp_path)
    reads = {"count": 0}
    original = UploadStore.get_session

    def counted(self, *args, **kwargs):
        reads["count"] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(UploadStore, "get_session", counted)
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=lambda _seconds: None))
    monkeypatch.setattr(ai_web, "_analyze_candidate",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("prepared")))
    result = api.post("/api/ui/ai/batch",
        json={"session_id": session_id, "confirmed": True}).json()
    assert "total" in result, result
    assert result["total"] == result["done"] == result["failed"] == 14_000
    assert result["running"] is False and reads["count"] == 1
    assert set(item["reason"] for item in result["statuses"].values()) == {"synthetic_only"}


def test_verified_preview_matches_single_preview_and_skips_without_rereads(
        tmp_path, monkeypatch):
    client_value, _budget = ai_api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path, candidate_id="UV-00002")
    store = UploadStore(tmp_path / "data")
    session, meta = store.get_session(body["upload_id"], touch=False)
    meta["candidate_records"].insert(0, {"candidate_code": "UV-00001", "position": ""})
    meta["ai_results"] = {"UV-00001": {"summary": "saved"}}
    store._write_meta(session, meta)
    expected = client_value.post("/api/ui/ai/preview", json={
        "upload_id": body["upload_id"], "candidate_id": "UV-00002"}).json()
    reads = {"count": 0}
    original = UploadStore.get_session

    def counted(self, *args, **kwargs):
        reads["count"] += 1
        return original(self, *args, **kwargs)

    monkeypatch.setattr(UploadStore, "get_session", counted)
    actual = client_value.post("/api/ui/ai/batch/preview",
        json={"session_id": body["upload_id"]}).json()
    for key in ("counts", "sample", "text", "sendable", "reason"):
        assert actual[key] == expected[key]
    assert actual["pending"] == 1 and actual["analysed"] == 1
    assert reads["count"] == 1


def test_modified_cv_is_still_refused_individually_in_verified_batch(tmp_path):
    client_value, _budget = ai_api(tmp_path, fake=FakeClient())
    body = analyze_body(tmp_path)
    store = UploadStore(tmp_path / "data")
    _sheet, cv, _record = store.ai_sources(body["upload_id"], body["candidate_id"])
    cv.write_bytes(cv.read_bytes()[:-1] + b"x")
    result = client_value.post("/api/ui/ai/batch/preview",
        json={"session_id": body["upload_id"]}).json()
    assert result["sendable"] is False
    assert result["reason"] == "synthetic_only"


def test_saved_database_upload_uses_the_same_batch_snapshot(tmp_path, database_url):
    from app.db import DatabaseStorage
    from tests.test_database import _client, _settings, _upload

    data = tmp_path / "data"
    settings = _settings(data, database_url)
    session_id = _upload(_client(settings), data, signed=True)
    store = DatabaseStorage(settings).uploads
    _session, meta = store.get_session(session_id, touch=False)
    assert meta["database_saved"] is True
    sheet, sources, pending = store.ai_batch_sources(session_id)
    assert sheet is not None and sheet.name.endswith(".xlsx")
    assert tuple(sources) == pending == ("UV-00001",)
