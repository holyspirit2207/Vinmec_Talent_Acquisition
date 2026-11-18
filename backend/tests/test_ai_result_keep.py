import json
from datetime import datetime
from pathlib import Path

import pytest

import app.upload.store as store_module
from app.upload.store import UploadError, UploadStore
from tests.test_ai_routes import FakeClient, analyze_body, api


def _session(store: UploadStore, code: str = "UV-00001") -> tuple[str, Path]:
    session_id = store.create_session()["session_id"]
    path, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"candidate_code": code}]
    store._write_meta(path, meta)
    return session_id, path


def _result(summary: str = "Accepted synthetic summary") -> dict:
    return {
        "summary": summary,
        "evidence": [{"text": "located", "start": 4, "end": 11}],
        "confidence": 0.75,
        "uncertainty": "Synthetic uncertainty",
        "criteria": [{"id": "experience", "rating": "met",
            "evidence": {"text": "located", "start": 4, "end": 11}}],
        "notes": {"strengths": ["Synthetic strength"], "gaps": [], "verify": []},
        "fit": {"percent": 80, "coverage": 1, "criteria": []},
    }


def _complete_detail_record(tmp_path, session_id: str) -> None:
    store = UploadStore(tmp_path / "data")
    path, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"][0].update({
        "department": "Synthetic department", "hospital": "Synthetic hospital",
        "licence_present": False, "experience_years": 1, "highest_degree": "",
        "practising_certificate": None, "submitted_date": "2026-08-04",
        "experience_summary": "", "full_name": "Synthetic Candidate",
    })
    store._write_meta(path, meta)


def test_store_keeps_only_publication_fields_and_replaces_previous_result(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id, _path = _session(store)
    first = store.save_ai_result(session_id, "UV-00001", {
        **_result("first"), "prompt": "PRIVATE PROMPT", "raw_output": "PRIVATE RAW",
        "redacted_dossier": "PRIVATE DOSSIER",
    })
    second = store.save_ai_result(session_id, "UV-00001", _result("second"))

    _session_path, meta = store.get_session(session_id, touch=False)
    assert meta["ai_results"] == {"UV-00001": second}
    assert second["summary"] == "second" and first["created_at"] <= second["created_at"]
    assert set(second) == {*_result(), "created_at"}
    datetime.fromisoformat(second["created_at"])
    assert "PRIVATE" not in json.dumps(meta)


def test_accepted_analyze_result_is_returned_again_by_candidate_detail(tmp_path):
    client, _budget = api(tmp_path, fake=FakeClient())
    request = analyze_body(tmp_path)
    _complete_detail_record(tmp_path, request["upload_id"])
    accepted = client.post("/api/ui/ai/analyze", json=request)
    detail = client.get(f"/api/candidates/{request['candidate_id']}",
        params={"session_id": request["upload_id"]})

    assert accepted.status_code == 200 and accepted.json()["status"] == "ok"
    assert detail.status_code == 200
    assert detail.json()["ai_result"] == accepted.json()["result"]
    datetime.fromisoformat(detail.json()["ai_result"]["created_at"])


def test_refused_analyze_does_not_replace_last_accepted_result(tmp_path):
    fake = FakeClient()
    client, _budget = api(tmp_path, fake=fake)
    request = analyze_body(tmp_path)
    _complete_detail_record(tmp_path, request["upload_id"])
    accepted = client.post("/api/ui/ai/analyze", json=request).json()["result"]
    fake.output = "PRIVATE RAW REFUSAL"

    refused = client.post("/api/ui/ai/analyze", json=request).json()
    detail = client.get(f"/api/candidates/{request['candidate_id']}",
        params={"session_id": request["upload_id"]}).json()
    assert refused == {"status": "schema_failure", "result": None}
    assert detail["ai_result"] == accepted
    assert "PRIVATE RAW REFUSAL" not in json.dumps(detail)


def test_ai_result_is_isolated_from_another_upload_session(tmp_path):
    store = UploadStore(tmp_path / "data")
    first, _ = _session(store)
    second, _ = _session(store)
    store.save_ai_result(first, "UV-00001", _result())
    assert "ai_results" not in store.get_session(second, touch=False)[1]


def test_manual_session_delete_removes_ai_result(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id, path = _session(store)
    store.save_ai_result(session_id, "UV-00001", _result())
    store.delete_session(session_id)
    assert not path.exists()
    with pytest.raises(UploadError, match="upload_not_found"):
        store.get_session(session_id, touch=False)


def test_idle_expiry_removes_ai_result(tmp_path, monkeypatch):
    store = UploadStore(tmp_path / "data")
    session_id, path = _session(store)
    store.save_ai_result(session_id, "UV-00001", _result())
    meta = store.get_session(session_id, touch=False)[1]
    meta["accessed_at"] = 0
    store._write_meta(path, meta)
    monkeypatch.setattr(store_module, "SESSION_IDLE_TTL_SECONDS", 1)
    store.sweep_expired(now=2)
    assert not path.exists()


def test_startup_purge_removes_ai_result(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id, path = _session(store)
    store.save_ai_result(session_id, "UV-00001", _result())
    store.purge_all()
    assert not path.exists()


def test_detail_ui_restores_result_with_deterministic_24_hour_local_time():
    static = Path(__file__).parents[1] / "app" / "web" / "static"
    script = (static / "app.js").read_text()
    html = (static / "index.html").read_text()
    assert 'id="ai-result-time"' in html
    assert "if (item.ai_result)" in script
    assert "renderAiResult(item.ai_result)" in script
    assert 'String(created.getHours()).padStart(2, "0")' in script
    assert 'String(created.getMinutes()).padStart(2, "0")' in script
    assert "Kết quả AI lúc ${hour}:${minute}" in script
    assert "toLocaleTimeString" not in script


def test_detail_ui_clears_all_result_fields_before_switching_applicants():
    script = ((Path(__file__).parents[1] / "app" / "web" / "static" / "app.js")
        .read_text())
    reset = script[script.index("function initializeAiConsent(item) {"):
        script.index("function renderAiResult(result) {")]
    for field in ("ai-result-time", "ai-summary", "ai-fit-percent", "ai-fit-coverage"):
        assert f'byId("{field}").textContent = ""' in reset
    assert 'byId("ai-fit-criteria").replaceChildren()' in reset
    assert 'byId("ai-notes").replaceChildren()' in reset
