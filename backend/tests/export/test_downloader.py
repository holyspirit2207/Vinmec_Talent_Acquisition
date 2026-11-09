import hashlib
import httpx
import pytest

from app.export.downloader import DownloadFailure, DownloadPolicy, FileDownloader
from tests.export.fakes import TicketSource, attachment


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
