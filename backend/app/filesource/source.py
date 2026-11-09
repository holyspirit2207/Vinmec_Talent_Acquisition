"""Snapshot and attachment sources backed by an XLSX file and a folder."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import mimetypes
from pathlib import Path
from urllib.parse import quote

from app.contracts import (AttachmentListing, DownloadTicket, ImportSnapshot, ListingStatus,
    ResultStatus, SnapshotCounts, SnapshotCoverage, SourceAttachment, SourceCell, SourceColumn,
    SourceRow)
from app.export.sanitize import sanitize_name

from .transport import LocalFileTransport
from .xlsx import read_xlsx


def _id(kind: str, *values: str) -> str:
    digest = hashlib.sha256("\0".join(values).encode("utf-8")).hexdigest()
    return f"local-{kind}-{digest}"


class FileSource:
    """Read a local XLSX snapshot and its candidate attachment folders."""

    def __init__(self, xlsx_path: Path | str, attachments_dir: Path | str):
        self.xlsx_path = Path(xlsx_path)
        self.attachments_dir = Path(attachments_dir).resolve()
        self._files: dict[str, str] = {}

    @property
    def transport(self) -> LocalFileTransport:
        return LocalFileTransport(self.attachments_dir, self._files)

    def fetch_snapshot(self, sheet_id: str) -> ImportSnapshot:
        headers, values = read_xlsx(self.xlsx_path)
        file_digest = hashlib.sha256(self.xlsx_path.read_bytes()).hexdigest()
        actual_sheet_id = sheet_id or _id("sheet", file_digest)
        columns = [SourceColumn(column_id=_id("column", str(position), title), title=title,
            column_type="TEXT_NUMBER", position=position, primary=position == 0)
            for position, title in enumerate(headers)]
        rows: list[SourceRow] = []
        self._files = {}
        attachment_count = 0
        for index, row_values in enumerate(values, 1):
            candidate_code = row_values[0].strip() if row_values else ""
            row_id = _id("row", file_digest, str(index), "\0".join(row_values))
            attachments: list[SourceAttachment] = []
            if candidate_code:
                folder_name = sanitize_name(candidate_code, fallback="NO-CODE", max_length=80)
                folder = (self.attachments_dir / folder_name).resolve()
                if folder.is_relative_to(self.attachments_dir) and folder.is_dir():
                    for path in sorted(folder.iterdir(), key=lambda item: item.name):
                        resolved = path.resolve()
                        if not resolved.is_relative_to(self.attachments_dir) or not resolved.is_file():
                            continue
                        relative = path.relative_to(self.attachments_dir).as_posix()
                        attachment_id = _id("attachment", row_id, relative)
                        self._files[attachment_id] = relative
                        attachments.append(SourceAttachment(attachment_id=attachment_id, name=path.name,
                            attachment_type="FILE", parent_type="ROW", parent_id=row_id,
                            mime_type=mimetypes.guess_type(path.name)[0], size_bytes=resolved.stat().st_size,
                            version=hashlib.sha256(resolved.read_bytes()).hexdigest()))
                attachment_count += len(attachments)
                listing = AttachmentListing(status=ListingStatus.complete, attachments=attachments,
                    expected_count=len(attachments))
            else:
                listing = AttachmentListing(status=ListingStatus.not_requested)
            cells = [SourceCell(column_id=column.column_id, raw_value=value,
                display_value=value) for column, value in zip(columns, row_values)]
            rows.append(SourceRow(row_id=row_id, row_number=index + 1,
                candidate_code=candidate_code or None, is_placeholder=not candidate_code, cells=cells,
                attachment_listing=listing))
        candidates = sum(not row.is_placeholder for row in rows)
        coverage = SnapshotCoverage(rows_expected=len(rows), rows_retrieved=len(rows),
            attachment_lists_expected=candidates, attachment_lists_complete=candidates, complete=True)
        return ImportSnapshot(sheet_id=actual_sheet_id, sheet_name=self.xlsx_path.stem,
            source_version=file_digest, captured_at=datetime.now(timezone.utc), status=ResultStatus.complete,
            columns=columns, rows=rows, coverage=coverage,
            counts=SnapshotCounts(candidates=candidates, placeholders=len(rows) - candidates,
                row_attachments=attachment_count, sheet_attachments=0, total_rows=len(rows)))

    def get_download_ticket(self, sheet_id: str, attachment_id: str) -> DownloadTicket:
        return DownloadTicket(sheet_id=sheet_id, attachment_id=attachment_id,
            url=f"https://local-attachments.invalid/{quote(attachment_id, safe='')}")
