"""Regression coverage for the replaceable application storage boundary."""

import inspect
from pathlib import Path
from typing import get_type_hints

from fastapi.testclient import TestClient

from app.ai.budget import BudgetResult
from app.config import Settings
from app.main import create_app
from app.storage import AIBudgetStorage, LocalStorage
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


def test_ai_budget_protocol_pins_route_argument_types():
    reserve = get_type_hints(AIBudgetStorage.reserve)
    finish = get_type_hints(AIBudgetStorage.finish)

    assert reserve == {"candidate_id": str, "upload_id": str,
        "token_count": int, "return": BudgetResult}
    assert finish == {"reservation": str, "upload_id": str, "success": bool,
        "latency_bucket": str, "return": BudgetResult}
    assert inspect.signature(AIBudgetStorage.finish).parameters[
        "latency_bucket"].default == "none"


class ReplacementUploads:
    def __init__(self):
        self.calls = []
        self.meta = {"files": {}, "candidate_records": []}

    def purge_all(self): self.calls.append("purge_all")
    def ensure_available(self): self.calls.append("ensure_available")
    def sweep_expired(self): self.calls.append("sweep_expired")
    def create_session(self, *, session_id=None, persistent=False):
        self.calls.append("create_session")
        self.meta["candidate_records"] = [_record()]
        return {"session_id": session_id or "a" * 32}
    def get_session(self, _session_id, *, touch=True):
        self.calls.append("get_session")
        return Path("replacement-session"), self.meta
    def list_positions(self):
        self.calls.append("list_positions")
        return ["Điều phối"]
    def ai_candidate_codes(self, _session_id):
        self.calls.append("ai_candidate_codes")
        return ("UV-00001",)
    def ai_pending_codes(self, _session_id):
        self.calls.append("ai_pending_codes")
        return ("UV-00001",)


class ReplacementEvaluations:
    def __init__(self): self.calls = []
    def snapshot(self):
        self.calls.append("snapshot")
        return None, {}
    def effective(self, record, _snapshot):
        self.calls.append("effective")
        return record.get("cv_evaluation") or None, "sheet"
    def update(self, _record, value):
        self.calls.append("update")
        return value, "saved"


class ReplacementRules:
    def __init__(self): self.calls = []
    def load(self):
        self.calls.append("load")
        return {"blocks": {}, "positions": {}, "aliases": {}}


class ReplacementStorage:
    def __init__(self):
        self.uploads = ReplacementUploads()
        self.evaluations = ReplacementEvaluations()
        self.rules = ReplacementRules()
        self.ai_budget = None
        self.demo_prepares = []

    def prepare_demo(self, key, rules_source):
        self.demo_prepares.append((key, rules_source))



def _record():
    return {"candidate_code": "UV-00001", "full_name": "Ứng Viên Giả Lập",
        "hospital": "Synthetic", "block": "Hỗ trợ", "position": "Điều phối",
        "department": "Phòng", "licence_present": False, "experience_years": 1,
        "highest_degree": "", "practising_certificate": None, "consent": True,
        "cv_evaluation": "", "interview_result": "", "submitted_date": "2026-08-04",
        "experience_summary": ""}


def test_replacement_entry_point_is_used_across_required_routes(tmp_path):
    settings = Settings(data_dir=tmp_path, ui_real_data_enabled=True)
    storage = ReplacementStorage()
    app = create_app(settings, storage=storage)
    session_id = storage.uploads.create_session()["session_id"]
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
    (tmp_path / "uploads" / ("f" * 32)).symlink_to(session, target_is_directory=True)

    assert storage.uploads.list_positions() == ["Điều dưỡng"]


def test_replacement_storage_handles_demo_persistence_without_local_writes(tmp_path):
    from app.web.demo_mode import preload_demo

    storage = ReplacementStorage()
    settings = Settings(data_dir=tmp_path / "unused", demo_mode=True,
        demo_password="synthetic-password", demo_secret="s" * 32)

    preload_demo(settings, storage)

    assert len(storage.demo_prepares) == 1
    key, rules_source = storage.demo_prepares[0]
    assert len(key) == 32 and rules_source.name == "completeness_rules.json"
    assert not settings.data_dir.exists()


class Budget:
    ready = True

    def __init__(self): self.reservations = 0
    def reserve(self, _candidate_id, _upload_id, _token_count):
        self.reservations += 1
        return BudgetResult(True, "a" * 32, "")
    def finish(self, _reservation, _upload_id, _success, _latency_bucket="none"):
        return BudgetResult(True, "", "")


def test_ai_budget_compatibility_alias_is_live_and_used_by_routes(tmp_path):
    storage = ReplacementStorage()
    first, second = Budget(), Budget()
    storage.ai_budget = first
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True),
        ai_client=lambda _request: "OK", storage=storage)

    app.state.ai_budget = second
    assert storage.ai_budget is second
    storage.ai_budget = first
    assert app.state.ai_budget is first
    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    response = TestClient(loopback, base_url="http://127.0.0.1:8000").post(
        "/api/ui/ai/test-connection", json={})

    assert response.status_code == 200
    assert first.reservations == 1 and second.reservations == 0
