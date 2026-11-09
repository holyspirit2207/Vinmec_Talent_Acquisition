import httpx
from tests.export.fakes import snapshot


def test_progress_exact_counts(service_factory):
    def handler(request):
        return httpx.Response(500 if request.url.path.endswith("a2") else 200, content=b"ok")
    result = service_factory(handler=handler)[0].run(snapshot(2, (1, 1)))
    assert (result.progress.complete, result.progress.partial, result.progress.failed) == (1, 1, 0)
