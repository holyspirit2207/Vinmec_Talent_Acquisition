"""Large-list regressions for bounded rules and AI batch work."""

import asyncio
import os
import time

import app.ai.pipeline as ai_pipeline
import app.web.ai as ai_web
from app.ai.batch import BatchManager
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadError, UploadStore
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


def finished(api, job_id):
    # A wall-clock deadline, not 200 quick polls: on a busy machine the worker thread can need
    # more than one second, which made these tests fail only when other work was running.
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        result = api.get(f"/api/ui/ai/batch/{job_id}").json()
        if not result["running"]:
            return result
        time.sleep(.005)
    raise AssertionError("batch did not finish")


def two_candidates(tmp_path, fake):
    api, _budget = ai_api(tmp_path, fake=fake, cap=100_000)
    body = analyze_body(tmp_path, candidate_id="UV-00002")
    store = UploadStore(tmp_path / "data")
    session, meta = store.get_session(body["upload_id"], touch=False)
    original_cv = next(item for item in meta["files"].values()
        if item["kind"] == "attachment")
    first_cv_id = "3" * 32
    original_path = session / "attachments" / f"{original_cv['file_id']}{original_cv['extension']}"
    (session / "attachments" / f"{first_cv_id}{original_cv['extension']}").write_bytes(
        original_path.read_bytes())
    meta["files"][first_cv_id] = {**original_cv, "file_id": first_cv_id,
        "candidate_folder": "UV-00001"}
    meta["candidate_records"].insert(0, {"candidate_code": "UV-00001",
        "full_name": "Ứng viên giả lập 1", "block": "Chuyên môn", "position": ""})
    store._write_meta(session, meta)
    return api, store, body["upload_id"]


def test_position_counts_are_exact_for_14000_without_candidate_pages(tmp_path):
    api = client(tmp_path)
    store, session_id = large_session(tmp_path)
    response = api.get("/api/candidates/position-counts",
        params={"session_id": session_id})
    assert response.status_code == 200, response.json()
    assert response.json()["counts"] == {"Điều dưỡng": 9334, "Bác sĩ": 4666}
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


def test_batch_reverifies_current_sheet_and_cv_before_each_applicant(
        tmp_path, monkeypatch):
    fake = FakeClient()
    api, store, session_id = two_candidates(tmp_path, fake)
    sheet, _cv, _record = store.ai_sources(session_id, "UV-00002")
    verified = []
    original_verify = ai_pipeline.verify_synthetic_file

    def recording_verify(path, data_dir):
        verified.append(path)
        return original_verify(path, data_dir)

    def replace_sheet(_seconds):
        sheet.write_bytes(sheet.read_bytes()[:-98])

    monkeypatch.setattr(ai_pipeline, "verify_synthetic_file", recording_verify)
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=replace_sheet))
    started = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True}).json()
    result = finished(api, started["job_id"])
    assert result["statuses"]["UV-00001"] == {"status": "ok"}
    assert result["statuses"]["UV-00002"] == {
        "status": "failed", "reason": "synthetic_only"}
    assert verified.count(sheet) == 2
    assert len([path for path in verified if path != sheet]) == 1
    assert len(fake.calls) == 2


def test_batch_resolves_reassigned_current_cv_before_later_applicant(
        tmp_path, monkeypatch):
    fake = FakeClient()
    api, store, session_id = two_candidates(tmp_path, fake)
    sheet, old_cv, _record = store.ai_sources(session_id, "UV-00002")
    _sheet, current_cv, _record = store.ai_sources(session_id, "UV-00001")
    verified = []
    original_verify = ai_pipeline.verify_synthetic_file

    def recording_verify(path, data_dir):
        verified.append(path)
        return original_verify(path, data_dir)

    def reassign_cv(_seconds):
        verified.clear()
        current_cv.write_bytes(current_cv.read_bytes()[:-98])
        session, meta = store.get_session(session_id, touch=False)
        old_id = old_cv.stem
        current_id = current_cv.stem
        meta["files"][old_id]["candidate_folder"] = ""
        meta["files"][current_id]["candidate_folder"] = "UV-00002"
        store._write_meta(session, meta)

    monkeypatch.setattr(ai_pipeline, "verify_synthetic_file", recording_verify)
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=reassign_cv))
    started = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True}).json()
    result = finished(api, started["job_id"])
    assert result["statuses"]["UV-00001"] == {"status": "ok"}
    assert result["statuses"]["UV-00002"] == {
        "status": "failed", "reason": "synthetic_only"}
    assert sheet in verified and current_cv in verified and old_cv not in verified
    assert len(fake.calls) == 2


def test_batch_resolves_replaced_sheet_metadata_before_later_applicant(
        tmp_path, monkeypatch):
    fake = FakeClient()
    api, store, session_id = two_candidates(tmp_path, fake)
    old_sheet, _cv, _record = store.ai_sources(session_id, "UV-00002")
    new_sheet_id = "4" * 32
    new_sheet = old_sheet.with_name(f"{new_sheet_id}.xlsx")
    verified = []
    original_verify = ai_pipeline.verify_synthetic_file

    def recording_verify(path, data_dir):
        verified.append(path)
        return original_verify(path, data_dir)

    def replace_sheet_record(_seconds):
        verified.clear()
        unsigned = old_sheet.read_bytes()[:-98]
        new_sheet.write_bytes(unsigned)
        session, meta = store.get_session(session_id, touch=False)
        old = meta["files"].pop(old_sheet.stem)
        meta["files"][new_sheet_id] = {**old, "file_id": new_sheet_id,
            "size": len(unsigned)}
        store._write_meta(session, meta)

    monkeypatch.setattr(ai_pipeline, "verify_synthetic_file", recording_verify)
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=replace_sheet_record))
    started = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True}).json()
    result = finished(api, started["job_id"])
    assert result["statuses"]["UV-00001"] == {"status": "ok"}
    assert result["statuses"]["UV-00002"] == {
        "status": "failed", "reason": "synthetic_only"}
    assert new_sheet in verified and old_sheet not in verified
    assert len(fake.calls) == 2


def test_missing_cv_is_one_applicant_failure_and_other_applicants_continue(
        tmp_path, monkeypatch):
    fake = FakeClient()
    api, store, session_id = two_candidates(tmp_path, fake)
    _sheet, cv, _record = store.ai_sources(session_id, "UV-00002")
    cv.unlink()
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"].reverse()
    store._write_meta(session, meta)
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=lambda _seconds: None))
    response = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True})
    assert response.status_code == 200
    result = finished(api, response.json()["job_id"])
    assert result["statuses"]["UV-00002"] == {
        "status": "failed", "reason": "upload_not_found"}
    assert result["statuses"]["UV-00001"] == {"status": "ok"}
    assert len(fake.calls) == 2


def test_missing_cv_preview_preserves_request_level_file_error(tmp_path):
    api, store, session_id = two_candidates(tmp_path, FakeClient())
    _sheet, cv, _record = store.ai_sources(session_id, "UV-00002")
    cv.unlink()
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"].reverse()
    store._write_meta(session, meta)
    response = api.post("/api/ui/ai/batch/preview", json={"session_id": session_id})
    assert response.status_code == 404
    assert response.json() == {"error": {"code": "upload_not_found"}}


def test_modified_cv_batch_start_refuses_without_provider_call(tmp_path, monkeypatch):
    fake = FakeClient()
    api, _budget = ai_api(tmp_path, fake=fake)
    body = analyze_body(tmp_path)
    store = UploadStore(tmp_path / "data")
    _sheet, cv, _record = store.ai_sources(body["upload_id"], body["candidate_id"])
    cv.write_bytes(cv.read_bytes()[:-1] + b"x")
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=lambda _seconds: None))
    started = api.post("/api/ui/ai/batch", json={
        "session_id": body["upload_id"], "confirmed": True}).json()
    result = finished(api, started["job_id"])
    assert result["statuses"][body["candidate_id"]] == {
        "status": "failed", "reason": "synthetic_only"}
    assert fake.calls == []


def test_saved_database_upload_uses_the_same_batch_snapshot(tmp_path, database_url):
    from app.db import DatabaseStorage
    from tests.test_database import _client, _settings, _upload
    from tests.test_database_uploads import _chunks, _sign

    data = tmp_path / "data"
    settings = _settings(data, database_url)
    session_id = _upload(_client(settings), data, signed=True)
    store = DatabaseStorage(settings).uploads
    payload = _sign(data, b"%PDF-synthetic")
    attachment = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
        _chunks(payload), str(len(payload))))
    store.assign_attachment(session_id, attachment["file_id"], "UV-00001")
    _session, meta = store.get_session(session_id, touch=False)
    assert meta["database_saved"] is True
    sheet, sources, pending = store.ai_batch_sources(session_id)
    assert sheet is not None and sheet.name.endswith(".xlsx")
    assert tuple(sources) == pending == ("UV-00001",)
    cv, _record = sources["UV-00001"]
    cv.unlink()
    _sheet, missing_sources, _pending = store.ai_batch_sources(session_id)
    with pytest.raises(UploadError, match="upload_not_found"):
        store.validate_ai_source(missing_sources["UV-00001"][0])
