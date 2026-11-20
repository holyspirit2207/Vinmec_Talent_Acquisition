"""Candidate listing for an uploaded workbook and server-stored attachments."""

from app.export.sanitize import sanitize_name
from app.filesource.xlsx import XlsxError
from app.filesource.xlsx import read_xlsx


def attachment_owner(item: dict, candidate_codes) -> str | None:
    """Return the manual owner first, then the existing sanitized folder match."""
    manual = item.get("candidate_code")
    if manual is not None:
        return manual if manual in candidate_codes else None
    folder = sanitize_name(item["candidate_folder"], fallback="NO-CODE", max_length=80)
    return next((code for code in candidate_codes
        if sanitize_name(code, fallback="NO-CODE", max_length=80) == folder), None)


def listing_from_records(records: list[dict], meta: dict) -> dict:
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    codes = [record["candidate_code"] for record in records]
    candidates = [{**{key: value for key, value in record.items() if key != "form_answers"},
        "attachments": [item for item in attachments
        if attachment_owner(item, codes) == record["candidate_code"]]} for record in records]
    return {"candidates": candidates, "unmatched_attachments": [item for item in attachments
        if attachment_owner(item, codes) is None]}


def candidate_listing(sheet_file, meta: dict) -> dict:
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    if sheet_file is None:
        return {"candidates": [], "unmatched_attachments": attachments}
    try:
        rows = read_xlsx(sheet_file)[1]
    except XlsxError as exc:
        raise ValueError("invalid_uploaded_xlsx") from exc
    records = []
    for row in rows:
        code = row[0].strip() if row else ""
        if not code:
            continue
        records.append({"candidate_code": code, "fields": row})
    return listing_from_records(records, meta)
