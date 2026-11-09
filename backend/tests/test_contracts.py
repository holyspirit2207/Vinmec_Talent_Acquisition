import json
import logging
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.contracts import (
    AttachmentListing,
    CandidateDossier,
    ConnectorError,
    DownloadTicket,
    ErrorInfo,
    ExportManifest,
    ExportedAttachment,
    ImportSnapshot,
    ListingStatus,
    ResultStatus,
    SourceRow,
)


@pytest.mark.parametrize(
    ("model", "filename"),
    [
        (ImportSnapshot, "import_snapshot.schema.json"),
        (ExportManifest, "export_manifest.schema.json"),
        (CandidateDossier, "candidate_dossier.schema.json"),
    ],
)
def test_committed_schema_matches_generated(repo_root, model, filename):
    committed = json.loads((repo_root / "docs" / "contracts" / filename).read_text())
    assert committed == model.model_json_schema()


def test_large_ids_round_trip_as_strings():
    large = "900719925474099312345678901234567890"
    ticket = DownloadTicket(sheet_id=large, attachment_id=large, url="https://invalid.example/signed")
    dumped = ticket.model_dump(mode="json")
    assert dumped["sheet_id"] == large and dumped["attachment_id"] == large
    with pytest.raises(ValidationError):
        DownloadTicket(sheet_id=123, attachment_id=large, url="https://invalid.example/signed")


def test_download_ticket_url_is_redacted_everywhere():
    url = "https://invalid.example/private-signed-url"
    ticket = DownloadTicket(sheet_id="1", attachment_id="2", url=url, expires_at=datetime.now(UTC))
    assert url not in repr(ticket)
    assert url not in str(ticket)
    assert url not in ticket.model_dump_json()
    assert ticket.model_dump(mode="json")["url"] == "**********"


def test_error_details_are_redacted_from_serialization_exceptions_and_logs(caplog):
    token = "synthetic-secret-token"
    signed_url = "https://invalid.example/download?signature=synthetic"
    error = ErrorInfo(code="download_failed", message=signed_url, context={token: token})
    attachment = ExportedAttachment(
        attachment_id="1",
        original_name="synthetic.pdf",
        status=ResultStatus.failed,
        error=error,
    )
    manifest = ExportManifest(
        export_id="3",
        sheet_id="1",
        created_at=datetime.now(UTC),
        status=ResultStatus.failed,
        dossiers=[],
        errors=[error],
    )

    serialized = attachment.model_dump_json() + manifest.model_dump_json()
    connector_error = ConnectorError(error)
    with caplog.at_level(logging.ERROR):
        logging.error("error=%s exception=%s exception_repr=%r", error, connector_error, connector_error)

    exposed = serialized + str(error) + repr(error) + str(connector_error) + caplog.text
    assert token not in exposed
    assert signed_url not in exposed
    assert error.message == signed_url
    assert error.context == {token: token}


@pytest.mark.parametrize(("field", "value"), [("code", ""), ("code", "   "), ("message", ""), ("message", "   ")])
def test_error_info_requires_nonempty_precise_reasons(field, value):
    values = {"code": "download_failed", "message": "Synthetic failure", field: value}
    with pytest.raises(ValidationError):
        ErrorInfo(**values)


def test_noncomplete_export_results_require_precise_errors():
    with pytest.raises(ValidationError, match="require ErrorInfo"):
        ExportedAttachment(attachment_id="1", original_name="synthetic.pdf", status=ResultStatus.failed)
    error = ErrorInfo(code="download_failed", message="Synthetic failure")
    attachment = ExportedAttachment(attachment_id="1", original_name="synthetic.pdf", status=ResultStatus.failed, error=error)
    with pytest.raises(ValidationError, match="require ErrorInfo"):
        CandidateDossier(sheet_id="1", row_id="2", status=ResultStatus.partial, fields=[], attachments=[attachment])
    with pytest.raises(ValidationError, match="require ErrorInfo"):
        ExportManifest(export_id="3", sheet_id="1", created_at=datetime.now(UTC), status=ResultStatus.failed, dossiers=[])


def test_placeholder_attachments_require_explicit_anomaly():
    listing = AttachmentListing(
        status=ListingStatus.complete,
        attachments=[{"attachment_id": "3", "name": "synthetic.pdf", "attachment_type": "FILE", "parent_type": "ROW", "parent_id": "2"}],
    )
    with pytest.raises(ValidationError, match="placeholder_attachment anomaly"):
        SourceRow(row_id="2", is_placeholder=True, cells=[], attachment_listing=listing)
    row = SourceRow(
        row_id="2",
        is_placeholder=True,
        cells=[],
        attachment_listing=listing,
        anomalies=[ErrorInfo(code="placeholder_attachment", message="Synthetic anomaly")],
    )
    assert row.anomalies[0].code == "placeholder_attachment"
