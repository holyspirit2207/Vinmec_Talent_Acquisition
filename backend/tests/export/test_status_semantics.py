import httpx
from datetime import datetime, timezone
from app.export.service import ExportService
from app.contracts import AttachmentListing, ResultStatus
from tests.export.fakes import TicketSource, attachment, snapshot


def test_complete_partial_failed_and_external_rules(service_factory):
    service, _ = service_factory()
    assert service.run(snapshot(1, (1,))).manifest.status == ResultStatus.complete
    service, _ = service_factory(handler=lambda request: httpx.Response(500))
    assert service.run(snapshot(1, (1,))).manifest.status == ResultStatus.partial
    service, _ = service_factory()
    assert service.run(snapshot(0, ())).manifest.status == ResultStatus.failed
    service, _ = service_factory()
    listed = service.run(snapshot(1, (0,), listing_failed=True))
    assert listed.manifest.status == ResultStatus.partial
    assert listed.manifest.dossiers[0].status == ResultStatus.failed
    service, _ = service_factory()
    assert service.run(snapshot(1, (0,), version_changed=True)).manifest.status == ResultStatus.partial


def test_external_coverage_and_package_failure_semantics(service_factory, monkeypatch):
    snap = snapshot(1, (0,))
    row = snap.rows[0]
    external = attachment(9, row.row_id, attachment_type="LINK", external_url="https://example.invalid/file")
    row = row.model_copy(update={"attachment_listing": AttachmentListing(status="complete", attachments=[external], expected_count=1)})
    external_snap = snap.model_copy(update={"rows": [row, snap.rows[1]]})
    result = service_factory()[0].run(external_snap)
    assert result.manifest.status == ResultStatus.complete and result.manifest.counts.external == 1

    incomplete = snap.model_copy(update={"coverage": snap.coverage.model_copy(update={"complete": False})})
    assert service_factory()[0].run(incomplete).manifest.status == ResultStatus.partial

    monkeypatch.setattr("app.export.service.package_directory",
                        lambda export_dir, zip_path: (_ for _ in ()).throw(OSError("unwritable")))
    failed = service_factory()[0].run(snap)
    assert failed.manifest.status == ResultStatus.failed
    assert failed.zip_path is None


def test_file_client_closes_when_package_fails(tmp_path, monkeypatch):
    class TrackingTransport(httpx.MockTransport):
        closed = False
        def close(self):
            self.closed = True
            super().close()
    transport = TrackingTransport(lambda request: httpx.Response(200, content=b"ok"))
    service = ExportService(TicketSource(), data_dir=tmp_path / "data", output_dir=tmp_path / "out",
        transport=transport, now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    monkeypatch.setattr("app.export.service.package_directory",
                        lambda export_dir, zip_path: (_ for _ in ()).throw(OSError("unwritable")))
    assert service.run(snapshot(1, (1,))).manifest.status == ResultStatus.failed
    assert transport.closed
