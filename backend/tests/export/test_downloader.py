import hashlib
import httpx
import pytest
from datetime import datetime, timedelta, timezone

from app.export.downloader import DownloadFailure, DownloadPolicy, FileDownloader
from tests.export.fakes import TicketSource, attachment, snapshot


class PartAwareStream(httpx.SyncByteStream):
    def __init__(self, part): self.part = part
    def __iter__(self):
        assert self.part.exists(), "response was buffered before the .part stream opened"
        yield b"chunk-1"; yield b"chunk-2"


class InterruptedStream(httpx.SyncByteStream):
    def __iter__(self):
        yield b"partial"
        raise httpx.ReadError("interrupted")


def test_download_has_no_authorization_and_hashes(tmp_path):
    seen = []
    def handler(request):
        seen.append(request); return httpx.Response(200, content=b"abc")
    source = TicketSource()
    result = FileDownloader(source, transport=httpx.MockTransport(handler)).download("sheet", attachment(1, "r"), tmp_path / "x")
    assert result == (3, hashlib.sha256(b"abc").hexdigest())
    assert "authorization" not in seen[0].headers


def test_refresh_retry_failure_and_part_cleanup(tmp_path):
    calls = 0
    def handler(request):
        nonlocal calls; calls += 1
        return httpx.Response(403 if calls < 2 else 200, content=b"ok")
    target = tmp_path / "x"
    FileDownloader(TicketSource(), transport=httpx.MockTransport(handler), sleep=lambda _: None).download("sheet", attachment(1, "r"), target)
    assert target.read_bytes() == b"ok"
    bad = FileDownloader(TicketSource(), transport=httpx.MockTransport(lambda r: httpx.Response(500)),
        policy=DownloadPolicy(max_attempts=2), sleep=lambda _: None)
    with pytest.raises(DownloadFailure): bad.download("sheet", attachment(1, "r"), tmp_path / "bad")
    assert not (tmp_path / "bad.part").exists()


def test_transport_body_is_streamed_directly_to_part(tmp_path):
    target = tmp_path / "streamed"
    transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=PartAwareStream(tmp_path / "streamed.part")))
    size, _ = FileDownloader(TicketSource(), transport=transport).download("sheet", attachment(1, "r"), target)
    assert size == 14 and target.read_bytes() == b"chunk-1chunk-2"


def test_timeout_410_expired_exhaustion_interruption_and_size(tmp_path):
    timeout = FileDownloader(TicketSource(), transport=httpx.MockTransport(
        lambda request: (_ for _ in ()).throw(httpx.ReadTimeout("timeout", request=request))),
        policy=DownloadPolicy(max_attempts=2), sleep=lambda _: None)
    with pytest.raises(DownloadFailure, match="download_timeout"):
        timeout.download("sheet", attachment(1, "r"), tmp_path / "timeout")

    exhausted_source = TicketSource()
    exhausted = FileDownloader(exhausted_source,
        transport=httpx.MockTransport(lambda request: httpx.Response(410)))
    with pytest.raises(DownloadFailure, match="url_expired"):
        exhausted.download("sheet", attachment(1, "r"), tmp_path / "expired")
    assert len(exhausted_source.calls) == 3

    class ExpiredOnce(TicketSource):
        def get_download_ticket(self, sheet_id, attachment_id):
            ticket = super().get_download_ticket(sheet_id, attachment_id)
            return ticket.model_copy(update={"expires_at": datetime.now(timezone.utc) - timedelta(seconds=1)}) if len(self.calls) == 1 else ticket
    expired_once = ExpiredOnce()
    FileDownloader(expired_once, transport=httpx.MockTransport(lambda request: httpx.Response(200, content=b"ok"))).download(
        "sheet", attachment(1, "r"), tmp_path / "refreshed")
    assert len(expired_once.calls) == 2

    interrupted = FileDownloader(TicketSource(), transport=httpx.MockTransport(
        lambda request: httpx.Response(200, stream=InterruptedStream())),
        policy=DownloadPolicy(max_attempts=2), sleep=lambda _: None)
    with pytest.raises(DownloadFailure, match="download_timeout"):
        interrupted.download("sheet", attachment(1, "r"), tmp_path / "interrupted")
    assert not (tmp_path / "interrupted.part").exists()

    mismatch = FileDownloader(TicketSource(), transport=httpx.MockTransport(
        lambda request: httpx.Response(200, content=b"abc")))
    with pytest.raises(DownloadFailure, match="size_mismatch"):
        mismatch.download("sheet", attachment(1, "r", size_bytes=4), tmp_path / "mismatch")
    assert not (tmp_path / "mismatch.part").exists()


def test_one_failed_attachment_preserves_second_success(service_factory):
    def handler(request):
        return httpx.Response(500 if request.url.path.endswith("a1") else 200, content=b"ok")
    result = service_factory(handler=handler)[0].run(snapshot(1, (2,)))
    statuses = [item.status.value for item in result.manifest.dossiers[0].attachments]
    assert statuses == ["failed", "complete"]
    assert len(list(result.export_dir.rglob("a2__*.pdf"))) == 1
