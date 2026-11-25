"""Focused regression coverage for configurable parallel AI batches."""

import sqlite3
import threading
import time

import pytest
from fastapi.testclient import TestClient

import app.web.ai as ai_web
from app.ai.batch import BatchManager
from app.ai.budget import BudgetStore, STATE_FILENAME
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadStore


class ReadyBudget:
    ready = True


def wait(job):
    for _ in range(500):
        if not job.running:
            return
        time.sleep(.005)
    raise AssertionError("batch did not finish")


def session(store, count=10):
    session_id = store.create_session()["session_id"]
    path, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [
        {"candidate_code": f"UV-{number:05d}"} for number in range(1, count + 1)]
    store._write_meta(path, meta)
    return session_id


def test_parallel_batch_overlaps_at_configured_cap_and_finishes(tmp_path):
    store = UploadStore(tmp_path)
    session_id = session(store)
    lock = threading.Lock()
    active = peak = 0

    def analyze(_code):
        nonlocal active, peak
        with lock:
            active += 1
            peak = max(peak, active)
        time.sleep(.03)
        with lock:
            active -= 1
        return "ok"

    started = time.monotonic()
    job = BatchManager(pause=lambda _seconds: None).start(
        session_id, store.ai_candidate_codes(session_id), analyze, store, concurrency=4)
    wait(job)
    assert peak == 4
    assert len(job.statuses) == 10
    assert time.monotonic() - started < .2


def test_concurrency_one_keeps_one_call_in_flight(tmp_path):
    store = UploadStore(tmp_path)
    session_id = session(store, 3)
    active = peak = 0

    def analyze(_code):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        time.sleep(.01)
        active -= 1
        return "ok"

    job = BatchManager(pause=lambda _seconds: None).start(
        session_id, store.ai_candidate_codes(session_id), analyze, store, concurrency=1)
    wait(job)
    assert peak == 1
    assert len(job.statuses) == 3


@pytest.mark.parametrize(("outcomes", "expected"), [
    (("rate_limited", "rate_limited", "ok"), "ok"),
    (("rate_limited", "rate_limited", "rate_limited"), "rate_limited"),
])
def test_parallel_retry_succeeds_or_exhausts_after_three_attempts(
        tmp_path, outcomes, expected):
    store = UploadStore(tmp_path)
    session_id = session(store, 1)
    attempts = []
    remaining = iter(outcomes)

    def analyze(code):
        attempts.append(code)
        return next(remaining)

    job = BatchManager(pause=lambda _seconds: None).start(
        session_id, ("UV-00001",), analyze, store, concurrency=2)
    wait(job)
    assert attempts == ["UV-00001"] * 3
    assert job.statuses["UV-00001"] == ({"status": "ok"} if expected == "ok" else
        {"status": "failed", "reason": "rate_limited"})


def test_default_backoff_is_ten_then_thirty_seconds_and_only_for_rate_limit(tmp_path):
    store = UploadStore(tmp_path)
    session_id = session(store, 1)
    pauses = []
    outcomes = iter(("rate_limited", "rate_limited", "ok"))
    manager = BatchManager(pause=pauses.append)
    job = manager.start(session_id, store.ai_candidate_codes(session_id),
        lambda _code: next(outcomes), store, concurrency=2)
    wait(job)
    assert sum(pauses) == pytest.approx(40)
    assert max(pauses) <= .1

    other_session = session(store, 1)
    pauses.clear()
    other = manager.start(other_session, ("UV-00001",),
        lambda _code: "connection_failed", store, concurrency=2)
    wait(other)
    assert pauses == []


def test_parallel_cancel_stops_new_submissions_and_finishes_in_flight(tmp_path):
    store = UploadStore(tmp_path)
    session_id = session(store, 8)
    manager = BatchManager(pause=lambda _seconds: None)
    entered = threading.Barrier(4)
    release = threading.Event()
    calls = []

    def analyze(code):
        calls.append(code)
        entered.wait()
        release.wait(1)
        return "ok"

    job = manager.start(session_id, store.ai_candidate_codes(session_id), analyze, store,
        concurrency=3)
    entered.wait()
    manager.cancel(job.job_id, store)
    release.set()
    wait(job)
    assert set(calls) == set(store.ai_candidate_codes(session_id)[:3])
    assert len(job.statuses) == 3


def test_parallel_session_loss_stops_new_submissions(tmp_path):
    store = UploadStore(tmp_path)
    session_id = session(store, 6)
    entered = threading.Barrier(3)
    release = threading.Event()
    calls = []

    def analyze(code):
        calls.append(code)
        entered.wait()
        release.wait(1)
        return "ok"

    job = BatchManager(pause=lambda _seconds: None).start(
        session_id, store.ai_candidate_codes(session_id), analyze, store, concurrency=2)
    entered.wait()
    store.delete_session(session_id)
    release.set()
    wait(job)
    assert set(calls) == {"UV-00001", "UV-00002"}
    assert job.statuses == {}


@pytest.mark.parametrize("concurrency", [1, 2])
def test_session_loss_during_backoff_stops_retry(tmp_path, concurrency):
    store = UploadStore(tmp_path)
    session_id = session(store, concurrency)
    entered = threading.Barrier(concurrency + 1)
    release = threading.Event()
    calls = []

    def pause(_seconds):
        entered.wait()
        release.wait(1)

    def analyze(code):
        calls.append(code)
        return "rate_limited"

    job = BatchManager(pause=pause).start(session_id,
        store.ai_candidate_codes(session_id), analyze, store, concurrency=concurrency)
    entered.wait()
    store.delete_session(session_id)
    release.set()
    wait(job)
    assert len(calls) == concurrency
    assert job.statuses == {}


@pytest.mark.parametrize("concurrency", [1, 2])
def test_cancel_during_backoff_stops_retry(tmp_path, concurrency):
    store = UploadStore(tmp_path)
    session_id = session(store, concurrency)
    entered = threading.Barrier(concurrency + 1)
    release = threading.Event()
    calls = []

    def pause(_seconds):
        entered.wait()
        release.wait(1)

    def analyze(code):
        calls.append(code)
        return "rate_limited"

    manager = BatchManager(pause=pause)
    job = manager.start(session_id, store.ai_candidate_codes(session_id), analyze, store,
        concurrency=concurrency)
    entered.wait()
    manager.cancel(job.job_id, store)
    release.set()
    wait(job)
    assert len(calls) == concurrency
    assert job.statuses == {}


def api(tmp_path, *, concurrency=4):
    settings = Settings(data_dir=tmp_path, ai_enabled=True,
        ai_batch_concurrency=concurrency)
    app = create_app(settings, ai_client=lambda _prompt: "{}", ai_budget=ReadyBudget())

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def test_preview_and_batch_skip_two_of_five_or_rerun_all(
        tmp_path, monkeypatch):
    client = api(tmp_path)
    store = UploadStore(tmp_path)
    session_id = session(store, 5)
    path, meta = store.get_session(session_id, touch=False)
    meta["ai_results"] = {"UV-00001": {"summary": "saved"},
        "UV-00002": {"summary": "saved"}}
    store._write_meta(path, meta)
    calls = []
    manager = BatchManager(pause=lambda _seconds: None)
    monkeypatch.setattr(ai_web, "_batch_manager", manager)
    monkeypatch.setattr(ai_web, "_analyze_candidate",
        lambda _upload, code, *_args: (calls.append(code) or "ok", None))
    preview = client.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id}).json()
    assert (preview["pending"], preview["analysed"], preview["eligible"]) == (3, 2, 3)
    first = client.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True}).json()
    wait(manager.jobs[first["job_id"]])
    assert set(calls) == {"UV-00003", "UV-00004", "UV-00005"}
    assert BatchManager.view(manager.jobs[first["job_id"]])["total"] == 3

    calls.clear()
    rerun_preview = client.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "rerun": True}).json()
    assert rerun_preview["eligible"] == 5
    second = client.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True, "rerun": True}).json()
    wait(manager.jobs[second["job_id"]])
    assert set(calls) == set(store.ai_candidate_codes(session_id))
    assert BatchManager.view(manager.jobs[second["job_id"]])["total"] == 5


def test_count_only_preview_never_prepares_dossier(tmp_path, monkeypatch):
    client = api(tmp_path)
    store = UploadStore(tmp_path)
    session_id = session(store, 5)
    path, meta = store.get_session(session_id, touch=False)
    meta["ai_results"] = {"UV-00001": {"summary": "saved"},
        "UV-00002": {"summary": "saved"}}
    store._write_meta(path, meta)
    monkeypatch.setattr(ai_web, "_prepared",
        lambda *_args: pytest.fail("count-only preview prepared a dossier"))

    assert client.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "count_only": True}).json() == {
            "pending": 3, "analysed": 2, "eligible": 3}
    assert client.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "rerun": True, "count_only": True}).json() == {
            "pending": 3, "analysed": 2, "eligible": 5}


def test_count_only_preview_requires_boolean_flag(tmp_path):
    client = api(tmp_path)
    store = UploadStore(tmp_path)
    session_id = session(store, 1)
    response = client.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "count_only": 1})
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_request"}}


def test_batch_concurrency_setting_default_and_invalid_values():
    assert Settings.from_env({}).ai_batch_concurrency == 2
    for value in ("0", "11", "abc"):
        with pytest.raises(ValueError, match=
                "configuration_invalid: ai_batch_concurrency_invalid"):
            Settings.from_env({"AI_BATCH_CONCURRENCY": value})


def test_scan_uses_configured_concurrency(tmp_path, monkeypatch):
    client = api(tmp_path, concurrency=7)
    store = UploadStore(tmp_path)
    session_id = session(store, 1)
    captured = {}

    class CapturingManager:
        def start(self, session_id, codes, analyze, store, **kwargs):
            captured.update(kwargs)
            return type("Job", (), {"job_id": "job", "codes": codes, "statuses": {},
                "results": {}, "collect_results": True, "running": True})()

        view = staticmethod(BatchManager.view)

    monkeypatch.setattr(ai_web, "_batch_manager", CapturingManager())
    response = client.post("/api/ui/ai/list-chat/scan", json={
        "session_id": session_id, "question": "Ai có kinh nghiệm hồi sức?",
        "history": [], "codes": ["UV-00001"], "confirmed": True})
    assert response.status_code == 200
    assert captured["concurrency"] == 7


def test_concurrent_budget_never_exceeds_cap_and_totals_are_exact(tmp_path):
    store = UploadStore(tmp_path / "uploads")
    session_id = session(store, 6)
    budget = BudgetStore(tmp_path / "budget", 10, lambda: 2_000_000_000.0)

    def analyze(code):
        reserved = budget.reserve(code, session_id, 3)
        if not reserved.ok:
            return "budget_exhausted"
        assert budget.finish(reserved.reservation, session_id, True, "fast").ok
        return "ok"

    job = BatchManager(pause=lambda _seconds: None).start(
        session_id, store.ai_candidate_codes(session_id), analyze, store, concurrency=4)
    wait(job)
    with sqlite3.connect(tmp_path / "budget" / STATE_FILENAME) as connection:
        calls, tokens = connection.execute(
            "SELECT calls, tokens FROM counters WHERE window LIKE 'm:%'").fetchone()
    assert (calls, tokens) == (3, 9)
    assert sum(item["status"] == "ok" for item in job.statuses.values()) == 3
