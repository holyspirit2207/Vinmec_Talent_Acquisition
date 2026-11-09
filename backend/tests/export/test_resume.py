from app.export.service import ExportOptions
from tests.export.fakes import snapshot


def test_resume_uses_verified_cache_without_ticket(service_factory):
    service, source = service_factory()
    first = service.run(snapshot(1, (1,)))
    calls = len(source.calls)
    second = service.run(snapshot(1, (1,)), ExportOptions(resume_manifest=first.export_dir / "manifest.json"))
    assert len(source.calls) == calls
    assert second.manifest.counts.downloaded == 1
