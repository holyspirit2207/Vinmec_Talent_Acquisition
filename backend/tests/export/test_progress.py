import httpx
from tests.export.fakes import snapshot


def test_progress_exact_counts(service_factory):
    def handler(request):
        return httpx.Response(500 if request.url.path.endswith("a2") else 200, content=b"ok")
    result = service_factory(handler=handler)[0].run(snapshot(2, (2, 0)))
    assert (result.progress.complete, result.progress.partial, result.progress.failed) == (1, 1, 0)


def test_failed_progress_is_nonzero_for_failed_candidate(service_factory):
    result = service_factory()[0].run(snapshot(2, (0, 0), listing_failed=True))
    assert (result.progress.complete, result.progress.partial, result.progress.failed) == (1, 0, 1)
