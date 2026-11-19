"""Regression tests for production AI dependency wiring and failure states."""

from pathlib import Path
import socket

import pytest
from fastapi.testclient import TestClient

from app.ai.budget import BudgetStore
from app.ai.client import AIClientError, create_client
from app.ai.transport import ConnectionResponse
from tests.test_ai_live_wiring import configured, make_client, FakeTransport, PUBLIC_IP
from tests.redteam_corpus import docx
from app.config import Settings
from app.main import create_app
from app.ai.synthetic_gate import KEY_FILENAME
from tests.test_ai_routes import Clock, FakeClient, TEST_KEY, analyze_body
from app.upload.store import UploadStore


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


def test_invalid_config_has_distinct_state(monkeypatch, tmp_path):
    monkeypatch.setattr("app.web.ai.create_client", lambda *_args, **_kwargs: create_client(configured(AI_MODEL="")))
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True))
    response = client(app).post("/api/ui/ai/test-connection", json={}).json()
    assert response == {"status": "config_invalid", "model_category": "none", "latency_bucket": "none"}


def test_connection_failure_is_distinct_for_both_routes(tmp_path):
    for index, failure in enumerate((TimeoutError, AIClientError)):
        def failing(_value, failure=failure):
            raise failure("ai_client_transport")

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
    monkeypatch.setattr("app.web.ai.create_client", lambda *_args, **_kwargs: live)
    live_app = create_app(
        Settings(data_dir=tmp_path / "live", ai_enabled=True), ai_client=object()
    )
    assert client(live_app).post("/api/ui/ai/test-connection", json={}).json()["model_category"] == "live"


@pytest.mark.parametrize("failure", ["invalid_config", "dns"])
def test_config_refusal_stays_config_invalid(failure, monkeypatch, tmp_path):
    def refused_resolver(_host):
        raise OSError("synthetic resolver refusal")

    values = configured(AI_MODEL="") if failure == "invalid_config" else configured()
    monkeypatch.setattr(
        "app.web.ai.create_client",
        lambda *_args, **_kwargs: create_client(values, resolver=refused_resolver),
    )
    app = create_app(Settings(data_dir=tmp_path, ai_enabled=True))
    assert client(app).post("/api/ui/ai/test-connection", json={}).json() == {
        "status": "config_invalid", "model_category": "none", "latency_bucket": "none"
    }


@pytest.mark.parametrize("route_name", ["test-connection", "analyze"])
@pytest.mark.parametrize("failure", ["transport", "json", "choices", "content"])
def test_live_failure_boundaries(route_name, failure, monkeypatch, tmp_path, caplog):
    marker = "SYNTHETIC_RESPONSE_MUST_NOT_LEAK"
    payloads = {"json": marker.encode(), "choices": b"{}",
                "content": b'{"choices":[{"message":{"content":42}}]}'}

    def transport(_request):
        return ConnectionResponse(
            401 if failure == "transport" else 200,
            (payloads.get(failure, marker.encode()),), PUBLIC_IP, True,
        )

    live = make_client(transport)
    monkeypatch.setattr("app.web.ai.create_client", lambda *_args, **_kwargs: live)
    app = create_app(Settings(data_dir=tmp_path / "data", ai_enabled=True))
    key = tmp_path / "data" / KEY_FILENAME
    key.write_bytes(TEST_KEY)
    key.chmod(0o600)
    body = analyze_body(tmp_path) if route_name == "analyze" else {}
    response = client(app).post(f"/api/ui/ai/{route_name}", json=body)
    expected = "connection_failed" if route_name == "test-connection" or failure == "transport" else "schema_failure"
    assert response.json()["status"] == expected
    assert marker not in response.text + caplog.text


def test_unsigned_artifact_remains_synthetic_only(monkeypatch, tmp_path):
    transport = FakeTransport()
    monkeypatch.setattr("app.web.ai.create_client", lambda *_args, **_kwargs: make_client(transport))
    app = create_app(Settings(data_dir=tmp_path / "data", ai_enabled=True))
    body = analyze_body(tmp_path)
    sheet, _cv, _record = UploadStore(tmp_path / "data").ai_sources(
        body["upload_id"], body["candidate_id"])
    sheet.write_bytes(sheet.read_bytes()[:-96])
    assert client(app).post("/api/ui/ai/analyze", json=body).json() == {
        "status": "synthetic_only", "result": None
    }
    assert transport.requests == []


def test_unusable_budget_store_test_connection_reports_config_invalid(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    data.chmod(0o755)
    fake = FakeClient()
    app = create_app(Settings(data_dir=data, ai_enabled=True), ai_client=fake)
    assert app.state.ai_budget.ready is False
    response = client(app).post("/api/ui/ai/test-connection", json={}).json()
    assert response == {
        "status": "config_invalid",
        "model_category": "none",
        "latency_bucket": "none",
    }
    assert fake.calls == []


def test_unusable_budget_store_analyze_reports_config_invalid(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    data.chmod(0o755)
    fake = FakeClient()
    app = create_app(Settings(data_dir=data, ai_enabled=True), ai_client=fake)
    assert app.state.ai_budget.ready is False
    response = client(app).post("/api/ui/ai/analyze", json=analyze_body(tmp_path)).json()
    assert response == {"status": "config_invalid", "result": None}
    assert fake.calls == []


def test_budget_store_on_0700_perm_still_works(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    data.chmod(0o700)
    fake = FakeClient()
    app = create_app(Settings(data_dir=data, ai_enabled=True), ai_client=fake)
    assert app.state.ai_budget.ready is True
    key = data / KEY_FILENAME
    key.write_bytes(TEST_KEY)
    key.chmod(0o600)
    route = client(app)
    connection = route.post("/api/ui/ai/test-connection", json={}).json()
    assert connection == {
        "status": "ok",
        "model_category": "injected_fake",
        "latency_bucket": "fast",
    }
    analyze = route.post("/api/ui/ai/analyze", json=analyze_body(tmp_path)).json()
    assert analyze["status"] == "ok"
    assert analyze["result"] is not None
    assert len(fake.calls) == 3


def test_dotenv_ai_values_reach_create_client(monkeypatch, tmp_path):
    for key in (
        "AI_ENABLED",
        "AI_BASE_URL",
        "AI_MODEL",
        "AI_API_KEY",
        "AI_ALLOWED_HOSTS",
        "AI_MONTHLY_TOKEN_CAP",
    ):
        monkeypatch.delenv(key, raising=False)

    (tmp_path / ".env").write_text(
        "AI_ENABLED=1\n"
        "AI_BASE_URL=https://example.invalid/v1\n"
        "AI_MODEL=synthetic-dotenv-model\n"
        "AI_API_KEY=synthetic-dotenv-key\n"
        "AI_ALLOWED_HOSTS=example.invalid\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir(mode=0o700, exist_ok=True)

    captured = {}

    def capture_create_client(source=None, **_kwargs):
        captured["source"] = source
        return FakeClient()

    monkeypatch.setattr("app.web.ai.create_client", capture_create_client)

    app = create_app(Settings.from_env())
    response = client(app).post("/api/ui/ai/test-connection", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["model_category"] == "live"
    assert captured["source"] is not None
    assert captured["source"]["AI_ENABLED"] == "1"
    assert captured["source"]["AI_BASE_URL"] == "https://example.invalid/v1"
    assert captured["source"]["AI_MODEL"] == "synthetic-dotenv-model"
    assert captured["source"]["AI_API_KEY"] == "synthetic-dotenv-key"
    assert captured["source"]["AI_ALLOWED_HOSTS"] == "example.invalid"


def test_process_env_overrides_dotenv_for_create_client(monkeypatch, tmp_path):
    for key in (
        "AI_ENABLED",
        "AI_BASE_URL",
        "AI_MODEL",
        "AI_API_KEY",
        "AI_ALLOWED_HOSTS",
        "AI_MONTHLY_TOKEN_CAP",
    ):
        monkeypatch.delenv(key, raising=False)

    (tmp_path / ".env").write_text(
        "AI_ENABLED=1\n"
        "AI_BASE_URL=https://example.invalid/v1\n"
        "AI_MODEL=dotenv-model\n"
        "AI_API_KEY=dotenv-key\n"
        "AI_ALLOWED_HOSTS=example.invalid\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("APP_ENV_FILE", str(tmp_path / ".env"))
    monkeypatch.setenv("AI_MODEL", "process-override-model")
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data").mkdir(mode=0o700, exist_ok=True)

    captured = {}

    def capture_create_client(source=None, **_kwargs):
        captured["source"] = source
        return FakeClient()

    monkeypatch.setattr("app.web.ai.create_client", capture_create_client)

    app = create_app(Settings.from_env())
    response = client(app).post("/api/ui/ai/test-connection", json={})
    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert captured["source"] is not None
    assert captured["source"]["AI_MODEL"] == "process-override-model"
    assert captured["source"]["AI_API_KEY"] == "dotenv-key"
