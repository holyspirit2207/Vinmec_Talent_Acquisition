"""Synthetic-only regression coverage for upload-scoped AI batches."""

import threading
import time

import pytest
from fastapi.testclient import TestClient

from app.ai.batch import BatchError, BatchManager
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadError, UploadStore


class Budget:
    ready = True


def client(tmp_path):
    settings = Settings(data_dir=tmp_path / "data", ai_enabled=True)
    app = create_app(settings, ai_client=lambda _prompt: "{}", ai_budget=Budget())
    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def wait(job):
    for _ in range(200):
        if not job.running:
            return
        time.sleep(.005)
    raise AssertionError("batch did not finish")


def session(store, codes=("UV-00001", "UV-00002", "UV-00003")):
    session_id = store.create_session()["session_id"]
    path, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"candidate_code": code} for code in codes]
    store._write_meta(path, meta)
    return session_id


def test_start_requires_confirmation_and_unsigned_candidate_is_refused(tmp_path):
    api = client(tmp_path)
    assert api.post("/api/ui/ai/batch", json={"session_id": "x", "confirmed": False}).json() == {
        "error": {"code": "confirmation_required"}}
    store = UploadStore(tmp_path / "data")
    session_id = session(store, ("UV-00001",))
    preview = api.post("/api/ui/ai/batch/preview", json={"session_id": session_id}).json()
    assert preview["eligible"] == 1
    assert preview["reason"] == "synthetic_only"
    assert preview["sendable"] is False
    started = api.post("/api/ui/ai/batch",
        json={"session_id": session_id, "confirmed": True}).json()
    for _ in range(100):
        status = api.get(f"/api/ui/ai/batch/{started['job_id']}").json()
        if not status["running"]:
            break
        time.sleep(.005)
    assert status["total"] == status["done"] == status["failed"] == 1
    assert status["statuses"]["UV-00001"] == {
        "status": "failed", "reason": "synthetic_only"}


def test_sequential_order_status_and_failure_continue(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    calls = []
    manager = BatchManager(pause=lambda _seconds: calls.append("pause"))

    def analyze(code):
        calls.append(code)
        return "connection_failed" if code == "UV-00002" else "ok"

    job = manager.start(session_id, store.ai_candidate_codes(session_id), analyze, store)
    wait(job)
    assert calls == ["UV-00001", "pause", "UV-00002", "pause", "UV-00003"]
    assert manager.view(job) == {"job_id": job.job_id, "total": 3, "done": 3, "ok": 2,
        "failed": 1, "running": False, "statuses": {
            "UV-00001": {"status": "ok"},
            "UV-00002": {"status": "failed", "reason": "connection_failed"},
            "UV-00003": {"status": "ok"}}}


def test_cancel_stops_after_current_candidate(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    manager = BatchManager(pause=lambda _seconds: None)
    calls = []
    started = threading.Event()
    release = threading.Event()

    def analyze(code):
        calls.append(code)
        started.set()
        release.wait(1)
        return "ok"

    job = manager.start(session_id, store.ai_candidate_codes(session_id), analyze, store)
    assert started.wait(1)
    with pytest.raises(BatchError, match="batch_running"):
        manager.start(session_id, ("UV-00004",), lambda _code: "ok", store)
    manager.cancel(job.job_id)
    release.set()
    wait(job)
    assert calls == ["UV-00001"]
    assert manager.view(job)["done"] == 1


def test_session_deletion_stops_next_candidate_and_prevents_writes(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    manager = BatchManager(pause=lambda _seconds: None)
    writes = []

    def analyze(code):
        writes.append(code)
        store.delete_session(session_id)
        try:
            store.save_ai_result(session_id, code, {"summary": "synthetic"})
        except UploadError as exc:
            assert exc.code == "upload_not_found"
        return "ok"

    job = manager.start(session_id, ("UV-00001", "UV-00002"), analyze, store)
    wait(job)
    assert writes == ["UV-00001"]
    assert manager.view(job)["done"] == 0


def test_429_backoff_is_bounded_then_next_candidate_runs(tmp_path):
    attempts = []
    pauses = []
    outcomes = iter((429, 429, 200, 503))
    store = UploadStore(tmp_path / "data")
    session_id = session(store, ("A", "B"))
    manager = BatchManager(pause=pauses.append, pause_seconds=.25)

    def analyze(code):
        attempts.append(code)
        return "rate_limited" if next(outcomes) == 429 else (
            "ok" if code == "A" else "connection_failed")

    job = manager.start(session_id, ("A", "B"), analyze, store)
    wait(job)
    assert attempts == ["A", "A", "A", "B"]
    assert pauses == [.25, .5, .25]
    assert manager.view(job)["failed"] == 1
