from datetime import date
from app.export.service import ExportOptions
from tests.export.fakes import snapshot


def test_row_and_date_selection_do_not_fetch_unselected(service_factory):
    service, source = service_factory()
    result = service.run(snapshot(), ExportOptions(row_ids=frozenset({"r2"})))
    assert len(result.manifest.dossiers) == 1 and len(source.calls) == 1
    service, source = service_factory()
    result = service.run(snapshot(), ExportOptions(date_field="Ngày nộp CV", date_from=date(2026, 3, 1), date_to=date(2026, 3, 31)))
    assert [d.row_id for d in result.manifest.dossiers] == ["r3"] and len(source.calls) == 1
    service, source = service_factory()
    result = service.run(snapshot(), ExportOptions(date_field="date", quarter=(2026, 1)))
    assert len(result.manifest.dossiers) == 3 and len(source.calls) == 4
