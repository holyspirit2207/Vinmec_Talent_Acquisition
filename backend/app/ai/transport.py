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
REQUEST_METHOD: Final = "POST"
REQUEST_PATH: Final = "/v1/chat/completions"
CONNECT_TIMEOUT_SECONDS: Final = 3.0
READ_TIMEOUT_SECONDS: Final = 60.0
PROBE_READ_TIMEOUT_SECONDS: Final = 10.0
MAX_RESPONSE_BYTES: Final = 1_000_000
MAX_ATTEMPTS: Final = 3
TLS_VERIFY_REQUIRED: Final = True
RETRY_STATUSES: Final = (429, *range(500, 600))
REDIRECT_STATUSES: Final = tuple(range(300, 400))
SUCCESS_STATUSES: Final = tuple(range(200, 300))
HOST_HEADER: Final = "Host"
AUTHORIZATION_HEADER: Final = "Authorization"
AUTHORIZATION_PREFIX: Final = "Bearer "
CONTENT_TYPE_HEADER: Final = "Content-Type"
JSON_CONTENT_TYPE: Final = "application/json"
JSON_SEPARATORS: Final = (",", ":")


class TransportTimeout(Exception):
    """Content-free timeout signal for injected connection factories."""


@dataclass(frozen=True, slots=True, repr=False)
class TransportPolicy:
    """One scalar/tuple-only snapshot of every transport behavior constant."""

    refusal: str
    method: str
    path: str
    connect_timeout: float
    read_timeout: float
    probe_read_timeout: float
    max_response_bytes: int
    max_attempts: int
    tls_verify: bool
    retry_statuses: tuple[int, ...]
    redirect_statuses: tuple[int, ...]
    success_statuses: tuple[int, ...]
    host_header: str
    authorization_header: str
    authorization_prefix: str
    content_type_header: str
    json_content_type: str
    json_separators: tuple[str, str]

    def __repr__(self) -> str:
        return "TransportPolicy(redacted)"

    __str__ = __repr__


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


def _snapshot_policy() -> TransportPolicy:
    return TransportPolicy(
        TRANSPORT_REFUSED,
        REQUEST_METHOD,
        REQUEST_PATH,
        CONNECT_TIMEOUT_SECONDS,
        READ_TIMEOUT_SECONDS,
        PROBE_READ_TIMEOUT_SECONDS,
        MAX_RESPONSE_BYTES,
        MAX_ATTEMPTS,
        TLS_VERIFY_REQUIRED,
        tuple(RETRY_STATUSES),
        tuple(REDIRECT_STATUSES),
        tuple(SUCCESS_STATUSES),
        HOST_HEADER,
        AUTHORIZATION_HEADER,
        AUTHORIZATION_PREFIX,
        CONTENT_TYPE_HEADER,
        JSON_CONTENT_TYPE,
        tuple(JSON_SEPARATORS),
    )


def _refused(policy: TransportPolicy, status: int = 0) -> TransportResult:
    return TransportResult(False, status, b"", policy.refusal)


def _prompt_body(prompt: object, policy: TransportPolicy) -> str | None:
    if type(prompt) is not PromptRequest:
        return None
    try:
        copied = {
            "messages": prompt["messages"],
            "temperature": prompt["temperature"],
            "max_tokens": prompt["max_tokens"],
        }
        return json.dumps(copied, ensure_ascii=True, separators=policy.json_separators)
    except Exception:
        return None


def _request(
    config: AIConfig,
    prompt: PromptRequest,
    pinned_ip: str,
    policy: TransportPolicy,
) -> ConnectionRequest | None:
    body = _prompt_body(prompt, policy)
    if body is None:
        return None
    parsed = urlsplit(config.base_url)
    host = parsed.hostname
    if host is None:
        return None
    port = parsed.port or 443
    authority = host if port == 443 else f"{host}:{port}"
    messages = prompt["messages"]
    probe = messages == [
        {"role": "user", "content": "Reply with the single word OK."},
        {"role": "user", "content": ""},
    ]
    if not probe:
        payload = json.loads(body)
        payload["response_format"] = {"type": "json_object"}
        body = json.dumps(payload, ensure_ascii=True, separators=policy.json_separators)
    return ConnectionRequest(
        ip=pinned_ip,
        port=port,
        server_hostname=host,
        method=policy.method,
        path=policy.path,
        headers=(
            (policy.host_header, authority),
            (
                policy.authorization_header,
                f"{policy.authorization_prefix}{config.api_key}",
            ),
            (policy.content_type_header, policy.json_content_type),
        ),
        body=body,
        connect_timeout=policy.connect_timeout,
        read_timeout=policy.probe_read_timeout if probe else policy.read_timeout,
        tls_verify=policy.tls_verify,
    )


def send_prompt(
    environ: Mapping[str, str],
    prompt: PromptRequest,
    resolver: Resolver,
    connection_factory: ConnectionFactory,
    clock: Clock,
) -> TransportResult:
    """Send through one injected, pinned connection or return a fixed refusal."""
    policy = _snapshot_policy()
    try:
        config = validate_ai_config(environ, resolver)
        if not config.enabled or type(config.resolved_addresses) is not tuple:
            return _refused(policy)

        # Revalidate every answer at this trust boundary, including the selected IP.
        checked = tuple(_safe_address(value) for value in config.resolved_addresses)
        if not checked or any(value is None for value in checked):
            return _refused(policy)
        pinned_ip = checked[0]
        if pinned_ip is None or _safe_address(pinned_ip) != pinned_ip:
            return _refused(policy)
        request = _request(config, prompt, pinned_ip, policy)
        if request is None:
            return _refused(policy)

        for attempt in range(policy.max_attempts):
            if _safe_address(request.ip) != pinned_ip:
                return _refused(policy)
            started = clock()
            try:
                response = connection_factory(request)
            except TransportTimeout:
                if attempt + 1 == policy.max_attempts:
                    return _refused(policy)
                continue
            if type(response) is not ConnectionResponse or clock() - started > request.read_timeout:
                return _refused(policy)
            if (
                type(response.status) is not int
                or type(response.body_chunks) is not tuple
                or type(response.peer_ip) is not str
                or response.peer_ip != pinned_ip
                or response.tls_verified is not True
            ):
                return _refused(policy)
            if response.status in policy.redirect_statuses:
                return _refused(policy)
            if response.status == 429:
                return _refused(policy, response.status)
            if response.status in policy.retry_statuses:
                if attempt + 1 == policy.max_attempts:
                    return _refused(policy)
                continue
            if response.status not in policy.success_statuses:
                return _refused(policy)
            if any(type(chunk) is not bytes for chunk in response.body_chunks):
                return _refused(policy)
            if sum(len(chunk) for chunk in response.body_chunks) > policy.max_response_bytes:
                return _refused(policy)
            return TransportResult(True, response.status, b"".join(response.body_chunks), "")
        return _refused(policy)
    except Exception:
        return _refused(policy)
