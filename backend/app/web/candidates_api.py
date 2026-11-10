"""Read-only, bounded candidate-list API."""

from __future__ import annotations

import unicodedata

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.contracts import CandidateListItem, CandidateListResponse
from app.export.sanitize import sanitize_name
from app.upload.completeness import CompletenessConfigError, completeness, load_rules
from app.upload.store import UploadError, UploadStore, valid_id


router = APIRouter(prefix="/api/candidates", tags=["candidates"])


def _fold(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn")


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


@router.get("", response_model=CandidateListResponse)
def candidates(request: Request, session_id: str, page: int = Query(1, ge=1),
        page_size: str = "25", q: str = "", position: str | None = None,
        doc_status: str | None = Query(None, pattern="^(du_ho_so|can_bo_sung)$"),
        cv_evaluation: str | None = None):
    try:
        page_size_value = int(page_size)
        if not 1 <= page_size_value <= 100:
            raise ValueError
    except ValueError:
        return _error(422, "invalid_page_size")
    try:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "")
        store = UploadStore(request.app.state.settings.data_dir)
        store.ensure_available()
        _session, meta = store.get_session(session_id)
        rules = load_rules(request.app.state.settings.data_dir)
    except UploadError:
        return _error(404, "upload_not_found")
    except CompletenessConfigError as exc:
        return _error(500, exc.code)

    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    items = []
    for record in meta.get("candidate_records", []):
        folder = sanitize_name(record["candidate_code"], fallback="NO-CODE", max_length=80)
        files = [item for item in attachments if sanitize_name(item["candidate_folder"],
            fallback="NO-CODE", max_length=80) == folder]
        status = completeness(record["block"], record["position"],
            [item["display_name"] for item in files], rules)["doc_status"]
        item = CandidateListItem(code=record["candidate_code"], name=record["full_name"],
            khoi=record["block"], position=record["position"], department=record["department"],
            years_experience=record["experience_years"], file_count=len(files), doc_status=status,
            cv_evaluation=record.get("cv_evaluation", ""))
        items.append(item)

    facets = {"position": sorted({item.position for item in items if item.position}),
        "doc_status": sorted({item.doc_status for item in items}),
        "cv_evaluation": sorted({item.cv_evaluation or "chua_danh_gia" for item in items})}
    needle = _fold(q.strip())
    items = [item for item in items if (not needle or needle in _fold(item.name)
        or needle in _fold(item.code)) and (position is None or item.position == position)
        and (doc_status is None or item.doc_status == doc_status)
        and (cv_evaluation is None or (item.cv_evaluation or "chua_danh_gia") == cv_evaluation)]
    start = (page - 1) * page_size_value
    return CandidateListResponse(items=items[start:start + page_size_value], total=len(items),
        page=page, page_size=page_size_value, facets=facets)
