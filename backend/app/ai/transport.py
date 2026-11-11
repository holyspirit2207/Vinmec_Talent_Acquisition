"""Pinned-IP, fake-connection-only AI transport (AI-EG-04..06, AI-EG-08)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
import json
from typing import Final
from urllib.parse import urlsplit

from app.ai.prompt import PromptRequest
from app.ai.url_policy import AIConfig, _safe_address, validate_ai_config


TRANSPORT_REFUSED: Final = "ai_transport_refused"
REQUEST_PATH: Final = "/v1/chat/completions"
CONNECT_TIMEOUT_SECONDS: Final = 3.0
READ_TIMEOUT_SECONDS: Final = 10.0
MAX_RESPONSE_BYTES: Final = 1_000_000
MAX_ATTEMPTS: Final = 3


class TransportTimeout(Exception):
    """Content-free timeout signal for injected connection factories."""

    def __init__(self) -> None:
        super().__init__(TRANSPORT_REFUSED)


@dataclass(frozen=True, slots=True, repr=False)
class ConnectionRequest:
    """Complete immutable instruction passed only to the injected factory."""

    ip: str
    port: int
    server_hostname: str
    method: str
    path: str
    headers: tuple[tuple[str, str], ...]
    body: str
    connect_timeout: float
    read_timeout: float
    tls_verify: bool

    def __repr__(self) -> str:
        return "ConnectionRequest(redacted)"

    __str__ = __repr__


@dataclass(frozen=True, slots=True, repr=False)
class ConnectionResponse:
    """Scalar/tuple-only response supplied by an injected fake factory."""

    status: int
    body_chunks: tuple[bytes, ...]
    peer_ip: str
    tls_verified: bool

    def __repr__(self) -> str:
        return "ConnectionResponse(redacted)"

    __str__ = __repr__


@dataclass(frozen=True, slots=True, repr=False)
class TransportResult:
    """Immutable success or one fixed, content-free refusal."""

    ok: bool = False
    status: int = 0
    body: bytes = b""
    refusal: str = TRANSPORT_REFUSED

    def __repr__(self) -> str:
        return "TransportResult(ok)" if self.ok else "TransportResult(refused)"

    __str__ = __repr__


Resolver = Callable[[str], tuple[str, ...]]
ConnectionFactory = Callable[[ConnectionRequest], ConnectionResponse]
Clock = Callable[[], float]


def _refused() -> TransportResult:
    return TransportResult()


def _prompt_body(prompt: object) -> str | None:
    if type(prompt) is not PromptRequest:
        return None
    try:
        copied = {
            "messages": prompt["messages"],
            "temperature": prompt["temperature"],
            "max_tokens": prompt["max_tokens"],
        }
        return json.dumps(copied, ensure_ascii=True, separators=(",", ":"))
    except Exception:
        return None


def _request(config: AIConfig, prompt: PromptRequest, pinned_ip: str) -> ConnectionRequest | None:
    body = _prompt_body(prompt)
    if body is None:
        return None
    parsed = urlsplit(config.base_url)
    host = parsed.hostname
    if host is None:
        return None
    port = parsed.port or 443
    authority = host if port == 443 else f"{host}:{port}"
    return ConnectionRequest(
        ip=pinned_ip,
        port=port,
        server_hostname=host,
        method="POST",
        path=REQUEST_PATH,
        headers=(
            ("Host", authority),
            ("Authorization", f"Bearer {config.api_key}"),
            ("Content-Type", "application/json"),
        ),
        body=body,
        connect_timeout=CONNECT_TIMEOUT_SECONDS,
        read_timeout=READ_TIMEOUT_SECONDS,
        tls_verify=True,
    )


def send_prompt(
    environ: Mapping[str, str],
    prompt: PromptRequest,
    resolver: Resolver,
    connection_factory: ConnectionFactory,
    clock: Clock,
) -> TransportResult:
    """Send through one injected, pinned connection or return a fixed refusal."""
    try:
        config = validate_ai_config(environ, resolver)
        if not config.enabled or type(config.resolved_addresses) is not tuple:
            return _refused()

        # Revalidate every answer at this trust boundary, including the selected IP.
        checked = tuple(_safe_address(value) for value in config.resolved_addresses)
        if not checked or any(value is None for value in checked):
            return _refused()
        pinned_ip = checked[0]
        if pinned_ip is None or _safe_address(pinned_ip) != pinned_ip:
            return _refused()
        request = _request(config, prompt, pinned_ip)
        if request is None:
            return _refused()

        for attempt in range(MAX_ATTEMPTS):
            if _safe_address(request.ip) != pinned_ip:
                return _refused()
            started = clock()
            try:
                response = connection_factory(request)
            except TransportTimeout:
                if attempt + 1 == MAX_ATTEMPTS:
                    return _refused()
                continue
            if type(response) is not ConnectionResponse or clock() - started > READ_TIMEOUT_SECONDS:
                return _refused()
            if (
                type(response.status) is not int
                or type(response.body_chunks) is not tuple
                or type(response.peer_ip) is not str
                or response.peer_ip != pinned_ip
                or response.tls_verified is not True
            ):
                return _refused()
            if 300 <= response.status <= 399:
                return _refused()
            if response.status == 429 or 500 <= response.status <= 599:
                if attempt + 1 == MAX_ATTEMPTS:
                    return _refused()
                continue
            if not 200 <= response.status <= 299:
                return _refused()
            if any(type(chunk) is not bytes for chunk in response.body_chunks):
                return _refused()
            if sum(len(chunk) for chunk in response.body_chunks) > MAX_RESPONSE_BYTES:
                return _refused()
            return TransportResult(True, response.status, b"".join(response.body_chunks), "")
        return _refused()
    except Exception:
        return _refused()
