"""Read-only, bounded candidate-list API."""

from __future__ import annotations

import os
import re
import unicodedata
from datetime import date

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.contracts import (CandidateAIFit, CandidateChecklistFile, CandidateChecklistItem, CandidateDetail,
    CandidateDetailFile, CandidateFitDetail, CandidateFitSummary, CandidateListItem,
    CandidateListResponse, CandidateRequirements, FrozenModel)
from app.upload.candidates import attachment_owner
from app.upload.completeness import CompletenessConfigError, completeness, fold, load_rules, type_documents
from app.upload.experience import ExperienceResult, compare_experience, parse_experience
from app.upload.fit_basic import FitResult, calculate_fit
from app.upload.store import ATTACHMENT_MAX_BYTES, UploadError, UploadStore, valid_id


router = APIRouter(prefix="/api/candidates", tags=["candidates"])
CHECKLIST_ORDER = ("cv", "degree", "practising_certificate", "health_certificate",
    "recommendation_letter")


class CandidateExperience(FrozenModel):
    total_months: int | None
    stated_years: float | str | None
    status: tuple[str, ...]


class CandidateDetailWithExperience(CandidateDetail):
    experience: CandidateExperience


def _fit_summary(result: FitResult) -> CandidateFitSummary:
    return CandidateFitSummary(percent=result.percent, met=result.met, known=result.known,
        unknown=result.unknown)


def _fit_detail(result: FitResult) -> CandidateFitDetail:
    return CandidateFitDetail(percent=result.percent, met=result.met, known=result.known,
        unknown=result.unknown, criteria=tuple({"id": item.id, "label": item.label,
            "status": item.status, "reason": item.reason} for item in result.criteria))


def _fold(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn")


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


def pdf_page_count(data: bytes) -> int | None:
    """Return a bounded, best-effort PDF page count without parsing untrusted structure."""
    if len(data) > ATTACHMENT_MAX_BYTES or not data.startswith(b"%PDF-"):
        return None
    try:
        count = len(re.findall(rb"/Type\s*/Page\b", data))
        return count or None
    except (TypeError, ValueError, re.error):
        return None


def _file_page_count(session, item: dict) -> int | None:
    if item["extension"] != ".pdf":
        return None
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(session / "attachments" /
            f"{item['file_id']}{item['extension']}", flags)
        with os.fdopen(descriptor, "rb") as handle:
            return pdf_page_count(handle.read(ATTACHMENT_MAX_BYTES + 1))
    except (OSError, TypeError, ValueError):
        return None


def _detail_files(session, attachments: list[dict]) -> list[CandidateDetailFile]:
    typed = type_documents([item["display_name"] for item in attachments])
    buckets = {name: bucket for bucket, names in typed.items() for name in names}
    return [CandidateDetailFile(file_id=item["file_id"], display_name=item["display_name"],
        extension=item["extension"], bucket=buckets[item["display_name"]],
        page_count=_file_page_count(session, item)) for item in attachments]


def _rule(rules, block: str, position: str):
    canonical = rules["aliases"].get(fold(position), position)
    return rules["positions"].get(canonical, rules["blocks"].get(block))


def _document_state(rule, attachments: list[dict]):
    if rule is None:
        return (), 0, 0, ()
    typed = type_documents([item["display_name"] for item in attachments])
    required = set(rule["required"])
    optional = set(rule["optional"])
    needs = tuple(kind for kind in CHECKLIST_ORDER if kind in required and not typed.get(kind))
    checklist = tuple(CandidateChecklistItem(type=kind,
        level="required" if kind in required else "optional",
        status="present" if typed.get(kind) else
            ("missing" if kind in required else "optional_missing"),
        files=tuple(CandidateChecklistFile(file_id=item["file_id"],
            display_name=item["display_name"]) for item in attachments
            if item["display_name"] in typed.get(kind, ())))
        for kind in CHECKLIST_ORDER if kind in required or kind in optional)
    return checklist, len(required) - len(needs), len(required), needs


@router.get("", response_model=CandidateListResponse)
def candidates(request: Request, session_id: str, page: int = Query(1, ge=1),
        page_size: str = "25", q: str = "", position: str | None = None,
        doc_status: str | None = Query(None, pattern="^(du_ho_so|can_bo_sung)$"),
        cv_evaluation: str | None = None, sort: str | None = None,
        min_fit: str | None = None):
    try:
        page_size_value = int(page_size)
        if not 1 <= page_size_value <= 100:
            raise ValueError
    except ValueError:
        return _error(422, "invalid_page_size")
    if sort not in (None, "fit_desc", "fit_asc", "ai_fit_desc", "ai_fit_asc"):
        return _error(422, "invalid_sort")
    try:
        min_fit_value = None if min_fit in (None, "") else int(min_fit)
        if min_fit_value is not None and not 0 <= min_fit_value <= 100:
            raise ValueError
    except (TypeError, ValueError):
        return _error(422, "invalid_min_fit")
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
    codes = [record["candidate_code"] for record in meta.get("candidate_records", [])]
    items = []
    for record in meta.get("candidate_records", []):
        files = [item for item in attachments
            if attachment_owner(item, codes) == record["candidate_code"]]
        status = completeness(record["block"], record["position"],
            [item["display_name"] for item in files], rules)["doc_status"]
        _checklist, doc_done, doc_total, needs = _document_state(
            _rule(rules, record["block"], record["position"]), files)
        fit = calculate_fit(record, _rule(rules, record["block"], record["position"]),
            [file["display_name"] for file in files])
        item = CandidateListItem(code=record["candidate_code"], name=record["full_name"],
            khoi=record["block"], position=record["position"], department=record["department"],
            years_experience=record["experience_years"], file_count=len(files), doc_status=status,
            cv_evaluation=record.get("cv_evaluation", ""), doc_done=doc_done,
            doc_total=doc_total, needs=needs, fit=_fit_summary(fit),
            ai_fit=CandidateAIFit(percent=meta.get("ai_fits", {}).get(
                record["candidate_code"], {}).get("percent")))
        items.append(item)

    counts = {"all": len(items),
        "du_ho_so": sum(item.doc_status == "du_ho_so" for item in items),
        "can_bo_sung": sum(item.doc_status == "can_bo_sung" for item in items)}
    facets = {"position": sorted({item.position for item in items if item.position}),
        "doc_status": sorted({item.doc_status for item in items}),
        "cv_evaluation": sorted({item.cv_evaluation or "chua_danh_gia" for item in items})}
    needle = _fold(q.strip())
    items = [item for item in items if (not needle or needle in _fold(item.name)
        or needle in _fold(item.code)) and (position is None or item.position == position)
        and (doc_status is None or item.doc_status == doc_status)
        and (cv_evaluation is None or (item.cv_evaluation or "chua_danh_gia") == cv_evaluation)]
    if min_fit_value is not None:
        items = [item for item in items
            if item.fit.percent is not None and item.fit.percent >= min_fit_value]
    if sort:
        ai_sort = sort.startswith("ai_")
        direction = -1 if sort.endswith("desc") else 1
        items.sort(key=lambda item: ((item.ai_fit.percent if ai_sort else item.fit.percent) is None,
            direction * ((item.ai_fit.percent if ai_sort else item.fit.percent) or 0)))
    start = (page - 1) * page_size_value
    return CandidateListResponse(items=items[start:start + page_size_value], total=len(items),
        page=page, page_size=page_size_value, facets=facets, counts=counts)


@router.get("/{code}", response_model=CandidateDetailWithExperience)
def candidate_detail(request: Request, code: str, session_id: str):
    try:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "")
        store = UploadStore(request.app.state.settings.data_dir)
        store.ensure_available()
        session, meta = store.get_session(session_id, touch=False)
        rules = load_rules(request.app.state.settings.data_dir)
    except UploadError:
        return _error(404, "upload_not_found")
    except CompletenessConfigError as exc:
        return _error(500, exc.code)

    record = next((item for item in meta.get("candidate_records", [])
        if item["candidate_code"] == code), None)
    if record is None:
        return _error(404, "candidate_not_found")
    codes = [item["candidate_code"] for item in meta.get("candidate_records", [])]
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"
        and attachment_owner(item, codes) == code]
    status = completeness(record["block"], record["position"],
        [item["display_name"] for item in attachments], rules)["doc_status"]

    def text(name: str) -> str:
        value = record.get(name, "")
        return value if isinstance(value, str) else ""

    def evaluation(name: str) -> str | None:
        return text(name) or None

    reference = None
    try:
        reference = date.fromisoformat(text("submitted_date"))
    except ValueError:
        pass
    result = parse_experience(text("experience_summary"), reference) if reference else \
        ExperienceResult((), None, ("unparsed_segments",))
    rule = _rule(rules, record["block"], record["position"])
    comparison = compare_experience(result, record.get("experience_years"),
        rule["min_experience_years"] if rule else None)
    experience = CandidateExperience(total_months=result.total_months,
        stated_years=comparison.stated_years,
        status=tuple((*result.flags, *comparison.statuses)))
    checklist, _doc_done, _doc_total, _needs = _document_state(rule, attachments)
    fit = calculate_fit(record, rule, [item["display_name"] for item in attachments])
    requirements = CandidateRequirements(
        min_experience_years=rule["min_experience_years"] if rule else None,
        min_education=rule["min_education"] if rule else None)

    return CandidateDetailWithExperience(code=record["candidate_code"], name=record["full_name"],
        khoi=record["block"], position=record["position"], department=record["department"],
        years_experience=record.get("experience_years"), highest_degree=text("highest_degree"),
        specialty=text("specialty"), practising_certificate=record.get("practising_certificate"),
        licence_present=bool(record.get("licence_present")), licence_issue_date=text("licence_issue_date"),
        cme_cne=text("cme_cne"), availability=text("availability"),
        submitted_date=text("submitted_date"), experience_summary=text("experience_summary"),
        previously_applied=text("previously_applied"), channel=text("channel"),
        doc_status=status, cv_evaluation=evaluation("cv_evaluation"),
        interview_result=evaluation("interview_result"), files=_detail_files(session, attachments),
        experience=experience, checklist=checklist, requirements=requirements,
        fit=_fit_detail(fit), ai_fit=meta.get("ai_fits", {}).get(code))
