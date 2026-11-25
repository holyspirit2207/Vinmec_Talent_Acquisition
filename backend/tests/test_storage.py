"""Regression coverage for the replaceable application storage boundary."""

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.storage import LocalStorage
from app.upload.evaluation_store import EvaluationStore
from app.upload.rules_store import RulesStore
from app.upload.store import UploadStore


def test_web_and_main_do_not_construct_stores_or_read_store_roots():
    app = Path(__file__).parents[1] / "app"
    sources = [app / "main.py", *(app / "web" / name for name in (
        "uploads.py", "evaluation_api.py", "candidates_api.py", "ai.py",
        "rules_api.py", "demo_mode.py", "page.py"))]
    forbidden = ("UploadStore(", "EvaluationStore(", "RulesStore(", ".root")
    violations = [(path.name, token) for path in sources for token in forbidden
        if token in path.read_text(encoding="utf-8")]
    assert violations == []


class TrackingStore:
    def __init__(self, wrapped):
        self.wrapped = wrapped
        self.calls = []

    def __getattr__(self, name):
        value = getattr(self.wrapped, name)
        if not callable(value):
            return value

        def tracked(*args, **kwargs):
            self.calls.append(name)
            return value(*args, **kwargs)

        return tracked


def _record():
    return {"candidate_code": "UV-00001", "full_name": "Ứng Viên Giả Lập",
        "hospital": "Synthetic", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": 1,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": "", "submitted_date": "2026-08-04",
        "experience_summary": ""}


def test_replacement_entry_point_is_used_across_required_routes(tmp_path):
    settings = Settings(data_dir=tmp_path, ui_real_data_enabled=True)
    local = LocalStorage(settings)
    storage = SimpleNamespace(
        uploads=TrackingStore(local.uploads),
        evaluations=TrackingStore(local.evaluations),
        rules=TrackingStore(local.rules),
        ai_budget=None,
    )
    app = create_app(settings, storage=storage)
    session_id = local.uploads.create_session()["session_id"]
    session, meta = local.uploads.get_session(session_id, touch=False)
    meta["candidate_records"] = [_record()]
    local.uploads._write_meta(session, meta)
    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    api = TestClient(loopback, base_url="http://127.0.0.1:8000")

    assert api.post("/api/uploads", json={}).status_code == 200
    assert api.get("/api/candidates", params={"session_id": session_id}).status_code == 200
    assert api.put(f"/api/candidates/UV-00001/evaluation?session_id={session_id}",
        json={"evaluation": "Phù hợp"}).status_code == 200
    assert api.get("/api/rules").status_code == 200
    assert api.post("/api/ui/ai/batch/preview",
        json={"session_id": session_id, "count_only": True}).status_code == 200

    assert {"create_session", "get_session", "list_positions", "ai_candidate_codes"} \
        <= set(storage.uploads.calls)
    assert "snapshot" in storage.evaluations.calls
    assert "update" in storage.evaluations.calls
    assert "load" in storage.rules.calls


def test_local_entry_point_preserves_stores_and_filters_symlink_sessions(tmp_path):
    storage = LocalStorage(Settings(data_dir=tmp_path))
    assert isinstance(storage.uploads, UploadStore)
    assert isinstance(storage.evaluations, EvaluationStore)
    assert isinstance(storage.rules, RulesStore)

    session_id = storage.uploads.create_session()["session_id"]
    session, meta = storage.uploads.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"position": "Điều dưỡng"}]
    storage.uploads._write_meta(session, meta)
    (tmp_path / ("f" * 32)).symlink_to(session, target_is_directory=True)

    assert storage.uploads.list_positions() == ["Điều dưỡng"]
