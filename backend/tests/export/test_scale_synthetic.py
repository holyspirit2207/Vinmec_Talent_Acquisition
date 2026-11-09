from app.export.service import ExportOptions
from tests.export.fakes import snapshot


def test_ten_thousand_rows_in_memory_without_network(service_factory):
    service, source = service_factory()
    result = service.run(snapshot(10_000, ()), ExportOptions(folders_only=True))
    assert len(result.manifest.dossiers) == 10_000 and source.calls == []
