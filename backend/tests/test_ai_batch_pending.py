"""Regression coverage for pending-only and explicit rerun AI batches."""

import time
from pathlib import Path

import app.web.ai as ai_web
from fastapi.testclient import TestClient

from app.ai.batch import BatchManager
from app.ai.synthetic_gate import SyntheticGateResult
from app.config import Settings
from app.main import create_app
from app.upload.store import UploadStore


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


def session(store, codes=("A", "B", "C", "D", "E")):
    session_id = store.create_session()["session_id"]
    path, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"candidate_code": code} for code in codes]
    store._write_meta(path, meta)
    return session_id


def saved_two(store, session_id):
    store.save_ai_result(session_id, "B", {"summary": "saved"})
    store.save_ai_result(session_id, "D", {"summary": "saved"})


def finished(api, job_id):
    for _ in range(200):
        state = api.get(f"/api/ui/ai/batch/{job_id}").json()
        if not state["running"]:
            return state
        time.sleep(.005)
    raise AssertionError("batch did not finish")


def test_pending_codes_exclude_saved_results_and_preserve_source_order(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    saved_two(store, session_id)
    assert store.ai_pending_codes(session_id) == ("A", "C", "E")


def test_count_only_preview_reports_whole_upload_without_preparing_dossier(tmp_path, monkeypatch):
    api = client(tmp_path)
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    saved_two(store, session_id)
    monkeypatch.setattr(ai_web, "_prepared",
        lambda *_args: (_ for _ in ()).throw(AssertionError("prepared dossier")))

    pending = api.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "count_only": True}).json()
    rerun = api.post("/api/ui/ai/batch/preview", json={
        "session_id": session_id, "count_only": True, "rerun": True}).json()

    assert pending == {"pending": 3, "analysed": 2, "eligible": 3}
    assert rerun == {"pending": 3, "analysed": 2, "eligible": 5}


def test_preview_and_start_reject_non_boolean_flags(tmp_path):
    api = client(tmp_path)
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    for body in ({"session_id": session_id, "rerun": 1},
            {"session_id": session_id, "count_only": "true"}):
        response = api.post("/api/ui/ai/batch/preview", json=body)
        assert response.status_code == 422
        assert response.json() == {"error": {"code": "invalid_request"}}
    response = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True, "rerun": []})
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_request"}}


def test_default_batch_runs_three_and_rerun_runs_all_five_with_matching_counts(
        tmp_path, monkeypatch):
    api = client(tmp_path)
    store = UploadStore(tmp_path / "data")
    session_id = session(store)
    saved_two(store, session_id)
    path, meta = store.get_session(session_id, touch=False)
    sheet_id = "1" * 32
    (path / "sheet" / f"{sheet_id}.xlsx").write_bytes(b"synthetic")
    meta["files"][sheet_id] = {"file_id": sheet_id, "kind": "sheet",
        "extension": ".xlsx", "display_name": "synthetic.xlsx", "state": "ready"}
    store._write_meta(path, meta)
    calls = []
    monkeypatch.setattr(ai_web, "_batch_manager", BatchManager(pause=lambda _seconds: None))
    monkeypatch.setattr(ai_web, "verify_synthetic_file",
        lambda *_args: SyntheticGateResult(True, "synthetic_gate_allowed"))
    monkeypatch.setattr(ai_web, "_analyze_candidate",
        lambda _session, code, *_args, **_kwargs: (calls.append(code) or "ok", None))

    first = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True}).json()
    first_state = finished(api, first["job_id"])
    assert calls == ["A", "C", "E"]
    assert first_state["total"] == first_state["done"] == first_state["ok"] == 3

    calls.clear()
    second = api.post("/api/ui/ai/batch", json={
        "session_id": session_id, "confirmed": True, "rerun": True}).json()
    second_state = finished(api, second["job_id"])
    assert calls == ["A", "B", "C", "D", "E"]
    assert second_state["total"] == second_state["done"] == second_state["ok"] == 5


def test_consent_stays_disabled_until_matching_preview_is_rendered_and_reaccepted():
    source = (Path(ai_web.__file__).with_name("static") / "app.js").read_text()
    load = source[source.index("async function loadBatchPreview"):
        source.index("async function refreshBatchResults")]
    consent = source[source.index("function updateBatchConsent"):
        source.index("function setBatchConsentEnabled")]
    render = source[source.index("function renderBatchPreview"):
        source.index("async function loadBatchPreview")]

    assert load.index("setBatchConsentEnabled(false);") < load.index(
        "const preview = await batchPreview(rerun);")
    assert "setBatchConsentEnabled(true);" not in load
    assert render.index('byId("ai-batch-opt-in").checked = false') < render.index(
        "setBatchConsentEnabled(aiBatchPreviewReady);")
    assert render.index('byId("ai-batch-confirm").checked = false') < render.index(
        "setBatchConsentEnabled(aiBatchPreviewReady);")
    assert "aiBatchPreviewReady = !allAnalysed && preview.sendable === true;" in render
    assert 'byId("ai-batch-start").disabled = !aiBatchPreviewReady' in consent
    assert 'byId("ai-batch-opt-in").checked' in consent
    assert 'byId("ai-batch-confirm").checked' in consent
