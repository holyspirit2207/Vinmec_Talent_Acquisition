"""Snapshot and attachment metadata reader."""

from __future__ import annotations

from datetime import datetime, timezone

from app.contracts import (AttachmentListing, ConnectorError, DownloadTicket, ImportSnapshot,
    ListingStatus, ResultStatus, SnapshotCounts, SnapshotCoverage, SourceRow)
from .client import ReadOnlyClient
from .errors import failure, info
from .mapping import attachment, cell, column


class SmartsheetReader:
    def __init__(self, client: ReadOnlyClient, *, candidate_code_column_title: str,
                 page_size: int = 100, max_pages: int = 1000):
        self.client, self.title, self.page_size, self.max_pages = client, candidate_code_column_title, page_size, max_pages

    def _pages(self, path: str, key: str) -> tuple[list[dict], int, list]:
        collected, seen, issues, expected = [], set(), [], 0
        declared_total = None
        previous_page = 0
        for requested in range(1, self.max_pages + 1):
            body = self.client.get(path, params={"page": requested, "pageSize": self.page_size})
            data = body.get(key)
            if data is None: data = body.get("data")
            page = body.get("pageNumber", requested)
            total = body.get("totalRowCount", body.get("totalCount", len(data) if isinstance(data, list) else 0))
            if not isinstance(data, list) or not isinstance(page, int) or not isinstance(total, int):
                raise failure("invalid_response")
            if declared_total is None:
                declared_total = total
            elif total != declared_total:
                issues.append(info("pagination_inconsistent")); break
            expected = total
            ids = [str(item.get("id")) for item in data if isinstance(item, dict)]
            inconsistent = page <= previous_page or bool(seen.intersection(ids)) or len(collected) + len(data) > total
            collected.extend(data); seen.update(ids)
            if inconsistent:
                issues.append(info("pagination_inconsistent")); break
            previous_page = page
            if len(collected) >= total: break
            if not data or len(data) < self.page_size:
                issues.append(info("pagination_inconsistent")); break
        else: issues.append(info("pagination_inconsistent"))
        if len(collected) != expected and not issues: issues.append(info("pagination_inconsistent"))
        return collected, expected, issues

    def fetch_snapshot(self, sheet_id: str) -> ImportSnapshot:
        path = f"/sheets/{sheet_id}"
        first = self.client.get(path, params={"page": 1, "pageSize": self.page_size})
        columns = [column(x) for x in first.get("columns", [])]
        code_id = next((x.column_id for x in columns if x.title == self.title), None)
        rows_raw, rows_expected, issues = self._pages(path, "rows")
        rows, complete_lists, row_attachment_count = [], 0, 0
        for raw in rows_raw:
            cells = [cell(x) for x in raw.get("cells", [])]
            code_cell = next((x for x in cells if x.column_id == code_id), None)
            candidate_code = None if code_cell is None or code_cell.raw_value in (None, "") else str(code_cell.raw_value)
            placeholder = candidate_code is None
            if placeholder:
                listing = AttachmentListing(status=ListingStatus.not_requested)
            else:
                try:
                    values, _, page_issues = self._pages(f"{path}/rows/{str(raw['id'])}/attachments", "data")
                    mapped = [attachment(x, str(raw["id"])) for x in values]
                    listing = AttachmentListing(status=ListingStatus.complete, attachments=mapped, expected_count=len(mapped))
                    row_attachment_count += len(mapped)
                    complete_lists += 1
                    issues.extend(page_issues)
                except ConnectorError as exc:
                    listing = AttachmentListing(status=ListingStatus.failed, error=exc.error)
            rows.append(SourceRow(row_id=str(raw["id"]), row_number=raw.get("rowNumber"),
                candidate_code=candidate_code, is_placeholder=placeholder, cells=cells,
                attachment_listing=listing))
        sheet_values, _, sheet_issues = self._pages(f"{path}/attachments", "data")
        issues.extend(sheet_issues)
        sheet_attachments = [attachment(x, sheet_id) for x in sheet_values if str(x.get("parentType", "")) == "SHEET"]
        final = self.client.get(path, params={"page": 1, "pageSize": self.page_size})
        candidates = sum(not row.is_placeholder for row in rows)
        coverage = SnapshotCoverage(rows_expected=rows_expected, rows_retrieved=len(rows),
            attachment_lists_expected=candidates, attachment_lists_complete=complete_lists,
            complete=not issues and complete_lists == candidates, issues=issues)
        return ImportSnapshot(sheet_id=str(first.get("id", sheet_id)), sheet_name=str(first.get("name", "")),
            source_version=str(first.get("version", "")), captured_at=datetime.now(timezone.utc),
            status=ResultStatus.complete if coverage.complete else ResultStatus.partial,
            columns=columns, rows=rows, sheet_attachments=sheet_attachments, coverage=coverage,
            counts=SnapshotCounts(candidates=candidates, placeholders=len(rows)-candidates,
                row_attachments=row_attachment_count, sheet_attachments=len(sheet_attachments), total_rows=len(rows)),
            errors=issues, version_changed_during_import=str(first.get("version")) != str(final.get("version")))

    def get_download_ticket(self, sheet_id: str, attachment_id: str) -> DownloadTicket:
        raw = self.client.get(f"/sheets/{sheet_id}/attachments/{attachment_id}")
        if str(raw.get("attachmentType", raw.get("type", ""))) != "FILE" or not raw.get("url"):
            raise failure("invalid_response")
        return DownloadTicket(sheet_id=sheet_id, attachment_id=str(attachment_id), url=raw["url"])
