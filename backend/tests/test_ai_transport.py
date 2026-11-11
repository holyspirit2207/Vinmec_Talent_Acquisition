from dataclasses import FrozenInstanceError
import socket

import pytest

from app.ai.prompt import MAX_TOKENS, SYSTEM_PROMPT, TEMPERATURE, PromptRequest
from app.ai.transport import (
    MAX_ATTEMPTS,
    MAX_RESPONSE_BYTES,
    ConnectionResponse,
    TransportResult,
    TransportTimeout,
    send_prompt,
)


PUBLIC_IP = "93.184.216.34"
PUBLIC_IP_V6 = "2606:2800:220:1:248:1893:25c8:1946"


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("real network denied")

    monkeypatch.setattr(socket, "socket", denied)
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket, "getaddrinfo", denied)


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
    assert set(__import__("json").loads(request.body)) == {
        "messages", "temperature", "max_tokens"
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


@pytest.mark.parametrize("status", [429, 500, 502, 503, 599])
def test_retryable_statuses_stop_at_immutable_cap(status):
    result, _, factory, _ = invoke(responses=[response(status)] * MAX_ATTEMPTS)
    assert result == TransportResult()
    assert len(factory.requests) == MAX_ATTEMPTS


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
        clock.value += 11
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
