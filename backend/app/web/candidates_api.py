"""Read-only, bounded candidate-list API."""

from __future__ import annotations

import hashlib
import json
import os
import re
import unicodedata
from collections import Counter
from datetime import date, datetime

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse

from app.contracts import (CandidateActualExperience, CandidateAIFit, CandidateChecklistFile, CandidateChecklistItem, CandidateDetail,
    CandidateDetailFile, CandidateFitDetail, CandidateFitSummary, CandidateListItem,
    CandidateListResponse, CandidatePositionCounts, CandidateRequirements, FrozenModel)
from app.upload.candidates import attachment_owner, candidate_code_lookup
from app.upload.completeness import (CompletenessConfigError, EDUCATION_LEVELS, block_kind, completeness, fold,
    resolve_rule, rule_is_default, serializable_rules, type_documents)
from app.upload.experience import ExperienceResult, compare_experience, parse_experience, read_actual_experience
from app.upload.evaluation_store import EvaluationError
from app.upload.fit_basic import (LEVELS, LICENCE_HEADER, FitResult, _education, calculate_fit,
    licence_state)
from app.upload.store import ATTACHMENT_MAX_BYTES, UploadError, valid_id


router = APIRouter(prefix="/api/candidates", tags=["candidates"])
CHECKLIST_ORDER = ("cv", "degree", "practising_certificate", "health_certificate",
    "recommendation_letter")


@router.get("/position-counts", response_model=CandidatePositionCounts)
def position_counts(request: Request, session_id: str):
    try:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "")
        request.app.state.storage.uploads.ensure_available()
        _session, meta = request.app.state.storage.uploads.get_session(session_id, touch=False)
    except UploadError as exc:
        return _error(exc.status, exc.code)
    records = [record for record in meta.get("candidate_records", [])
        if isinstance(record.get("position"), str) and record["position"]]
    counts = Counter(record["position"] for record in records)
    # Canonical block per position, so the positions page can show which default applies.
    blocks = {record["position"]: kind for record in records
        if (kind := block_kind(str(record.get("block") or "")))}
    return CandidatePositionCounts(counts=dict(counts), blocks=blocks)


class CandidateExperience(FrozenModel):
    total_months: int | None
    stated_years: float | str | None
    status: tuple[str, ...]


class CandidateDetailWithExperience(CandidateDetail):
    experience: CandidateExperience


def _fit_summary(result: FitResult) -> CandidateFitSummary:
    return CandidateFitSummary(percent=result.percent, met=result.met, known=result.known,
        unknown=result.unknown, level=result.level, coverage=result.coverage,
        code_weight=result.code_weight, docs_missing=result.docs_missing,
        criteria=tuple({"id": item.id, "label": item.label, "status": item.status,
            "group": item.group, "weight": item.weight} for item in result.criteria))


def _fit_detail(result: FitResult) -> CandidateFitDetail:
    return CandidateFitDetail(percent=result.percent, met=result.met, known=result.known,
        unknown=result.unknown, level=result.level, coverage=result.coverage,
        code_weight=result.code_weight, docs_missing=result.docs_missing,
        criteria=tuple({"id": item.id, "label": item.label, "status": item.status,
            "group": item.group, "weight": item.weight, "reason": item.reason,
            "credit": item.credit} for item in result.criteria))


CRITERION_STATUSES = ("met", "partly", "not_met", "unknown", "not_applicable")
LICENCE_STATES = ("co", "dang_lam", "chua", "khong_yeu_cau", "khong_ro")
DOCUMENT_STATES = ("present", "missing")


def _pairs(values: list[str], left: tuple[str, ...] | None, right: tuple[str, ...],
        code: str) -> dict[str, set[str]] | JSONResponse:
    """Parse repeated `id:status` filters; OR within one id, AND across ids."""
    result: dict[str, set[str]] = {}
    for value in values:
        key, _, state = value.partition(":")
        if not re.fullmatch(r"(?:(?:must|docs|bonus)\.)?[a-z][a-z0-9_]{1,40}", key) or state not in right or (
                left is not None and key not in left):
            return _error(422, code)
        result.setdefault(key, set()).add(state)
    return result


def _fold(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn")


def _experience_years(value: object) -> float | int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    if isinstance(value, str):
        normalized = _fold(value).replace("đ", "d").strip()
        if normalized == "duoi 1 nam":
            return 0.5
        if normalized == "tren 20 nam":
            return 20.5
    return None


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


def _evaluation_matches(value: str, selected: str | None) -> bool:
    normalized = value or "chua_danh_gia"
    if selected == "da_danh_gia":
        return normalized != "chua_danh_gia"
    return selected is None or normalized == selected


def _integer_filter(value: str | None, code: str, maximum: int = 100) -> int | JSONResponse | None:
    try:
        parsed = None if value in (None, "") else int(value)
        if parsed is not None and not 0 <= parsed <= maximum:
            raise ValueError
        return parsed
    except (TypeError, ValueError):
        return _error(422, code)


def _available_date(value: object) -> date | None:
    if not isinstance(value, str):
        return None
    folded = _fold(value)
    if "bat cu khi nao" in folded and "nhan viec" in folded:
        return date.today()
    for pattern in ("%m/%d/%y", "%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value.strip(), pattern).date()
        except ValueError:
            continue
    return None


def _facet(records: list[dict], field: str) -> list[dict]:
    counts = Counter(value.strip() for record in records
        if isinstance((value := record.get(field)), str) and value.strip())
    return [{"value": value, "count": counts[value]} for value in sorted(counts)]


def _actual_experience(record: dict) -> CandidateActualExperience:
    result = read_actual_experience(record.get("experience_summary"),
        record.get("submitted_date"), record.get("experience_years"))
    return CandidateActualExperience(total_months=result.total_months,
        verdict=result.verdict, periods=tuple(
            f"{item.start} – {item.end or 'nay'}" for item in result.periods))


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
    return resolve_rule(rules, block, position)


# Repeat list requests reuse per-applicant results: the key holds the rule's content and every
# record field the score reads, so a changed rule, answer or document gives a new entry.
_SCORED: dict[bytes, tuple] = {}


def _rule_key(rule) -> str:
    return "" if rule is None else json.dumps(serializable_rules({"blocks": {"r": rule},
        "positions": {}, "aliases": {}})["blocks"]["r"], ensure_ascii=False, sort_keys=True)


def _scored(rules, rule, rule_key: str, record: dict, files: list[dict],
        documents_known: bool = True) -> tuple:
    names = tuple(item["display_name"] for item in files)
    answers = record.get("form_answers")
    # Hashed, so no applicant text outlives its upload session in this process cache.
    key = hashlib.blake2b(repr((rule_key, record["block"], record["position"], names,
        record.get("experience_summary"), record.get("submitted_date"),
        str(record.get("experience_years")), record.get("highest_degree"), record.get("major"),
        answers.get(LICENCE_HEADER) if isinstance(answers, dict) else None,
        str(record.get("practising_certificate")), documents_known)).encode(), digest_size=16).digest()
    cached = _SCORED.get(key)
    if cached is None:
        status = completeness(record["block"], record["position"], list(names), rules)["doc_status"]
        _checklist, doc_done, doc_total, needs = _document_state(rule, files)
        fit = calculate_fit(record, rule, names, documents_known)
        present = frozenset(kind for kind, matched in type_documents(list(names)).items() if matched)
        if len(_SCORED) > 200_000:  # shortcut: whole-cache reset, fine for one app process
            _SCORED.clear()
        cached = _SCORED[key] = (status, doc_done, doc_total, needs, _fit_summary(fit), present)
    return cached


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
        min_fit: str | None = None, school: list[str] = Query(default=[]),
        major: list[str] = Query(default=[]), degree: list[str] = Query(default=[]),
        hospital: list[str] = Query(default=[]), channel: list[str] = Query(default=[]),
        work_type: list[str] = Query(default=[]), gender: list[str] = Query(default=[]),
        certificate: str | None = None,
        years_min: str | None = None, years_max: str | None = None,
        available_by: str | None = None, max_km: str | None = None,
        actual_experience: str | None = Query(None,
            pattern="^(khop|ngan_hon|dai_hon|chua_khai|khong_du)$"),
        fit_level: list[str] = Query(default=[]), max_fit: str | None = None,
        criterion: list[str] = Query(default=[]), education: list[str] = Query(default=[]),
        licence: list[str] = Query(default=[]), document: list[str] = Query(default=[])):
    try:
        page_size_value = int(page_size)
        if not 1 <= page_size_value <= 100:
            raise ValueError
    except ValueError:
        return _error(422, "invalid_page_size")
    if sort not in (None, "years_desc", "years_asc", "fit_desc", "fit_asc", "ai_fit_desc", "ai_fit_asc",
            "distance_asc", "distance_desc"):
        return _error(422, "invalid_sort")
    max_km_value = _integer_filter(max_km, "invalid_max_km", 10000)
    if isinstance(max_km_value, JSONResponse):
        return max_km_value
    min_fit_value = _integer_filter(min_fit, "invalid_min_fit")
    if isinstance(min_fit_value, JSONResponse):
        return min_fit_value
    max_fit_value = _integer_filter(max_fit, "invalid_max_fit")
    if isinstance(max_fit_value, JSONResponse):
        return max_fit_value
    if any(value not in LEVELS for value in fit_level):
        return _error(422, "invalid_fit_level")
    if any(value not in (*EDUCATION_LEVELS, "khong_ro") for value in education):
        return _error(422, "invalid_education")
    if any(value not in LICENCE_STATES for value in licence):
        return _error(422, "invalid_licence")
    criterion_filter = _pairs(criterion, None, CRITERION_STATUSES, "invalid_criterion")
    if isinstance(criterion_filter, JSONResponse):
        return criterion_filter
    document_filter = _pairs(document, CHECKLIST_ORDER, DOCUMENT_STATES, "invalid_document")
    if isinstance(document_filter, JSONResponse):
        return document_filter
    years_min_value = _integer_filter(years_min, "invalid_years_min")
    if isinstance(years_min_value, JSONResponse):
        return years_min_value
    years_max_value = _integer_filter(years_max, "invalid_years_max")
    if isinstance(years_max_value, JSONResponse):
        return years_max_value
    if years_min_value is not None and years_max_value is not None \
            and years_min_value > years_max_value:
        return _error(422, "invalid_years_range")
    if certificate not in (None, "", "co", "chua", "khong_ro"):
        return _error(422, "invalid_certificate")
    try:
        if available_by not in (None, "") and not re.fullmatch(
                r"[0-9]{4}-[0-9]{2}-[0-9]{2}", available_by):
            raise ValueError
        available_by_value = None if available_by in (None, "") else date.fromisoformat(available_by)
    except (TypeError, ValueError):
        return _error(422, "invalid_available_by")
    try:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "")
        store = request.app.state.storage.uploads
        store.ensure_available()
        _session, meta = store.get_session(session_id)
        rules = request.app.state.storage.rules.load()
    except UploadError as exc:
        return _error(exc.status, exc.code)
    except CompletenessConfigError as exc:
        return _error(500, exc.code)

    records = meta.get("candidate_records", [])
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
    lookup = candidate_code_lookup(record["candidate_code"] for record in records)
    # A session with only the Excel file has no files to check: file checks are unknown, not missing.
    documents_known = bool(attachments)
    attachments_by_code = {record["candidate_code"]: [] for record in records}
    for item in attachments:
        owner = attachment_owner(item, lookup)
        if owner is not None:
            attachments_by_code[owner].append(item)
    try:
        evaluations = request.app.state.storage.evaluations.snapshot()
    except EvaluationError:
        return _error(503, "evaluation_store_unavailable")
    entries = []
    pending_rules = False
    present_documents: dict[str, frozenset[str]] = {}
    rule_keys: dict[int, tuple[str, bool]] = {}  # rules stay referenced for the whole request
    for record in records:
        files = attachments_by_code[record["candidate_code"]]
        rule = _rule(rules, record["block"], record["position"])
        if id(rule) not in rule_keys:
            rule_keys[id(rule)] = (_rule_key(rule), rule_is_default(rules, rule))
        rule_key, is_default = rule_keys[id(rule)]
        pending_rules = pending_rules or is_default
        status, doc_done, doc_total, needs, fit, present = _scored(rules, rule, rule_key, record, files,
            documents_known)
        present_documents[record["candidate_code"]] = present
        item = CandidateListItem(code=record["candidate_code"], name=record["full_name"],
            khoi=record["block"], position=record["position"], department=record["department"],
            job_title=record.get("job_title") or "",
            years_experience=record["experience_years"],
            file_count=len(files), doc_status=status,
            cv_evaluation=request.app.state.storage.evaluations.effective(
                record, evaluations)[0] or "", doc_done=doc_done,
            doc_total=doc_total, needs=needs, fit=fit,
            ai_fit=CandidateAIFit(percent=meta.get("ai_fits", {}).get(
                record["candidate_code"], {}).get("percent")),
            area=record.get("area", "Không xác định"), distance_km=record.get("distance_km"))
        entries.append((record, item))

    facets = {"position": sorted({item.position for _, item in entries if item.position}),
        "doc_status": sorted({item.doc_status for _, item in entries}),
        "cv_evaluation": sorted({item.cv_evaluation or "chua_danh_gia" for _, item in entries}),
        **{field: _facet(records, source) for field, source in {
            "school": "school", "major": "major", "degree": "highest_degree",
            "hospital": "hospital", "channel": "channel", "work_type": "work_type",
            "gender": "gender"}.items()}}
    needle = _fold(q.strip())
    selections = {"school": school, "major": major, "highest_degree": degree,
        "hospital": hospital, "channel": channel, "work_type": work_type, "gender": gender}
    entries_without_evaluation = [(record, item) for record, item in entries if (not needle or needle in _fold(item.name)
        or needle in _fold(item.code)) and (position is None or item.position == position)
        and all(not values or record.get(field, "") in values
            for field, values in selections.items())
        and (certificate in (None, "") or record.get("practising_certificate") == {
            "co": True, "chua": False, "khong_ro": None}[certificate])
        and (years_min_value is None and years_max_value is None or
            (experience_years := _experience_years(record.get("experience_years"))) is not None
            and (years_min_value is None or experience_years >= years_min_value)
            and (years_max_value is None or experience_years <= years_max_value))
        and (available_by_value is None or
            (_available_date(record.get("available_from")) is not None
                and _available_date(record.get("available_from")) <= available_by_value))]
    if max_km_value is not None:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if item.distance_km is not None and item.distance_km <= max_km_value]
    if min_fit_value is not None or max_fit_value is not None:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if item.fit.percent is not None
            and (min_fit_value is None or item.fit.percent >= min_fit_value)
            and (max_fit_value is None or item.fit.percent <= max_fit_value)]
    if education:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if (_education(record.get("highest_degree", "")) or "khong_ro") in education]
    if licence:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if (licence_state(record) or "khong_ro") in licence]
    if document_filter:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if all(("present" if kind in present_documents[record["candidate_code"]] else "missing")
                in states for kind, states in document_filter.items())]
    if criterion_filter:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if all(any(entry.status in states for entry in item.fit.criteria
                if key in (entry.id, f"{entry.group}.{entry.id}")) for key, states in criterion_filter.items())]
    verdicts = {"khop": "Khớp", "ngan_hon": "Ngắn hơn số năm khai",
        "dai_hon": "Dài hơn số năm khai", "chua_khai": "Chưa khai số năm",
        "khong_du": "Không đủ mốc thời gian"}
    if actual_experience:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if _actual_experience(record).verdict == verdicts[actual_experience]]
    # Level counts use every other filter, so a level chip's number equals the list it opens.
    shown_without_level = [item for _, item in entries_without_evaluation
        if (doc_status is None or item.doc_status == doc_status)
        and _evaluation_matches(item.cv_evaluation, cv_evaluation)]
    level_counts = {level: sum(item.fit.level == level for item in shown_without_level)
        for level in LEVELS}
    criteria_facets: dict[str, dict] = {}
    for item in shown_without_level:
        for entry in item.fit.criteria:
            # A must-have and a bonus criterion may share an id ("experience"): key by both.
            key = f"{entry.group}.{entry.id}"
            facet = criteria_facets.setdefault(key, {"id": key, "label": entry.label,
                "group": entry.group, "counts": dict.fromkeys(CRITERION_STATUSES, 0)})
            facet["counts"][entry.status] += 1
    if fit_level:
        entries_without_evaluation = [(record, item) for record, item in entries_without_evaluation
            if item.fit.level in fit_level]
    evaluation_entries = [(record, item) for record, item in entries_without_evaluation
        if doc_status is None or item.doc_status == doc_status]
    evaluation_counts = {
        selected: sum(_evaluation_matches(item.cv_evaluation, selected)
            for _, item in evaluation_entries)
        for selected in ("da_danh_gia", "chua_danh_gia")}
    entries = [(record, item) for record, item in entries_without_evaluation
        if _evaluation_matches(item.cv_evaluation, cv_evaluation)]
    counts = {"all": len(entries),
        "du_ho_so": sum(item.doc_status == "du_ho_so" for _, item in entries),
        "can_bo_sung": sum(item.doc_status == "can_bo_sung" for _, item in entries)}
    items = [item for _, item in entries if doc_status is None or item.doc_status == doc_status]
    if sort and sort.startswith("years_"):
        direction = -1 if sort.endswith("desc") else 1
        items.sort(key=lambda item: ((experience_years := _experience_years(
            item.years_experience)) is None, direction * experience_years
            if experience_years is not None else 0))
    elif sort and sort.startswith("distance_"):
        direction = -1 if sort.endswith("desc") else 1
        items.sort(key=lambda item: (item.distance_km is None,
            direction * (item.distance_km or 0)))
    elif sort == "fit_desc":
        # Level first (Cao … Chưa đạt), then the score inside a level; never a protected trait.
        items.sort(key=lambda item: (LEVELS.index(item.fit.level), -(item.fit.percent or 0)))
    elif sort:
        ai_sort = sort.startswith("ai_")
        direction = -1 if sort.endswith("desc") else 1
        items.sort(key=lambda item: ((item.ai_fit.percent if ai_sort else item.fit.percent) is None,
            direction * ((item.ai_fit.percent if ai_sort else item.fit.percent) or 0)))
    start = (page - 1) * page_size_value
    # Reading summaries is slow on a first pass, so only the rows shown (and the filter) pay for it.
    record_of = {id(item): record for record, item in entries}
    shown = [item.model_copy(update={"actual_experience": _actual_experience(record_of[id(item)])})
        for item in items[start:start + page_size_value]]
    return CandidateListResponse(items=shown, total=len(items),
        page=page, page_size=page_size_value, facets=facets, counts=counts,
        evaluation_counts=evaluation_counts, level_counts=level_counts,
        criteria_facets=list(criteria_facets.values()), rules_pending=pending_rules)


@router.get("/{code}", response_model=CandidateDetailWithExperience)
def candidate_detail(request: Request, code: str, session_id: str, quick_view: bool = False):
    try:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "")
        store = request.app.state.storage.uploads
        store.ensure_available()
        session, meta = store.get_session(session_id, touch=False)
        rules = request.app.state.storage.rules.load()
    except UploadError as exc:
        return _error(exc.status, exc.code)
    except CompletenessConfigError as exc:
        return _error(500, exc.code)

    record = next((item for item in meta.get("candidate_records", [])
        if item["candidate_code"] == code), None)
    if record is None:
        return _error(404, "candidate_not_found")
    lookup = candidate_code_lookup(item["candidate_code"]
        for item in meta.get("candidate_records", []))
    attachments = [item for item in meta["files"].values()
        if item["kind"] == "attachment" and item.get("state", "ready") == "ready"
        and attachment_owner(item, lookup) == code]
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
    session_has_files = any(item["kind"] == "attachment" for item in meta["files"].values())
    fit = calculate_fit(record, rule, [item["display_name"] for item in attachments], session_has_files)
    requirements = CandidateRequirements(
        min_experience_years=rule["min_experience_years"] if rule else None,
        min_education=rule["min_education"] if rule else None)

    try:
        evaluations = request.app.state.storage.evaluations.snapshot()
    except EvaluationError:
        return _error(503, "evaluation_store_unavailable")
    cv_evaluation, evaluation_source = request.app.state.storage.evaluations.effective(
        record, evaluations)
    detail = CandidateDetailWithExperience(code=record["candidate_code"], name=record["full_name"],
        khoi=record["block"], position=record["position"], department=record["department"],
            job_title=record.get("job_title") or "",
        years_experience=record.get("experience_years"), actual_experience=_actual_experience(record),
        highest_degree=text("highest_degree"),
        specialty=text("specialty"), practising_certificate=record.get("practising_certificate"),
        licence_present=bool(record.get("licence_present")), licence_issue_date=text("licence_issue_date"),
        cme_cne=text("cme_cne"), availability=text("available_from"),
        submitted_date=text("submitted_date"), experience_summary=text("experience_summary"),
        previously_applied=text("previously_applied"), channel=text("channel"),
        hospital=text("hospital"), school=text("school"), major=text("major"),
        work_type=text("work_type"), form_answers=record.get("form_answers", {}),
        doc_status=status, cv_evaluation=cv_evaluation, evaluation_source=evaluation_source,
        interview_result=evaluation("interview_result"), files=_detail_files(session, attachments),
        experience=experience, checklist=checklist, requirements=requirements,
        fit=_fit_detail(fit), ai_fit=meta.get("ai_fits", {}).get(code),
        ai_result=meta.get("ai_results", {}).get(code))
    if quick_view:
        return JSONResponse(detail.model_dump(mode="json", exclude={"form_answers"}))
    return detail
