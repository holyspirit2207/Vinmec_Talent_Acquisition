import httpx
from app.contracts import ResultStatus
from tests.export.fakes import snapshot


def test_complete_partial_failed_and_external_rules(service_factory):
    service, _ = service_factory()
    assert service.run(snapshot(1, (1,))).manifest.status == ResultStatus.complete
    service, _ = service_factory(handler=lambda request: httpx.Response(500))
    assert service.run(snapshot(1, (1,))).manifest.status == ResultStatus.partial
    service, _ = service_factory()
    assert service.run(snapshot(0, ())).manifest.status == ResultStatus.failed
    service, _ = service_factory()
    assert service.run(snapshot(1, (0,), listing_failed=True)).manifest.status == ResultStatus.partial
    service, _ = service_factory()
    assert service.run(snapshot(1, (0,), version_changed=True)).manifest.status == ResultStatus.partial
