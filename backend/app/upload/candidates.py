"""Candidate listing for an uploaded workbook and server-stored attachments."""

from app.export.sanitize import sanitize_name
from app.filesource.xlsx import XlsxError
from app.filesource.xlsx import read_xlsx


def candidate_code_lookup(candidate_codes) -> tuple[set[str], dict[str, str]]:
    """Build exact and first-sanitized candidate-code lookups in source order."""
    exact, sanitized = set(), {}
    for code in candidate_codes:
        exact.add(code)
        key = sanitize_name(code, fallback="NO-CODE", max_length=80)
        sanitized.setdefault(key, code)
    return exact, sanitized


def attachment_owner(item: dict, code_lookup) -> str | None:
    """Return the manual owner first, then the existing sanitized folder match."""
    if not isinstance(code_lookup, tuple):
        code_lookup = candidate_code_lookup(code_lookup)
    exact, sanitized = code_lookup
    manual = item.get("candidate_code")
    if manual is not None:
        return manual if manual in exact else None
    folder = sanitize_name(item["candidate_folder"], fallback="NO-CODE", max_length=80)
    return sanitized.get(folder)


def listing_from_records(records: list[dict], meta: dict) -> dict:
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    lookup = candidate_code_lookup(record["candidate_code"] for record in records)
    by_code = {record["candidate_code"]: [] for record in records}
    unmatched = []
    for item in attachments:
        owner = attachment_owner(item, lookup)
        (by_code[owner] if owner is not None else unmatched).append(item)
    candidates = [{**{key: value for key, value in record.items() if key != "form_answers"},
        "attachments": by_code[record["candidate_code"]]} for record in records]
    return {"candidates": candidates, "unmatched_attachments": unmatched}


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
