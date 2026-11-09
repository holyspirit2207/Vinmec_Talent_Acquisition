from __future__ import annotations

from datetime import datetime, timezone

from app.contracts import (AttachmentListing, DownloadTicket, ImportSnapshot, ListingStatus,
    ResultStatus, SnapshotCounts, SnapshotCoverage, SourceAttachment, SourceCell, SourceColumn, SourceRow)


class TicketSource:
    def __init__(self, base_url="https://files.invalid"):
        self.base_url, self.calls = base_url, []

    def get_download_ticket(self, sheet_id, attachment_id):
        self.calls.append((sheet_id, attachment_id))
        return DownloadTicket(sheet_id=sheet_id, attachment_id=attachment_id,
                              url=f"{self.base_url}/{attachment_id}")


def attachment(number: int, row: str, **changes) -> SourceAttachment:
    values = dict(attachment_id=f"a{number}", name=f"file{number}.pdf", attachment_type="FILE",
                  parent_type="ROW", parent_id=row, version="1")
    values.update(changes)
    return SourceAttachment(**values)


def snapshot(count=4, files=(2, 1, 1, 6), *, listing_failed=False, version_changed=False):
    columns = [SourceColumn(column_id="code", title="Primary Column", column_type="TEXT_NUMBER", position=0),
               SourceColumn(column_id="date", title="Ngày nộp CV", column_type="DATE", position=1)]
    rows, attachment_number = [], 0
    for index in range(count):
        row_id = f"r{index + 1}"
        items = []
        for _ in range(files[index] if index < len(files) else 0):
            attachment_number += 1; items.append(attachment(attachment_number, row_id))
        status = ListingStatus.failed if listing_failed and index == 0 else ListingStatus.complete
        from app.contracts import ErrorInfo
        error = ErrorInfo(code="listing", message="listing") if status == ListingStatus.failed else None
        rows.append(SourceRow(row_id=row_id, row_number=index + 1, candidate_code=f"SYN-{index + 1:03}",
            is_placeholder=False, cells=[SourceCell(column_id="code", raw_value=f"SYN-{index + 1:03}"),
            SourceCell(column_id="date", raw_value=f"2026-0{index + 1}-01")],
            attachment_listing=AttachmentListing(status=status, attachments=items,
                                                  expected_count=len(items), error=error)))
    rows.append(SourceRow(row_id="placeholder", row_number=count + 1, is_placeholder=True, cells=[],
                          attachment_listing=AttachmentListing(status=ListingStatus.not_requested)))
    coverage = SnapshotCoverage(rows_expected=len(rows), rows_retrieved=len(rows),
        attachment_lists_expected=count, attachment_lists_complete=count - int(listing_failed), complete=not listing_failed)
    return ImportSnapshot(sheet_id="sheet", sheet_name="Synthetic", source_version="v1",
        captured_at=datetime(2026, 1, 1, tzinfo=timezone.utc), status=ResultStatus.complete,
        columns=columns, rows=rows, coverage=coverage,
        counts=SnapshotCounts(candidates=count, placeholders=1, row_attachments=attachment_number,
                              sheet_attachments=0, total_rows=len(rows)),
        version_changed_during_import=version_changed)
