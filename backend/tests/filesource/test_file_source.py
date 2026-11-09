from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import zipfile

from app.contracts import ImportSnapshot, ListingStatus, ResultStatus
from app.export.service import ExportService
from app.filesource import FileSource
from tests.filesource.xlsx_factory import make_xlsx


def source_fixture(tmp_path: Path, rows=None):
    rows = rows or [[("inlineStr", "Candidate code"), ("inlineStr", "Name")],
                    [("inlineStr", "SYN-001"), ("inlineStr", "Synthetic One")],
                    [("inlineStr", ""), ("inlineStr", "Placeholder")]]
    xlsx = make_xlsx(tmp_path / "synthetic.xlsx", rows)
    attachments = tmp_path / "attachments"
    (attachments / "SYN-001").mkdir(parents=True)
    (attachments / "SYN-001" / "cv.txt").write_bytes(b"synthetic cv")
    return FileSource(xlsx, attachments)


def test_snapshot_validates_and_has_complete_coverage(tmp_path):
    snapshot = source_fixture(tmp_path).fetch_snapshot("sheet-local")
    assert isinstance(snapshot, ImportSnapshot)
    assert snapshot.coverage.complete
    assert snapshot.counts.model_dump() == {"candidates": 1, "placeholders": 1,
        "row_attachments": 1, "sheet_attachments": 0, "total_rows": 2}


def test_ids_and_attachment_versions_are_stable_sha256(tmp_path):
    source = source_fixture(tmp_path)
    first = source.fetch_snapshot("sheet-local")
    second = source.fetch_snapshot("sheet-local")
    assert [row.row_id for row in first.rows] == [row.row_id for row in second.rows]
    one = first.rows[0].attachment_listing.attachments[0]
    two = second.rows[0].attachment_listing.attachments[0]
    assert one.attachment_id == two.attachment_id
    assert len(one.version) == 64 and all(char in "0123456789abcdef" for char in one.version)


def test_blank_candidate_is_placeholder_and_not_requested(tmp_path):
    row = source_fixture(tmp_path).fetch_snapshot("sheet-local").rows[1]
    assert row.is_placeholder and row.candidate_code is None
    assert row.attachment_listing.status == ListingStatus.not_requested


def test_sanitized_candidate_folder_is_used(tmp_path):
    rows = [[("inlineStr", "Code")], [("inlineStr", "SYN/002")]]
    xlsx = make_xlsx(tmp_path / "synthetic.xlsx", rows)
    root = tmp_path / "attachments"
    (root / "SYN_002").mkdir(parents=True)
    (root / "SYN_002" / "cv.txt").write_text("synthetic", encoding="utf-8")
    snapshot = FileSource(xlsx, root).fetch_snapshot("sheet-local")
    assert len(snapshot.rows[0].attachment_listing.attachments) == 1


def test_ticket_is_local_and_redacted(tmp_path):
    source = source_fixture(tmp_path)
    item = source.fetch_snapshot("sheet-local").rows[0].attachment_listing.attachments[0]
    ticket = source.get_download_ticket("sheet-local", item.attachment_id)
    assert ticket.url.get_secret_value().startswith("https://local-attachments.invalid/")
    assert "local-attachments.invalid" not in repr(ticket)
    assert ticket.model_dump()["url"] == "**********"


def test_export_service_creates_complete_zip(tmp_path):
    source = source_fixture(tmp_path)
    snapshot = source.fetch_snapshot("sheet-local")
    service = ExportService(source, transport=source.transport, data_dir=tmp_path / "data",
        output_dir=tmp_path / "out", now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    result = service.run(snapshot)
    assert result.manifest.status == ResultStatus.complete
    assert result.zip_path and result.zip_path.is_file()
    with zipfile.ZipFile(result.zip_path) as archive:
        assert any(name.endswith("cv.txt") for name in archive.namelist())


def test_file_removed_after_snapshot_makes_candidate_failed(tmp_path):
    source = source_fixture(tmp_path)
    snapshot = source.fetch_snapshot("sheet-local")
    (tmp_path / "attachments" / "SYN-001" / "cv.txt").unlink()
    service = ExportService(source, transport=source.transport, data_dir=tmp_path / "data",
        output_dir=tmp_path / "out", now=lambda: datetime(2026, 1, 1, tzinfo=timezone.utc))
    result = service.run(snapshot)
    assert result.manifest.status == ResultStatus.partial
    assert result.manifest.dossiers[0].status == ResultStatus.failed


def test_symlink_attachment_is_not_indexed(tmp_path):
    source = source_fixture(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    (tmp_path / "attachments" / "SYN-001" / "escape.txt").symlink_to(outside)
    items = source.fetch_snapshot("sheet-local").rows[0].attachment_listing.attachments
    assert [item.name for item in items] == ["cv.txt"]
