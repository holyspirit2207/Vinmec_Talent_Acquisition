"""Candidate listing for an uploaded workbook and server-stored attachments."""

from app.export.sanitize import sanitize_name
from app.filesource.xlsx import XlsxError
from app.filesource.xlsx import read_xlsx


def candidate_listing(sheet_file, meta: dict) -> dict:
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    if sheet_file is None:
        return {"candidates": [], "unmatched_attachments": attachments}
    try:
        rows = read_xlsx(sheet_file)[1]
    except XlsxError as exc:
        raise ValueError("invalid_uploaded_xlsx") from exc
    candidates = []
    matched: set[str] = set()
    for row in rows:
        code = row[0].strip() if row else ""
        if not code:
            continue
        folder = sanitize_name(code, fallback="NO-CODE", max_length=80)
        items = [item for item in attachments if sanitize_name(item["candidate_folder"],
            fallback="NO-CODE", max_length=80) == folder]
        matched.update(item["file_id"] for item in items)
        candidates.append({"candidate_code": code, "fields": row, "attachments": items})
    return {"candidates": candidates,
        "unmatched_attachments": [item for item in attachments if item["file_id"] not in matched]}
