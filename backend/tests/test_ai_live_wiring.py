"""Live wiring tests use only an injected transport with real sockets denied."""

import json
import socket

import pytest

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
    assert "candidate" not in transport.requests[0].body.lower()
    assert "@" not in transport.requests[0].body


def test_synthetic_summary_uses_one_request_through_pipeline(tmp_path, monkeypatch):
    output = json.dumps(
        {
            "summary": "Synthetic skill",
            "evidence": [{"text": "Synthetic", "start": 0, "end": 9}],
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
    assert len(transport.requests) == 1
    assert set(json.loads(transport.requests[0].body)) == {
        "messages", "temperature", "max_tokens", "model"
    }


@pytest.mark.parametrize("failure", ["output", "authentication"])
def test_content_schema_and_authentication_failures_do_not_retry(
    failure, tmp_path, monkeypatch
):
    cases = (
        [
            (200, "not-json"),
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
