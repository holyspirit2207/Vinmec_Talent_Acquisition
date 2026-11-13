"""Regression tests for production AI dependency wiring and failure states."""

import socket

import pytest
from fastapi.testclient import TestClient

from app.ai.budget import BudgetStore
from app.ai.client import AIClientError
from app.config import Settings
from app.main import create_app
from app.ai.synthetic_gate import KEY_FILENAME
from tests.test_ai_routes import Clock, FakeClient, TEST_KEY, analyze_body


@pytest.fixture(autouse=True)
def deny_network(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("network denied")

    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)


def client(app):
    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def test_enabled_real_app_creates_default_budget(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True))
    assert isinstance(app.state.ai_budget, BudgetStore)
    assert app.state.ai_budget.policy.monthly_token_cap == 200_000


def test_process_env_cap_and_invalid_value(monkeypatch, tmp_path):
    monkeypatch.setenv("AI_ENABLED", "1")
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "valid"))
    monkeypatch.setenv("AI_MONTHLY_TOKEN_CAP", "321")
    app = create_app(Settings.from_env(env_file=tmp_path / "missing"))
    assert app.state.ai_budget.policy.monthly_token_cap == 321

    monkeypatch.setenv("DATA_DIR", str(tmp_path / "invalid"))
    monkeypatch.setenv("AI_MONTHLY_TOKEN_CAP", "invalid")
    invalid = create_app(Settings.from_env(env_file=tmp_path / "missing"))
    assert client(invalid).post("/api/ui/ai/test-connection", json={}).json()["status"] == "not_wired"


def test_injected_budget_is_preserved(tmp_path):
    budget = BudgetStore(tmp_path, 17, Clock())
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True), ai_budget=budget)
    assert app.state.ai_budget is budget


def test_invalid_config_has_distinct_state(tmp_path):
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True))
    response = client(app).post("/api/ui/ai/test-connection", json={}).json()
    assert response == {"status": "config_invalid", "model_category": "none", "latency_bucket": "none"}


def test_connection_failure_is_distinct_for_both_routes(tmp_path):
    for index, failure in enumerate((TimeoutError, AIClientError)):
        def failing(_value, failure=failure):
            raise failure("synthetic refusal")

        case = tmp_path / str(index)
        data = case / "data"
        app = create_app(Settings(data_dir=data, ai_enabled=True), ai_client=failing)
        key = data / KEY_FILENAME
        key.write_bytes(TEST_KEY)
        key.chmod(0o600)
        route = client(app)
        assert route.post("/api/ui/ai/test-connection", json={}).json()["status"] == "connection_failed"
        assert route.post("/api/ui/ai/analyze", json=analyze_body(case)).json() == {
            "status": "connection_failed", "result": None
        }

    class BrokenBudget:
        def reserve(self, *_args):
            raise RuntimeError("synthetic budget failure")

    case = tmp_path / "non-client"
    app = create_app(
        Settings(data_dir=case / "data", ai_enabled=True),
        ai_client=FakeClient(),
        ai_budget=BrokenBudget(),
    )
    key = case / "data" / KEY_FILENAME
    key.parent.mkdir(parents=True)
    key.write_bytes(TEST_KEY)
    key.chmod(0o600)
    route = client(app)
    with pytest.raises(RuntimeError, match="synthetic budget failure"):
        route.post("/api/ui/ai/test-connection", json={})
    assert route.post("/api/ui/ai/analyze", json=analyze_body(case)).json()["status"] == (
        "schema_failure"
    )

    def programming_failure(_value):
        raise RuntimeError("synthetic programming failure")

    case = tmp_path / "programming"
    data = case / "data"
    app = create_app(Settings(data_dir=data, ai_enabled=True), ai_client=programming_failure)
    key = data / KEY_FILENAME
    key.write_bytes(TEST_KEY)
    key.chmod(0o600)
    route = client(app)
    with pytest.raises(RuntimeError, match="synthetic programming failure"):
        route.post("/api/ui/ai/test-connection", json={})
    assert route.post("/api/ui/ai/analyze", json=analyze_body(case)).json()["status"] == (
        "schema_failure"
    )


def test_connection_model_category_distinguishes_live_and_fake(monkeypatch, tmp_path):
    class FalseyFake(FakeClient):
        def __bool__(self):
            return False

    fake = FalseyFake()
    fake_app = create_app(Settings(data_dir=tmp_path / "fake", ai_enabled=True), ai_client=fake)
    assert client(fake_app).post("/api/ui/ai/test-connection", json={}).json()["model_category"] == "injected_fake"

    live = FakeClient()
    monkeypatch.setattr("app.web.ai.create_client", lambda: live)
    live_app = create_app(
        Settings(data_dir=tmp_path / "live", ai_enabled=True), ai_client=object()
    )
    assert client(live_app).post("/api/ui/ai/test-connection", json={}).json()["model_category"] == "live"
