from datetime import UTC, datetime
from pathlib import Path

from app.config import Settings
from app.contracts import (
    AttachmentDisposition,
    AttachmentListing,
    CandidateDossier,
    ErrorInfo,
    ExportManifest,
    ExportedAttachment,
    ImportSnapshot,
    ListingStatus,
    ResultStatus,
    SnapshotCounts,
    SnapshotCoverage,
    SourceAttachment,
)


def test_import_contract_additions_are_backward_compatible():
    attachment = SourceAttachment(
        attachment_id="attachment-1",
        name="synthetic.pdf",
        attachment_type="LINK",
        parent_type="ROW",
        parent_id="row-1",
        external_url="https://invalid.example/synthetic",
        version="7",
    )
    listing = AttachmentListing(status=ListingStatus.not_requested)
    error = ErrorInfo(code="network", message="Synthetic failure", http_status=503)
    snapshot = ImportSnapshot(
        sheet_id="sheet-1",
        sheet_name="Synthetic",
        source_version="6",
        captured_at=datetime.now(UTC),
        status=ResultStatus.complete,
        columns=[],
        rows=[],
        coverage=SnapshotCoverage(
            rows_expected=0,
            rows_retrieved=0,
            attachment_lists_expected=0,
            attachment_lists_complete=0,
            complete=False,
            issues=[error],
        ),
        counts=SnapshotCounts(
            candidates=0,
            placeholders=0,
            row_attachments=0,
            sheet_attachments=0,
            total_rows=0,
        ),
        version_changed_during_import=True,
    )

    assert attachment.external_url and attachment.version == "7"
    assert listing.status is ListingStatus.not_requested
    assert snapshot.coverage.issues == [error]
    assert snapshot.version_changed_during_import is True

    legacy_coverage = SnapshotCoverage(
        rows_expected=0,
        rows_retrieved=0,
        attachment_lists_expected=0,
        attachment_lists_complete=0,
    )
    legacy_counts = SnapshotCounts(candidates=0, placeholders=0, row_attachments=0, sheet_attachments=0)
    assert legacy_coverage.complete is True and legacy_coverage.issues == []
    assert legacy_counts.total_rows == 0


def test_export_contract_additions_preserve_existing_status():
    attachment = ExportedAttachment(
        attachment_id="attachment-1",
        original_name="synthetic.pdf",
        status=ResultStatus.complete,
        row_id="row-1",
        parent_type="ROW",
        parent_id="row-1",
        attachment_type="FILE",
        attachment_status=AttachmentDisposition.downloaded,
    )
    dossier = CandidateDossier(
        sheet_id="sheet-1",
        row_id="row-1",
        status=ResultStatus.complete,
        fields=[],
        attachments=[attachment],
        folder="candidates/SYN-001__row-1",
    )
    manifest = ExportManifest(
        export_id="export-1",
        sheet_id="sheet-1",
        created_at=datetime.now(UTC),
        status=ResultStatus.complete,
        dossiers=[dossier],
        sheet_name="Synthetic",
        source_version="7",
        sheet_attachments=[attachment],
        counts={"candidates": 1, "row_attachments": 1, "downloaded": 1},
    )

    assert attachment.status is ResultStatus.complete
    assert attachment.attachment_status is AttachmentDisposition.downloaded
    assert dossier.folder
    assert manifest.schema_version == 1
    assert manifest.counts.candidates == 1
    assert manifest.counts.placeholders == 0

    legacy_manifest = ExportManifest(
        export_id="legacy",
        sheet_id="sheet-1",
        created_at=datetime.now(UTC),
        status=ResultStatus.complete,
        dossiers=[],
    )
    assert legacy_manifest.counts.failed == 0 and legacy_manifest.sheet_attachments == []


def test_candidate_code_setting_default_env_and_example(repo_root: Path):
    assert Settings.from_env({}).candidate_code_column_title == "Primary Column"
    assert (
        Settings.from_env(
            {"CANDIDATE_CODE_COLUMN_TITLE": " Candidate ID "}
        ).candidate_code_column_title
        == "Candidate ID"
    )
    blank = Settings.from_env({"CANDIDATE_CODE_COLUMN_TITLE": " "})
    assert blank.candidate_code_column_title == "Primary Column"
    example = (repo_root / "env.example").read_text()
    assert "CANDIDATE_CODE_COLUMN_TITLE=Primary Column" in example
