from dataclasses import FrozenInstanceError, fields, is_dataclass
import json
import socket
import sqlite3
import time
from types import MappingProxyType, SimpleNamespace

import pytest

from app.ai.prompt import MAX_TOKENS, SYSTEM_PROMPT, TEMPERATURE, PromptRequest
from app.ai.batch import BatchManager
from app.ai.budget import STATE_FILENAME
from app.ai.client import AIClientError, create_client
from app.config import Settings
from app.upload.store import UploadStore
import app.web.ai as ai_web
import app.ai.transport as transport
from app.ai.transport import (
    MAX_ATTEMPTS,
    MAX_RESPONSE_BYTES,
    ConnectionResponse,
    TransportPolicy,
    TransportResult,
    TransportTimeout,
    send_prompt,
)
from tests.test_ai_routes import analyze_body, api


PUBLIC_IP = "93.184.216.34"
PUBLIC_IP_V6 = "2606:2800:220:1:248:1893:25c8:1946"


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("real network denied")

    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)


def configured(**overrides):
    values = {
        "AI_ENABLED": "1",
        "AI_BASE_URL": "https://example.invalid/v1",
        "AI_MODEL": "synthetic-model",
        "AI_API_KEY": "FAKE_KEY_NEVER_REAL",
        "AI_ALLOWED_HOSTS": "example.invalid",
    }
    values.update(overrides)
    return values


def prompt():
    return PromptRequest(
        "system", SYSTEM_PROMPT, "user", "synthetic payload", TEMPERATURE, MAX_TOKENS
    )


class FakeClock:
    def __init__(self):
        self.value = 10.0
        self.calls = 0

    def __call__(self):
        self.calls += 1
        return self.value


class FakeFactory:
    def __init__(self, responses, clock=None):
        self.responses = list(responses)
        self.requests = []
        self.clock = clock

    def __call__(self, request):
        self.requests.append(request)
        item = self.responses.pop(0)
        if callable(item):
            return item()
        return item


def response(status=200, body=(b'{"ok":true}',), peer=PUBLIC_IP, tls=True):
    return ConnectionResponse(status, body, peer, tls)


def invoke(addresses=(PUBLIC_IP,), responses=None, values=None, given_prompt=None, clock=None):
    resolver_calls = []

    def resolver(host):
        resolver_calls.append(host)
        return addresses

    fake_clock = clock or FakeClock()
    factory = FakeFactory(responses or [response()], fake_clock)
    result = send_prompt(
        values or configured(), given_prompt or prompt(), resolver, factory, fake_clock
    )
    return result, resolver_calls, factory, fake_clock


@pytest.mark.parametrize(
    "values",
    [
        configured(AI_ENABLED="0"),
        configured(AI_BASE_URL="http://example.invalid/v1"),
        configured(AI_ALLOWED_HOSTS="other.invalid"),
        configured(AI_API_KEY=""),
    ],
)
def test_disabled_or_invalid_config_has_no_injected_side_effects(values):
    calls = []

    def forbidden(*_args):
        calls.append(True)
        raise AssertionError

    result = send_prompt(values, prompt(), forbidden, forbidden, forbidden)
    assert result == TransportResult()
    assert calls == []


def test_benign_request_resolves_once_and_pins_ip_with_host_sni_and_fixed_target():
    result, resolver_calls, factory, _ = invoke(addresses=(PUBLIC_IP, PUBLIC_IP_V6))
    assert result.ok is True
    assert resolver_calls == ["example.invalid"]
    request = factory.requests[0]
    assert (request.ip, request.server_hostname) == (PUBLIC_IP, "example.invalid")
    assert (request.method, request.path) == ("POST", "/v1/chat/completions")
    assert request.tls_verify is True
    assert request.connect_timeout > 0 and request.read_timeout > 0
    assert ("Host", "example.invalid") in request.headers
    assert ("Authorization", "Bearer FAKE_KEY_NEVER_REAL") in request.headers
    assert __import__("json").loads(request.body)["response_format"] == {"type": "json_object"}
    assert set(__import__("json").loads(request.body)) == {
        "messages", "temperature", "max_tokens", "response_format"
    }


@pytest.mark.parametrize(
    "bad",
    [
        "127.0.0.1", "10.0.0.1", "169.254.169.254", "224.0.0.1",
        "240.0.0.1", "0.0.0.0", "::1", "fc00::1", "fe80::1", "ff02::1",
        "::", "::ffff:127.0.0.1", "::ffff:10.0.0.1", "2130706433",
        "0177.0.0.1", "0x7f.0.0.1", "127.1", "not-an-ip",
    ],
)
def test_every_hostile_or_alternate_address_refuses_before_connect(bad):
    result, resolver_calls, factory, clock = invoke(addresses=(PUBLIC_IP, bad))
    assert result == TransportResult()
    assert resolver_calls == ["example.invalid"]
    assert factory.requests == []
    assert clock.calls == 0


def test_rebinding_trap_cannot_trigger_second_resolution():
    calls = 0

    def resolver(_host):
        nonlocal calls
        calls += 1
        if calls > 1:
            raise AssertionError("second resolution")
        return (PUBLIC_IP,)

    factory = FakeFactory([response()])
    result = send_prompt(configured(), prompt(), resolver, factory, FakeClock())
    assert result.ok and calls == 1 and factory.requests[0].ip == PUBLIC_IP


@pytest.mark.parametrize("status", [300, 301, 302, 303, 307, 308, 399])
def test_all_redirects_refuse_without_following(status, monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9999")
    monkeypatch.setenv("NO_PROXY", "")
    result, _, factory, _ = invoke(responses=[response(status, (b"Location: private",))])
    assert result == TransportResult()
    assert len(factory.requests) == 1


@pytest.mark.parametrize("status", [400, 401, 403, 404, 422])
def test_other_4xx_never_retry(status):
    result, _, factory, _ = invoke(responses=[response(status)])
    assert result == TransportResult()
    assert len(factory.requests) == 1


@pytest.mark.parametrize("status", [500, 502, 503, 599])
def test_retryable_statuses_stop_at_immutable_cap(status):
    result, _, factory, _ = invoke(responses=[response(status)] * MAX_ATTEMPTS)
    assert result == TransportResult()
    assert len(factory.requests) == MAX_ATTEMPTS


def test_429_is_preserved_without_transport_retry():
    result, _, factory, _ = invoke(responses=[response(429), response()])
    assert result == TransportResult(False, 429, b"", "ai_transport_refused")
    assert len(factory.requests) == 1


def test_client_raises_429_from_real_transport_path():
    factory = FakeFactory([response(429), response()])
    client = create_client(configured(), resolver=lambda _host: (PUBLIC_IP,),
        connection_factory=factory, clock=FakeClock())
    with pytest.raises(AIClientError) as caught:
        client(prompt())
    assert caught.value.status_code == 429
    assert len(factory.requests) == 1


def test_injected_timeouts_retry_but_tls_and_peer_failures_do_not():
    def timeout():
        raise TransportTimeout()

    result, _, factory, _ = invoke(responses=[timeout] * MAX_ATTEMPTS)
    assert result == TransportResult() and len(factory.requests) == MAX_ATTEMPTS
    for bad in (response(peer=PUBLIC_IP_V6), response(tls=False)):
        result, _, factory, _ = invoke(responses=[bad, response()])
        assert result == TransportResult() and len(factory.requests) == 1


def test_slow_oversized_and_malformed_responses_refuse_without_retry():
    clock = FakeClock()

    def slow():
        clock.value += 61
        return response()

    cases = [
        ([slow], clock),
        ([response(body=(b"x" * (MAX_RESPONSE_BYTES + 1),))], None),
        ([object()], None),
        ([ConnectionResponse(True, (b"x",), PUBLIC_IP, True)], None),
        ([response(body=("not-bytes",))], None),
    ]
    for responses, selected_clock in cases:
        result, _, factory, _ = invoke(responses=responses, clock=selected_clock)
        assert result == TransportResult() and len(factory.requests) == 1


@pytest.mark.parametrize(("elapsed", "accepted"), [(30.0, True), (61.0, False)])
def test_generation_total_timeout_accepts_thirty_seconds_and_refuses_sixty_one(
        elapsed, accepted):
    clock = FakeClock()

    def delayed():
        clock.value += elapsed
        return response()

    result, _, factory, _ = invoke(responses=[delayed], clock=clock)
    assert result.ok is accepted
    assert len(factory.requests) == 1
    assert factory.requests[0].connect_timeout == 3.0
    assert factory.requests[0].read_timeout == 60.0


@pytest.mark.parametrize(("elapsed", "accepted"), [(9.0, True), (11.0, False)])
def test_connection_probe_keeps_short_total_timeout(elapsed, accepted):
    clock = FakeClock()

    def delayed():
        clock.value += elapsed
        return response()

    probe = PromptRequest(
        "user", "Reply with the single word OK.", "user", "", TEMPERATURE, MAX_TOKENS
    )
    result, _, factory, _ = invoke(
        responses=[delayed], given_prompt=probe, clock=clock
    )
    assert result.ok is accepted
    assert len(factory.requests) == 1
    assert factory.requests[0].connect_timeout == 3.0
    assert factory.requests[0].read_timeout == 10.0


def test_invalid_prompt_and_internal_failure_are_content_free_and_do_not_connect(caplog):
    result, _, factory, _ = invoke(given_prompt=object())
    assert result == TransportResult() and factory.requests == []

    def secret_failure():
        raise RuntimeError("FAKE_KEY_NEVER_REAL https://example.invalid private-body")

    result, _, factory, _ = invoke(responses=[secret_failure])
    rendered = f"{result!s} {result!r} {factory.requests[0]!s} {caplog.text}"
    assert rendered == "TransportResult(refused) TransportResult(refused) ConnectionRequest(redacted) "
    for secret in ("FAKE_KEY_NEVER_REAL", "example.invalid", PUBLIC_IP, "private-body"):
        assert secret not in rendered


def test_results_and_factory_values_are_deeply_immutable_scalars_or_tuples():
    result, _, factory, _ = invoke()
    assert all(isinstance(value, (bool, int, bytes, str)) for value in result.__getstate__())
    assert all(isinstance(value, (bool, int, float, str, tuple)) for value in factory.requests[0].__getstate__())
    with pytest.raises((FrozenInstanceError, AttributeError)):
        result.body = b"changed"


def _assert_scalar_tuple_tree(value):
    forbidden = (dict, list, set, MappingProxyType)
    assert not isinstance(value, forbidden)
    if isinstance(value, tuple):
        for item in value:
            _assert_scalar_tuple_tree(item)
        return
    if is_dataclass(value) and not isinstance(value, type):
        for field in fields(value):
            _assert_scalar_tuple_tree(getattr(value, field.name))
        return
    assert isinstance(value, (bool, int, float, str, bytes, type(None)))


def test_policy_request_response_and_result_have_only_recursive_scalar_tuple_state():
    policy = transport._snapshot_policy()
    result, _, factory, _ = invoke()
    values = (policy, factory.requests[0], response(), result)
    for value in values:
        _assert_scalar_tuple_tree(value)
    assert isinstance(policy, TransportPolicy)


def test_inflight_policy_snapshots_every_behavior_constant(monkeypatch):
    original_policy = transport._snapshot_policy()
    requests = []

    replacements = {
        "TRANSPORT_REFUSED": "changed",
        "REQUEST_METHOD": "DELETE",
        "REQUEST_PATH": "/changed",
        "CONNECT_TIMEOUT_SECONDS": -1.0,
        "READ_TIMEOUT_SECONDS": -1.0,
        "PROBE_READ_TIMEOUT_SECONDS": -1.0,
        "MAX_RESPONSE_BYTES": 0,
        "MAX_ATTEMPTS": 1,
        "TLS_VERIFY_REQUIRED": False,
        "RETRY_STATUSES": (),
        "REDIRECT_STATUSES": (),
        "SUCCESS_STATUSES": (),
        "HOST_HEADER": "Changed-Host",
        "AUTHORIZATION_HEADER": "Changed-Authorization",
        "AUTHORIZATION_PREFIX": "Changed ",
        "CONTENT_TYPE_HEADER": "Changed-Type",
        "JSON_CONTENT_TYPE": "changed/type",
        "JSON_SEPARATORS": (";", "="),
    }

    def resolver(_host):
        return (PUBLIC_IP,)

    responses = [response(500), response()]

    def factory(request):
        requests.append(request)
        if len(requests) == 1:
            for name, value in replacements.items():
                monkeypatch.setattr(transport, name, value)
        return responses.pop(0)

    result = send_prompt(configured(), prompt(), resolver, factory, FakeClock())
    assert result.ok is True
    assert len(requests) == 2
    assert requests[0] is requests[1]
    request = requests[0]
    objects = (original_policy, request, result)
    snapshots = tuple(
        tuple(getattr(value, field.name) for field in fields(value)) for value in objects
    )
    for name, value in replacements.items():
        changed_again = not value if isinstance(value, bool) else f"{value!s}-again"
        monkeypatch.setattr(transport, name, changed_again)
    assert snapshots == tuple(
        tuple(getattr(value, field.name) for field in fields(value)) for value in objects
    )
    assert request.method == original_policy.method
    assert request.path == original_policy.path
    assert request.connect_timeout == original_policy.connect_timeout
    assert request.read_timeout == original_policy.read_timeout
    assert request.tls_verify is original_policy.tls_verify
    assert request.headers == (
        (original_policy.host_header, "example.invalid"),
        (
            original_policy.authorization_header,
            f"{original_policy.authorization_prefix}FAKE_KEY_NEVER_REAL",
        ),
        (original_policy.content_type_header, original_policy.json_content_type),
    )
    assert result == TransportResult(True, 200, b'{"ok":true}', "")
    for value in (original_policy, request, result):
        _assert_scalar_tuple_tree(value)


class SequenceTransport:
    def __init__(self, outcomes):
        self.outcomes = iter(outcomes)
        self.requests = []

    def __call__(self, request):
        self.requests.append(request)
        status, content = next(self.outcomes)
        body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()
        return ConnectionResponse(status, (body,), PUBLIC_IP, True)


def _live_client(outcomes):
    factory = SequenceTransport(outcomes)
    client = create_client(configured(), resolver=lambda _host: (PUBLIC_IP,),
        connection_factory=factory, clock=lambda: 1.0)
    return client, factory


def _wait(job):
    for _ in range(500):
        if not job.running:
            return
        time.sleep(.005)
    raise AssertionError("AI job did not finish")


def test_real_429_reaches_analyze_candidate_and_batch_retry(tmp_path):
    summary = json.dumps({"summary": "Synthetic skill",
        "evidence": [{"text": "Synthetic"}], "confidence": .5,
        "uncertainty": "Synthetic uncertainty"})
    client, factory = _live_client([(429, ""), (200, summary), (200, "{}")])
    api(tmp_path, fake=client, cap=100_000)
    request = analyze_body(tmp_path)
    settings = Settings(data_dir=tmp_path / "data", ai_enabled=True)
    store = UploadStore(settings.data_dir)

    class Budget:
        def reserve(self, *_args):
            return SimpleNamespace(ok=True, reservation="synthetic-reservation")

        def finish(self, *_args):
            return SimpleNamespace(ok=True)

    pauses = []
    manager = BatchManager(pause=pauses.append)
    job = manager.start(request["upload_id"], (request["candidate_id"],),
        lambda code: ai_web._analyze_candidate(request["upload_id"], code, settings,
            Budget(), lambda: client)[0], store)
    _wait(job)
    assert job.statuses[request["candidate_id"]] == {"status": "ok"}
    assert len(factory.requests) == 3
    assert sum(pauses) == pytest.approx(10)
    assert max(pauses) <= .1


@pytest.mark.parametrize(("outcomes", "reason", "committed"), [
    ([(429, ""), (200, json.dumps({"verdict": "no_match", "reason": "Không có",
        "quotes": []}))], "Không có", 1),
    ([(429, ""), (429, ""), (429, "")], "rate_limited", 0),
])
def test_real_429_scan_retry_and_budget_accounting(
        tmp_path, monkeypatch, outcomes, reason, committed):
    client, factory = _live_client(outcomes)
    route, _budget = api(tmp_path, fake=client, cap=100_000)
    request = analyze_body(tmp_path)
    pauses = []
    manager = BatchManager(pause=pauses.append)
    monkeypatch.setattr(ai_web, "_batch_manager", manager)
    started = route.post("/api/ui/ai/list-chat/scan", json={
        "session_id": request["upload_id"], "question": "Ai có kỹ năng Synthetic?",
        "history": [], "codes": [request["candidate_id"]], "confirmed": True}).json()
    job = manager.jobs[started["job_id"]]
    _wait(job)
    result = BatchManager.view(job)["results"][request["candidate_id"]]
    assert result["reason"] == reason
    assert len(factory.requests) == len(outcomes)
    with sqlite3.connect(tmp_path / "data" / STATE_FILENAME) as connection:
        reservations = connection.execute("SELECT count(*) FROM reservations").fetchone()[0]
        monthly = connection.execute(
            "SELECT calls, tokens FROM counters WHERE window LIKE 'm:%'").fetchone()
        committed_tokens = connection.execute(
            "SELECT coalesce(sum(token_count), 0) FROM audit WHERE status='committed'").fetchone()[0]
        statuses = [row[0] for row in connection.execute(
            "SELECT status FROM audit WHERE status IN ('committed', 'released', 'refused')")]
    assert reservations == 0
    assert monthly == (committed, committed_tokens)
    assert statuses.count("committed") == committed
    assert statuses.count("released") == len(outcomes) - committed
    assert "refused" not in statuses
    assert sum(pauses) == pytest.approx(10 if committed else 40)
