"""Synthetic, token-free demonstration data."""

from datetime import datetime, timezone
from pathlib import Path

from app.contracts import (AttachmentListing, ImportSnapshot, ListingStatus, ResultStatus,
    SnapshotCounts, SnapshotCoverage, SourceAttachment, SourceCell, SourceColumn, SourceRow)
from app.filesource.transport import LocalFileTransport


class DemoSource:
    def __init__(self, root: Path, dataset_id: str):
        self.root = root
        self.dataset_id = dataset_id
        self.files = {f"demo-{n}-{i}": f"DEMO-{n:03d}/file-{i}.txt"
                      for n, count in enumerate((1, 1, 1, 2, 1), 1) for i in range(1, count + 1)}

    @property
    def transport(self):
        return LocalFileTransport(self.root, self.files)

    def seed(self, retry: bool = False) -> None:
        for attachment_id, relative in self.files.items():
            if not retry and attachment_id in {"demo-4-2", "demo-5-1"}:
                continue
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes((attachment_id + "\n").encode())

    def snapshot(self) -> ImportSnapshot:
        column = SourceColumn(column_id="code", title="Candidate Code", column_type="TEXT_NUMBER", position=0, primary=True)
        rows = []
        for n, count in enumerate((1, 1, 1, 2, 1), 1):
            code = f"DEMO-{n:03d}"
            attachments = [SourceAttachment(attachment_id=f"demo-{n}-{i}", name=f"file-{i}.txt",
                attachment_type="FILE", parent_type="ROW", parent_id=f"row-{n}") for i in range(1, count + 1)]
            rows.append(SourceRow(row_id=f"row-{n}", row_number=n + 1, candidate_code=code,
                is_placeholder=False, cells=[SourceCell(column_id="code", raw_value=code, display_value=code)],
                attachment_listing=AttachmentListing(status=ListingStatus.complete,
                    attachments=attachments, expected_count=count)))
        return ImportSnapshot(sheet_id=f"synthetic-demo-{self.dataset_id}", sheet_name="Synthetic Demo", source_version="1",
            captured_at=datetime.now(timezone.utc), status=ResultStatus.complete, columns=[column], rows=rows,
            coverage=SnapshotCoverage(rows_expected=5, rows_retrieved=5,
                attachment_lists_expected=5, attachment_lists_complete=5),
            counts=SnapshotCounts(candidates=5, placeholders=0, row_attachments=6,
                sheet_attachments=0, total_rows=5))

    def get_download_ticket(self, sheet_id, attachment_id):
        from app.contracts import DownloadTicket
        return DownloadTicket(sheet_id=sheet_id, attachment_id=attachment_id,
            url=f"https://local-attachments.invalid/{attachment_id}")
