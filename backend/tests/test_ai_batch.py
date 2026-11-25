"""Synthetic-only regression coverage for upload-scoped AI batches."""

import threading
import time

import pytest
import app.web.ai as ai_web
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.ai.batch import BatchError, BatchManager
from app.ai.client import AIClientError
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadError, UploadStore
from app.web.ai import _ClientProbe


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
    assert manager.active(session_id, store) is job
    manager.cancel(job.job_id, store)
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
    with pytest.raises(BatchError, match="batch_not_found"):
        manager.get(job.job_id, store)
    assert job.job_id not in manager.jobs


def test_finished_jobs_are_purged_on_next_start(tmp_path):
    store = UploadStore(tmp_path / "data")
    first_session = session(store, ("A",))
    second_session = session(store, ("B",))
    manager = BatchManager(pause=lambda _seconds: None)
    first = manager.start(first_session, ("A",), lambda _code: "ok", store)
    wait(first)
    second = manager.start(second_session, ("B",), lambda _code: "ok", store)
    wait(second)
    assert first.job_id not in manager.jobs
    assert second.job_id in manager.jobs


def test_active_lookup_resumes_and_deleted_session_drops_api_job(tmp_path, monkeypatch):
    api = client(tmp_path)
    store = UploadStore(tmp_path / "data")
    session_id = session(store, ("A",))
    manager = BatchManager(pause=lambda _seconds: None)
    started = threading.Event()
    release = threading.Event()

    def analyze(_code):
        started.set()
        release.wait(1)
        return "ok"

    monkeypatch.setattr(ai_web, "_batch_manager", manager)
    job = manager.start(session_id, ("A",), analyze, store)
    assert started.wait(1)
    active = api.get("/api/ui/ai/batch/active", params={"session_id": session_id})
    assert active.status_code == 200
    assert active.json()["job_id"] == job.job_id
    release.set()
    wait(job)
    store.delete_session(session_id)
    for method, path in (("get", f"/api/ui/ai/batch/{job.job_id}"),
            ("post", f"/api/ui/ai/batch/{job.job_id}/cancel")):
        response = getattr(api, method)(path, **({"json": {}} if method == "post" else {}))
        assert response.status_code == 404
        assert response.json() == {"error": {"code": "batch_not_found"}}
    assert job.job_id not in manager.jobs


def test_429_backoff_is_bounded_then_next_candidate_runs(tmp_path):
    attempts = []
    pauses = []
    outcomes = iter((429, 429, 200, 503))
    store = UploadStore(tmp_path / "data")
    session_id = session(store, ("A", "B"))
    manager = BatchManager(pause=pauses.append, pause_seconds=.25)

    def analyze(code):
        attempts.append(code)
        status = next(outcomes)
        if status == 429:
            error = AIClientError("ai_client_transport", status_code=429)
            probe = _ClientProbe(lambda _value: (_ for _ in ()).throw(error))
            with pytest.raises(AIClientError):
                probe("synthetic")
            assert probe.failed is False
            return "rate_limited" if probe.rate_limited else "connection_failed"
        return "ok" if code == "A" else "connection_failed"

    job = manager.start(session_id, ("A", "B"), analyze, store)
    wait(job)
    assert attempts == ["A", "A", "A", "B"]
    assert pauses[-1] == .25
    assert sum(pauses[:-1]) == pytest.approx(40.0)
    assert max(pauses[:-1]) <= .1
    assert manager.view(job)["failed"] == 1


def test_ai_client_error_429_is_translated_for_batch_retry():
    error = AIClientError("ai_client_transport", status_code=429)
    probe = _ClientProbe(lambda _value: (_ for _ in ()).throw(error))
    with pytest.raises(AIClientError):
        probe("synthetic")
    assert probe.rate_limited is True
    assert probe.failed is False


def test_demo_mode_refuses_batch_and_reports_stable_config(tmp_path):
    settings = Settings(data_dir=tmp_path / "demo", demo_mode=True, ai_enabled=True,
        demo_password=SecretStr("synthetic-password"), demo_secret=SecretStr("s" * 32))
    api = TestClient(create_app(settings), base_url="https://demo.example")
    assert api.post("/demo/login", data={"password": "synthetic-password"},
        follow_redirects=False).status_code == 303
    config = api.get("/api/ui/ai/batch/config").json()
    assert config == {"enabled": False, "reason": "batch_unavailable_demo"}
    for path, body in (("/api/ui/ai/batch/preview", {"session_id": "x"}),
            ("/api/ui/ai/batch", {"session_id": "x", "confirmed": True})):
        response = api.post(path, json=body)
        assert response.status_code == 403
        assert response.json() == {"error": {"code": "batch_unavailable_demo"}}


def test_ui_contract_has_visible_consent_reload_resume_and_failed_codes():
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    html = (root / "app/web/static/index.html").read_text()
    script = (root / "app/web/static/app.js").read_text()
    assert '<span id="ai-batch-opt-in-text">Tôi đồng ý dùng AI cho N ứng viên này.</span>' in html
    assert 'Tôi đã kiểm tra bản che và xác nhận gửi.' in html
    assert 'byId("ai-batch-opt-in-text").textContent' in script
    assert "/api/ui/ai/batch/active?session_id=" in script
    assert 'Lỗi: ${Object.entries(state.statuses)' in script
    assert 'byId("ai-batch-open").disabled = aiBatchPending === null || Boolean(aiBatchJobId)' in script
    assert "function renderBatchPreview(preview)" in script
    assert "generation !== aiBatchPreviewGeneration" in script
    assert 'byId("ai-batch-opt-in").checked = false' in script
    assert 'byId("ai-batch-confirm").checked = false' in script
    assert "batchPreview(false, true)" in script
    assert 'byId("ai-batch-rerun-option").hidden = preview.analysed === 0' in script
    assert '"Tất cả ứng viên đã được phân tích."' in script
    assert '<label id="ai-batch-rerun-option" class="ai-batch-rerun">' in html
