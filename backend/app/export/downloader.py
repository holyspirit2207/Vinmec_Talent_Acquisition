"""Ticketed file download without source API authorization headers."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
from pathlib import Path
import time
from typing import Callable

import httpx

from app.contracts import AttachmentSource, ConnectorError, ErrorInfo, SourceAttachment


@dataclass(frozen=True)
class DownloadPolicy:
    max_attempts: int = 3
    max_ticket_refreshes: int = 2
    base_delay: float = .25


class RequestPacer:
    def __init__(self, requests_per_minute: int = 0, *, clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.interval = 60.0 / requests_per_minute if requests_per_minute > 0 else 0.0
        self.clock, self.sleep, self.next_at = clock, sleep, None

    def wait(self) -> None:
        now = self.clock()
        if self.next_at is not None and now < self.next_at:
            self.sleep(self.next_at - now)
            now = self.clock()
        self.next_at = now + self.interval


class DownloadFailure(Exception):
    def __init__(self, error: ErrorInfo):
        self.error = error
        super().__init__(error.code)


def _error(code: str, *, status: int | None = None, retryable: bool = False) -> ErrorInfo:
    return ErrorInfo(code=code, message=code, http_status=status, retryable=retryable)


class FileDownloader:
    def __init__(self, source: AttachmentSource, *, transport: httpx.BaseTransport | None = None,
                 policy: DownloadPolicy = DownloadPolicy(), sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, pacer: RequestPacer | None = None):
        self.source, self.policy, self.sleep, self.clock = source, policy, sleep, clock
        self.pacer = pacer or RequestPacer(clock=clock, sleep=sleep)
        self.client = httpx.Client(transport=transport, timeout=30.0, follow_redirects=True)

    def download(self, sheet_id: str, item: SourceAttachment, destination: Path) -> tuple[int, str]:
        destination.parent.mkdir(parents=True, exist_ok=True)
        part = destination.with_name(destination.name + ".part")
        part.unlink(missing_ok=True)
        refreshes, attempt = 0, 0
        try:
            while True:
                try:
                    self.pacer.wait()
                    ticket = self.source.get_download_ticket(sheet_id, item.attachment_id)
                except ConnectorError as exc:
                    raise DownloadFailure(exc.error) from exc
                if ticket.expires_at is not None and ticket.expires_at <= datetime.now(timezone.utc):
                    response = None
                    status = 410
                else:
                    try:
                        self.pacer.wait()
                        # Explicit empty headers ensure source Authorization can never cross hosts.
                        response = self.client.get(ticket.url.get_secret_value(), headers={})
                        status = response.status_code
                    except httpx.TimeoutException:
                        response, status = None, None
                if status in {403, 410}:
                    if refreshes >= self.policy.max_ticket_refreshes:
                        raise DownloadFailure(_error("url_expired", status=status, retryable=True))
                    refreshes += 1
                    continue
                if response is None or status >= 500:
                    attempt += 1
                    if attempt >= self.policy.max_attempts:
                        raise DownloadFailure(_error("download_timeout" if response is None else "server_error",
                                                     status=status, retryable=True))
                    delay = self.policy.base_delay * (2 ** (attempt - 1))
                    if response is not None and response.headers.get("Retry-After"):
                        try: delay = max(delay, float(response.headers["Retry-After"]))
                        except ValueError: pass
                    self.sleep(delay)
                    continue
                if status >= 400:
                    raise DownloadFailure(_error("download_failed", status=status))
                digest, size = hashlib.sha256(), 0
                with part.open("wb") as stream:
                    for chunk in response.iter_bytes(1024 * 1024):
                        stream.write(chunk); size += len(chunk); digest.update(chunk)
                if item.size_bytes is not None and size != item.size_bytes:
                    raise DownloadFailure(_error("size_mismatch"))
                part.replace(destination)
                return size, digest.hexdigest()
        except BaseException:
            part.unlink(missing_ok=True)
            raise
