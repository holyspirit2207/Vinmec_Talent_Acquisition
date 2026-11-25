"""Optional OpenAI-compatible client built only from validated process state."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import replace
import http.client
import json
import os
import socket
import ssl
import time

from app.ai.prompt import MAX_TOKENS, TEMPERATURE, PromptRequest
from app.ai.transport import (
    MAX_RESPONSE_BYTES,
    ConnectionFactory,
    ConnectionRequest,
    ConnectionResponse,
    TransportTimeout,
    send_prompt,
)
from app.ai.url_policy import validate_ai_config


_CONNECTION_PROBE = "Reply with the single word OK."


class AIClientError(Exception):
    """Content-free live-client failure."""

    def __init__(self, code: str, *, status_code: int = 0):
        self.status_code = status_code
        super().__init__(code)


def _resolve(host: str) -> tuple[str, ...]:
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    return tuple(item[4][0] for item in answers)


def _stdlib_connection(request: ConnectionRequest) -> ConnectionResponse:
    raw = socket.create_connection((request.ip, request.port), request.connect_timeout)
    try:
        context = ssl.create_default_context()
        secured = context.wrap_socket(raw, server_hostname=request.server_hostname)
        try:
            secured.settimeout(request.read_timeout)
            headers = "".join(f"{name}: {value}\r\n" for name, value in request.headers)
            body = request.body.encode("utf-8")
            secured.sendall(
                f"{request.method} {request.path} HTTP/1.1\r\n{headers}"
                f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode("ascii")
                + body
            )
            response = http.client.HTTPResponse(secured)
            response.begin()
            payload = response.read(MAX_RESPONSE_BYTES + 1)
            return ConnectionResponse(
                response.status, (payload,), secured.getpeername()[0], True
            )
        finally:
            secured.close()
    except TimeoutError:
        raw.close()
        raise TransportTimeout() from None
    except Exception:
        raw.close()
        raise


def create_client(
    environ: Mapping[str, str] | None = None,
    *,
    resolver: Callable[[str], tuple[str, ...]] = _resolve,
    connection_factory: ConnectionFactory | None = None,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[PromptRequest | str], str] | None:
    """Return a live client only after the supplied process configuration validates."""
    source = dict(os.environ if environ is None else environ)
    config = validate_ai_config(source, resolver)
    if not config.enabled:
        return None
    transport = connection_factory or _stdlib_connection

    def call(value: PromptRequest | str) -> str:
        probe = value == _CONNECTION_PROBE
        if probe:
            prompt = PromptRequest(
                "user", _CONNECTION_PROBE, "user", "", TEMPERATURE, MAX_TOKENS
            )
        elif type(value) is PromptRequest:
            prompt = value
        else:
            raise AIClientError("ai_client_refused")

        def configured_transport(request: ConnectionRequest) -> ConnectionResponse:
            body = json.loads(request.body)
            body["model"] = config.model
            if probe:
                body["messages"] = [{"role": "user", "content": _CONNECTION_PROBE}]
            encoded = json.dumps(body, separators=(",", ":"))
            return transport(replace(request, body=encoded))

        result = send_prompt(
            source,
            prompt,
            lambda _host: config.resolved_addresses,
            configured_transport,
            clock,
        )
        if not result.ok:
            raise AIClientError("ai_client_transport", status_code=result.status)
        try:
            decoded = json.loads(result.body)
            content = decoded["choices"][0]["message"]["content"]
            if type(content) is not str:
                raise TypeError
            return content
        except Exception:
            raise AIClientError("ai_client_refused") from None

    return call
