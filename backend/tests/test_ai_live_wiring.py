"""Live wiring tests use only an injected transport with real sockets denied."""

import json
import socket
import sqlite3

import pytest

from app.ai.budget import STATE_FILENAME
from app.ai.client import create_client
from app.ai.transport import ConnectionResponse
from tests.test_ai_routes import analyze_body, api


PUBLIC_IP = "93.184.216.34"


@pytest.fixture(autouse=True)
def deny_sockets(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("real network denied")

    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)


def configured(**changes):
    values = {
        "AI_ENABLED": "1",
        "AI_BASE_URL": "https://example.invalid/v1",
        "AI_MODEL": "synthetic-model",
        "AI_API_KEY": "FAKE_KEY_NEVER_REAL",
        "AI_ALLOWED_HOSTS": "example.invalid",
    }
    values.update(changes)
    return values


class FakeTransport:
    def __init__(self, status=200, content="OK"):
        self.status = status
        self.content = content
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        body = json.dumps({"choices": [{"message": {"content": self.content}}]}).encode()
        return ConnectionResponse(self.status, (body,), PUBLIC_IP, True)


def make_client(transport, values=None):
    return create_client(
        values or configured(),
        resolver=lambda _host: (PUBLIC_IP,),
        connection_factory=transport,
        clock=lambda: 1.0,
    )


def test_disabled_or_invalid_config_creates_no_client_or_transport():
    calls = []

    def forbidden(*_args):
        calls.append(True)
        raise AssertionError("side effect")

    with pytest.raises(AssertionError, match="real network denied"):
        socket.create_connection((PUBLIC_IP, 443))
    assert create_client(
        configured(AI_ENABLED="0"),
        resolver=forbidden,
        connection_factory=forbidden,
    ) is None
    assert create_client(
        configured(AI_MODEL=""),
        resolver=forbidden,
        connection_factory=forbidden,
    ) is None
    assert calls == []


def test_connection_probe_sends_only_fixed_sentence_without_candidate_data():
    transport = FakeTransport()
    client = make_client(transport)
    assert client is not None and client("Reply with the single word OK.") == "OK"
    body = json.loads(transport.requests[0].body)
    assert body["messages"] == [
        {"role": "user", "content": "Reply with the single word OK."}
    ]
    assert "response_format" not in body
    assert "candidate" not in transport.requests[0].body.lower()
    assert "@" not in transport.requests[0].body
    assert transport.requests[0].connect_timeout == 3.0
    assert transport.requests[0].read_timeout == 10.0


def test_synthetic_summary_uses_one_request_through_pipeline(tmp_path, monkeypatch):
    output = json.dumps(
        {
            "summary": "Synthetic skill",
            "evidence": [{"text": "Synthetic"}],
            "confidence": 0.5,
            "uncertainty": "Synthetic uncertainty",
        }
    )
    transport = FakeTransport(content=output)
    live_client = make_client(transport)
    monkeypatch.setattr("app.web.ai.create_client", lambda *a, **k: live_client)
    route, _ = api(tmp_path)
    response = route.post("/api/ui/ai/analyze", json=analyze_body(tmp_path)).json()
    assert response["status"] == "ok"
    assert len(transport.requests) == 2
    assert set(json.loads(transport.requests[0].body)) == {
        "messages", "temperature", "max_tokens", "model", "response_format"
    }
    assert json.loads(transport.requests[0].body)["response_format"] == {"type": "json_object"}
    assert transport.requests[0].connect_timeout == 3.0
    assert transport.requests[0].read_timeout == 60.0


def test_sixty_one_second_analyze_timeout_is_connection_failure_and_releases_budget(
        tmp_path, monkeypatch):
    class Clock:
        value = 1.0

        def __call__(self):
            return self.value

    clock = Clock()

    def delayed_transport(_request):
        clock.value += 61.0
        return ConnectionResponse(200, (b'{}',), PUBLIC_IP, True)

    live_client = create_client(configured(), resolver=lambda _host: (PUBLIC_IP,),
        connection_factory=delayed_transport, clock=clock)
    monkeypatch.setattr("app.web.ai.create_client", lambda *a, **k: live_client)
    route, _ = api(tmp_path)
    response = route.post("/api/ui/ai/analyze", json=analyze_body(tmp_path))
    assert response.json() == {"status": "connection_failed", "result": None}
    with sqlite3.connect(tmp_path / "data" / STATE_FILENAME) as connection:
        statuses = connection.execute("SELECT status FROM audit ORDER BY rowid").fetchall()
        reservations = connection.execute("SELECT count(*) FROM reservations").fetchone()[0]
    assert statuses[-2:] == [("reserved",), ("released",)]
    assert reservations == 0


@pytest.mark.parametrize("failure", ["output", "authentication"])
def test_content_schema_and_authentication_failures_do_not_retry(
    failure, tmp_path, monkeypatch
):
    cases = (
        [
            (200, "not-json"),
            (200, "### Candidate summary\nSynthetic skill"),
            (200, "```json\n" + json.dumps({
                "summary": "Synthetic skill", "evidence": [{"text": "Synthetic"}],
                "confidence": 1, "uncertainty": "Synthetic uncertainty",
            }) + "\n```"),
            (200, json.dumps({
                "summary": "synthetic@example.test",
                "evidence": [],
                "confidence": 0.5,
                "uncertainty": "Synthetic uncertainty",
            })),
        ]
        if failure == "output"
        else [(401, "ignored")]
    )
    for index, (status, content) in enumerate(cases):
        transport = FakeTransport(status=status, content=content)
        live_client = make_client(transport)
        monkeypatch.setattr("app.web.ai.create_client", lambda *a, **k: live_client)
        case_path = tmp_path / str(index)
        route, _ = api(case_path)
        response = route.post("/api/ui/ai/analyze", json=analyze_body(case_path)).json()
        expected = "schema_failure" if failure == "output" else "connection_failed"
        assert response == {"status": expected, "result": None}
        assert len(transport.requests) == 1
