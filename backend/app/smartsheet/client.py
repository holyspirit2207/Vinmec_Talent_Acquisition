"""A narrowly allowlisted, retrying, read-only HTTP client."""

from __future__ import annotations

from dataclasses import dataclass
import random
import re
import time
from typing import Callable
from urllib.parse import urlsplit

import httpx

from app.contracts import ConnectorError
from .errors import failure

BASE_URLS = {"us": "https://api.smartsheet.com/2.0", "eu": "https://api.smartsheet.eu/2.0"}
_PATHS = tuple(re.compile(p) for p in (
    r"/sheets/[^/]+",
    r"/sheets/[^/]+/rows/[^/]+/attachments",
    r"/sheets/[^/]+/attachments",
    r"/sheets/[^/]+/attachments/[^/]+",
))


@dataclass(frozen=True)
class RetryPolicy:
    max_attempts: int = 3
    max_total_wait: float = 10.0
    max_retry_after: float = 5.0
    base_delay: float = 0.25


class GuardedTransport(httpx.BaseTransport):
    """Reject writes before dispatching to the injected transport."""

    def __init__(self, inner: httpx.BaseTransport):
        self.inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        if request.method not in {"GET", "HEAD"}:
            raise failure("write_blocked")
        return self.inner.handle_request(request)


class ReadOnlyClient:
    def __init__(self, *, region: str, token: str, transport: httpx.BaseTransport | None = None,
                 retry: RetryPolicy = RetryPolicy(), sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic,
                 jitter: Callable[[], float] = random.random):
        if region not in BASE_URLS:
            raise failure("unsupported_region")
        self.base_url = BASE_URLS[region]
        self._host = urlsplit(self.base_url).hostname
        self._retry, self._sleep, self._clock, self._jitter = retry, sleep, clock, jitter
        inner = transport or httpx.HTTPTransport()
        self._client = httpx.Client(
            transport=GuardedTransport(inner), timeout=15.0,
            trust_env=False, follow_redirects=False,
        )
        self._token = token

    @staticmethod
    def _allowed(path: str) -> bool:
        return any(pattern.fullmatch(path) for pattern in _PATHS)

    def get(self, path: str, *, params: dict[str, object] | None = None) -> dict:
        if not path.startswith("/") or not self._allowed(path):
            raise failure("write_blocked")
        url = self.base_url + path
        if urlsplit(url).hostname != self._host:
            raise failure("write_blocked")
        started, waited = self._clock(), 0.0
        last_status = None
        for attempt in range(1, self._retry.max_attempts + 1):
            try:
                response = self._client.get(url, params=params,
                    headers={"Authorization": f"Bearer {self._token}"})
            except ConnectorError:
                raise
            except httpx.TimeoutException:
                response, transport_code = None, "timeout"
            except httpx.NetworkError:
                response, transport_code = None, "network"
            if response is not None and response.status_code < 400:
                try:
                    body = response.json()
                except (ValueError, TypeError):
                    raise failure("invalid_response", status=response.status_code)
                if not isinstance(body, dict):
                    raise failure("invalid_response", status=response.status_code)
                return body
            status = response.status_code if response is not None else None
            last_status = status
            direct = {401: "auth_invalid", 403: "forbidden", 404: "not_found"}
            if status in direct:
                raise failure(direct[status], status=status)
            retryable = response is None or status == 429 or (status is not None and status >= 500)
            if not retryable:
                raise failure("invalid_response", status=status)
            code = ("rate_limited" if status == 429 else
                    "server_error" if response is not None else transport_code)
            if attempt == self._retry.max_attempts:
                raise failure(code, status=status, retryable=True)
            if status == 429:
                raw = response.headers.get("Retry-After", "0")
                try: delay = min(max(float(raw), 0.0), self._retry.max_retry_after)
                except ValueError: delay = 0.0
            else:
                delay = self._retry.base_delay * (2 ** (attempt - 1)) * self._jitter()
            if waited + delay > self._retry.max_total_wait or self._clock() - started + delay > self._retry.max_total_wait:
                raise failure(code, status=last_status, retryable=True)
            self._sleep(delay)
            waited += delay
        raise failure("server_error", status=last_status, retryable=True)
