import httpx
from app.export.downloader import FileDownloader, RequestPacer
from tests.export.fakes import TicketSource, attachment


def test_pacer_never_exceeds_limit():
    state, sleeps = [0.0], []
    def clock(): return state[0]
    def sleep(value): sleeps.append(value); state[0] += value
    pacer = RequestPacer(60, clock=clock, sleep=sleep)
    for _ in range(4): pacer.wait()
    assert state[0] == 3 and sleeps == [1, 1, 1]


def test_downloader_pacing_and_retry_after(tmp_path):
    state, sleeps, request_times = [0.0], [], []
    def clock(): return state[0]
    def sleep(value): sleeps.append(value); state[0] += value
    def handler(request):
        request_times.append(clock())
        if len(request_times) == 1:
            return httpx.Response(500, headers={"Retry-After": "3"})
        return httpx.Response(200, content=b"ok")
    downloader = FileDownloader(TicketSource(), transport=httpx.MockTransport(handler),
        pacer=RequestPacer(60, clock=clock, sleep=sleep), clock=clock, sleep=sleep)
    downloader.download("sheet", attachment(1, "r"), tmp_path / "file")
    assert request_times == [1.0, 5.0]
    assert sleeps == [1.0, 3.0, 1.0]
