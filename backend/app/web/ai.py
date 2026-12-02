"""Manual, loopback-guarded AI routes with fake-only client injection."""

from __future__ import annotations

from collections.abc import Callable
import logging
import threading
from uuid import uuid4
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.ai.client import AIClientError, create_client
from app.ai.batch import BatchError, BatchManager, SCAN_CONCURRENCY
from app.ai.fit_estimate import calculate_fit_estimate
from app.ai.filter_intent import interpret
from app.ai.list_chat import (
    BLOCKED_INJECTION_REFUSAL,
    MAX_APPLICANTS,
    MAX_HISTORY,
    MAX_QUESTIONS_PER_SESSION,
    QUESTION_LIMIT_REFUSAL,
    REFUSAL,
    _GENDER_HELP,
    _has_term,
    _masked_context,
    answer_question,
    audit_question,
    build_scan_request,
    check_question,
    input_injection_blocked,
    validate_scan_answer,
)
from app.ai.notes import fold
from app.ai.prompt import MAX_TOKENS
from app.ai.notes import run_notes
from app.ai.pipeline import prepare_dossier, run_prepared
from app.ai.synthetic_gate import verify_synthetic_file
from app.config import env_source
from app.contracts import (
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    AIPreviewRequest,
    AIPreviewResponse,
    AITestConnectionRequest,
    AITestConnectionResponse,
)
from app.upload.store import UploadError, valid_id
from app.upload.completeness import fold, resolve_rule


router = APIRouter(prefix="/api/ui/ai", tags=["ai"])
FakeClient = Callable[[str], str]
_CONNECTION_PROBE = "Reply with the single word OK."
_batch_manager = BatchManager()
_FILTER_LOG = logging.getLogger("app.ai.filter_intent")


def _error(code: str, status: int = 400) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=status)


def _client(request: Request) -> FakeClient | None:
    injected = request.app.state.ai_fake_client
    if callable(injected):
        return injected
    if not hasattr(request.state, "ai_live_client"):
        request.state.ai_live_client = create_client(env_source())
    return request.state.ai_live_client


def _state(request: Request) -> str | None:
    if not request.app.state.settings.ai_enabled:
        return "off"
    budget = request.app.state.storage.ai_budget
    if budget is None:
        return "not_wired"
    if not getattr(budget, "ready", True):
        return "config_invalid"
    if _client(request) is None:
        return "config_invalid"
    return None


def _analyze_response(status: str, result: dict[str, object] | None = None):
    return AIAnalyzeResponse(status=status, result=result)


class _BudgetProbe:
    def __init__(self, budget):
        self.budget = budget
        self.exhausted = False

    def reserve(self, *args):
        result = self.budget.reserve(*args)
        self.exhausted = not result.ok
        return result

    def finish(self, *args):
        return self.budget.finish(*args)


class _ClientProbe:
    def __init__(self, client):
        self.client = client
        self.failed = False
        self.rate_limited = False

    def __call__(self, value):
        try:
            return self.client(value)
        except AIClientError as exc:
            if getattr(exc, "status_code", None) == 429:
                self.rate_limited = True
                raise
            self.failed = exc.args == ("ai_client_transport",)
            raise
        except TimeoutError:
            self.failed = True
            raise
        except Exception as exc:
            self.rate_limited = getattr(exc, "status_code", None) == 429
            raise


def _prepared(body, request: Request):
    try:
        store = request.app.state.storage.uploads
        store.ensure_available()
        sheet, cv, _record = store.ai_sources(body.upload_id, body.candidate_id)
    except UploadError as exc:
        return _error(exc.code, exc.status)
    return prepare_dossier(sheet, cv, request.app.state.settings.data_dir, body.candidate_id)


def _criteria(record: dict, rules_store) -> tuple[object, ...]:
    rules = rules_store.load()
    rule = resolve_rule(rules, record.get("block", ""), record.get("position", ""))
    # Only AI-rated criteria go to the model; kinds computed in code never reach it.
    return tuple(item for item in rule.get("fit_criteria", ())
        if item.get("kind", "ai") == "ai") if rule else ()


def _analyze_candidate(upload_id, candidate_id, settings, storage, client_source):
    store = storage.uploads
    sheet, cv, record = store.ai_sources(upload_id, candidate_id)
    prepared = prepare_dossier(sheet, cv, settings.data_dir, candidate_id)
    if prepared.reason in {"synthetic_only", "blocked_injection"}:
        return prepared.reason, None
    if not prepared.sendable:
        return "schema_failure", None
    client_value = client_source()
    if client_value is None:
        return "config_invalid", None
    budget = _BudgetProbe(storage.ai_budget)
    client = _ClientProbe(client_value)
    criteria = _criteria(record, storage.rules)
    result = run_prepared(prepared, candidate_id, upload_id, budget, client, criteria)
    if budget.exhausted:
        return "budget_exhausted", None
    if client.failed:
        return "connection_failed", None
    if client.rate_limited:
        return "rate_limited", None
    if not result.accepted:
        return (result.category if result.category in {
            "budget_exhausted", "blocked_injection", "synthetic_only"} else "schema_failure"), None
    payload = result.payload()
    if criteria:
        fit = calculate_fit_estimate(criteria, payload["criteria"])
        payload = {**payload, "fit": fit}
        store.save_ai_fit(upload_id, candidate_id, fit)
    saved = store.save_ai_result(upload_id, candidate_id, payload)
    try:
        notes = run_notes(prepared, candidate_id, upload_id, budget, client)
        if notes.accepted:
            store.save_ai_notes(upload_id, candidate_id, list(notes.notes))
    except Exception:
        pass
    return "ok", saved


@router.post("/preview", response_model=AIPreviewResponse)
def preview(body: AIPreviewRequest, request: Request):
    prepared = _prepared(body, request)
    if isinstance(prepared, JSONResponse):
        return prepared
    if not prepared.sendable:
        return AIPreviewResponse(counts={}, sample=(), text="", sendable=False,
            reason=prepared.reason)
    redacted = prepared.redacted
    counts = dict(redacted.preview.counts)
    sample = tuple(f"[[{category.upper()}_0001]]" for category in counts)
    return AIPreviewResponse(counts=counts, sample=sample, text=redacted.text,
        sendable=True, reason=prepared.reason)


@router.post("/analyze", response_model=AIAnalyzeResponse)
def analyze(body: AIAnalyzeRequest, request: Request):
    if not body.confirmed:
        return _error("confirmation_required")
    if not request.app.state.settings.ai_enabled:
        return _analyze_response("off")
    budget_store = request.app.state.storage.ai_budget
    if budget_store is None:
        return _analyze_response("not_wired")
    if not getattr(budget_store, "ready", True):
        return _analyze_response("config_invalid")
    try:
        status, payload = _analyze_candidate(body.upload_id, body.candidate_id,
            request.app.state.settings, request.app.state.storage, lambda: _client(request))
    except UploadError as exc:
        return _error(exc.code, 404)
    return _analyze_response(status, payload)


@router.post("/list-chat")
def list_chat(body: dict, request: Request):
    if request.app.state.settings.demo_mode:
        return _error("chat_unavailable_demo", 403)
    if type(body) is not dict or body.get("confirmed") is not True:
        return _error("confirmation_required")
    session_id = body.get("session_id")
    question = body.get("question")
    history = body.get("history", [])
    scope = body.get("scope")
    if (type(session_id) is not str or type(question) is not str
            or type(history) is not list or any(type(item) is not str for item in history)
            or (scope is not None and (type(scope) is not list
                or any(type(code) is not str for code in scope)))):
        return _error("invalid_request", 422)
    state = _state(request)
    if state:
        return _error(state)
    store = request.app.state.storage.uploads
    try:
        all_codes = store.ai_candidate_codes(session_id)
        selected = tuple(scope) if scope is not None else all_codes
        if len(set(selected)) != len(selected) or any(code not in all_codes for code in selected):
            return _error("invalid_scope", 422)
        if len(selected) > MAX_APPLICANTS:
            return _error("too_many_applicants", 422)
        return answer_question(session_id, question, tuple(history), selected, store,
            request.app.state.storage.ai_budget, _client(request))
    except UploadError as exc:
        return _error(exc.code, 404)
    except ValueError as exc:
        if str(exc) == "invalid_scope":
            return _error("invalid_scope", 422)
        return _error("invalid_request", 422)


def _scan_refusal(question: str, history: tuple[str, ...]) -> tuple[str, str] | None:
    kind = check_question(question)
    if kind:
        refusal = "too_long" if kind == "too_long" else REFUSAL
        folded = fold(question)
        if kind == "protected_attribute" and (_has_term(folded,
                ("gioi tinh", "nam gioi", "nu gioi", "gender"))):
            refusal += _GENDER_HELP
        return refusal, kind
    if input_injection_blocked(question) or any(input_injection_blocked(item) for item in history):
        return BLOCKED_INJECTION_REFUSAL, "blocked_injection"
    return None


@router.post("/list-chat/scan")
def list_chat_scan(body: dict, request: Request):
    if request.app.state.settings.demo_mode:
        return _error("chat_unavailable_demo", 403)
    if type(body) is not dict or body.get("confirmed") is not True:
        return _error("confirmation_required")
    session_id, question = body.get("session_id"), body.get("question")
    history, codes = body.get("history", []), body.get("codes")
    if (type(session_id) is not str or type(question) is not str or type(history) is not list
            or any(type(item) is not str for item in history) or type(codes) is not list
            or not codes or any(type(code) is not str for code in codes)):
        return _error("invalid_request", 422)
    state = _state(request)
    if state:
        return _error(state)
    store = request.app.state.storage.uploads
    try:
        all_codes = store.ai_candidate_codes(session_id)
        selected = tuple(codes)
        if (len(set(selected)) != len(selected) or any(code not in all_codes for code in selected)
                or len(selected) > MAX_APPLICANTS):
            return _error("invalid_scope", 422)
        refusal = _scan_refusal(question, tuple(history))
        if refusal:
            audit_question("scan", len(selected), {}, refusal[1], 0)
            return {"scope": list(selected), "match": [], "no_match": [], "unknown": [],
                "no_notes": [], "refusal": refusal[0], "refusal_type": refusal[1], "ai_calls": 0}
        if not store.claim_ai_question(session_id, MAX_QUESTIONS_PER_SESSION):
            audit_question("scan", len(selected), {}, "question_limit", 0)
            return {"scope": list(selected), "match": [], "no_match": [], "unknown": [],
                "no_notes": [], "refusal": QUESTION_LIMIT_REFUSAL,
                "refusal_type": "question_limit", "ai_calls": 0}
        safe_question, safe_history = _masked_context(store, session_id, all_codes,
            question, tuple(history[-MAX_HISTORY:]))
        client = _client(request)
        calls = {"count": 0}
        calls_lock = threading.Lock()
        scan_nonce = uuid4().hex

        def scan(code):
            sheet, cv, _record = store.ai_sources(session_id, code)
            prepared = prepare_dossier(sheet, cv, request.app.state.settings.data_dir, code)
            if not prepared.sendable or prepared.redacted is None:
                return {"verdict": "unknown", "reason": prepared.reason, "quotes": []}
            prompt = build_scan_request(safe_question, safe_history, prepared.redacted,
                uuid4().hex)
            tokens = sum(len(message["content"]) for message in prompt["messages"]) // 4 + 1
            reserved = request.app.state.storage.ai_budget.reserve(
                f"list-scan-{scan_nonce}-{code}", session_id, max(1, tokens + MAX_TOKENS))
            if not reserved.ok:
                return {"verdict": "unknown", "reason": "budget_exhausted", "quotes": []}
            with calls_lock:
                calls["count"] += 1
            try:
                result = validate_scan_answer(client(prompt), prepared.redacted.text)
                finished = request.app.state.storage.ai_budget.finish(
                    reserved.reservation, session_id, True, "fast")
                return result if finished.ok else {
                    "verdict": "unknown", "reason": "budget_exhausted", "quotes": []}
            except Exception:
                try:
                    request.app.state.storage.ai_budget.finish(
                        reserved.reservation, session_id, False)
                except Exception:
                    pass
                return {"verdict": "unknown", "reason": "provider_error", "quotes": []}

        def completed(job):
            results = BatchManager.view(job).get("results", {})
            counts = {key: sum(item.get("verdict") == key for item in results.values())
                for key in ("match", "no_match", "unknown")}
            counts["no_notes"] = 0
            audit_question("scan", len(selected), counts, None, calls["count"])

        job = _batch_manager.start(session_id, selected, scan, store,
            collect_results=True, on_complete=completed, concurrency=SCAN_CONCURRENCY)
        return _batch_manager.view(job)
    except UploadError as exc:
        return _error(exc.code, 404)
    except BatchError as exc:
        return _error(exc.code, 409)


@router.get("/list-chat/scan/{job_id}")
def list_chat_scan_status(job_id: str, request: Request):
    store = request.app.state.storage.uploads
    try:
        return _batch_manager.view(_batch_manager.get(job_id, store))
    except BatchError as exc:
        return _error(exc.code, 404)


@router.post("/batch/preview")
def batch_preview(body: dict, request: Request):
    if request.app.state.settings.demo_mode:
        return _error("batch_unavailable_demo", 403)
    session_id = body.get("session_id") if type(body) is dict else None
    rerun = body.get("rerun", False) if type(body) is dict else False
    count_only = body.get("count_only", False) if type(body) is dict else False
    if (type(session_id) is not str or type(rerun) is not bool
            or type(count_only) is not bool):
        return _error("invalid_request", 422)
    store = request.app.state.storage.uploads
    try:
        if count_only:
            all_codes = store.ai_candidate_codes(session_id)
            pending_codes = store.ai_pending_codes(session_id)
            return {"pending": len(pending_codes),
                "analysed": len(all_codes) - len(pending_codes),
                "eligible": len(all_codes if rerun else pending_codes)}
        sheet, sources, pending_codes = store.ai_batch_sources(session_id)
        all_codes = tuple(sources)
        codes = all_codes if rerun else pending_codes
    except UploadError as exc:
        return _error(exc.code, 404)
    summary = {"pending": len(pending_codes),
        "analysed": len(all_codes) - len(pending_codes), "eligible": len(codes)}
    if not codes:
        return {**summary, "counts": {}, "sample": [], "text": "", "sendable": False,
            "reason": "no_candidates", "enabled": request.app.state.settings.ai_enabled}
    sheet_gate = (verify_synthetic_file(sheet, request.app.state.settings.data_dir)
        if sheet is not None else None)
    if sheet_gate is None or not sheet_gate.allowed:
        return {**summary, "counts": {}, "sample": [], "text": "", "sendable": False,
            "reason": "synthetic_only", "enabled": request.app.state.settings.ai_enabled}
    prepared = None
    for code in codes:
        cv, _record = sources[code]
        try:
            if cv is not None:
                store.validate_ai_source(cv)
            candidate = prepare_dossier(sheet, cv, request.app.state.settings.data_dir, code,
                sheet_gate=sheet_gate)
        except UploadError as exc:
            return _error(exc.code, exc.status)
        if prepared is None or candidate.sendable:
            prepared = candidate
        if candidate.sendable:
            break
    counts = dict(prepared.redacted.preview.counts) if prepared.sendable else {}
    sample = [f"[[{category.upper()}_0001]]" for category in counts]
    return {**summary, "counts": counts, "sample": sample,
        "text": prepared.redacted.text if prepared.sendable else "", "sendable": prepared.sendable,
        "reason": prepared.reason, "enabled": request.app.state.settings.ai_enabled}


@router.get("/batch/config")
def batch_config(request: Request):
    demo = request.app.state.settings.demo_mode
    return {"enabled": request.app.state.settings.ai_enabled and not demo,
        "reason": "batch_unavailable_demo" if demo else None}


@router.post("/batch")
def batch_start(body: dict, request: Request):
    if request.app.state.settings.demo_mode:
        return _error("batch_unavailable_demo", 403)
    if body.get("confirmed") is not True:
        return _error("confirmation_required")
    session_id = body.get("session_id")
    rerun = body.get("rerun", False)
    if type(session_id) is not str or type(rerun) is not bool:
        return _error("invalid_request", 422)
    state = _state(request)
    if state:
        return _error(state)
    store = request.app.state.storage.uploads
    try:
        sheet, sources, pending_codes = store.ai_batch_sources(session_id)
        codes = tuple(sources) if rerun else pending_codes
        sheet_gate = (verify_synthetic_file(sheet, request.app.state.settings.data_dir)
            if sheet is not None else None)
        if sheet_gate is None or not sheet_gate.allowed:
            return _batch_manager.view(_batch_manager.refused(
                session_id, codes, "synthetic_only"))
        client_value = _client(request)
        def batch_client():
            return client_value

        def batch_analyze(code):
            try:
                return _analyze_candidate(session_id, code, request.app.state.settings,
                    request.app.state.storage, batch_client)[0]
            except UploadError:
                return "upload_not_found"

        job = _batch_manager.start(session_id, codes,
            batch_analyze, store)
    except UploadError as exc:
        return _error(exc.code, 404)
    except BatchError as exc:
        return _error(exc.code, 409)
    return _batch_manager.view(job)


@router.get("/batch/active")
def batch_active(session_id: str, request: Request):
    if request.app.state.settings.demo_mode:
        return _error("batch_unavailable_demo", 403)
    store = request.app.state.storage.uploads
    try:
        return _batch_manager.view(_batch_manager.active(session_id, store))
    except BatchError as exc:
        return _error(exc.code, 404)


@router.get("/batch/{job_id}")
def batch_status(job_id: str, request: Request):
    store = request.app.state.storage.uploads
    try:
        return _batch_manager.view(_batch_manager.get(job_id, store))
    except BatchError as exc:
        return _error(exc.code, 404)


@router.post("/batch/{job_id}/cancel")
def batch_cancel(job_id: str, request: Request):
    store = request.app.state.storage.uploads
    try:
        return _batch_manager.view(_batch_manager.cancel(job_id, store))
    except BatchError as exc:
        return _error(exc.code, 404)


@router.post("/test-connection", response_model=AITestConnectionResponse)
def test_connection(_body: AITestConnectionRequest, request: Request):
    state = _state(request)
    if state:
        return AITestConnectionResponse(
            status=state, model_category="none", latency_bucket="none"
        )
    budget = request.app.state.storage.ai_budget
    reserved = budget.reserve("connection-test", "connection-test", 1)
    if not reserved.ok:
        return AITestConnectionResponse(
            status="budget_exhausted", model_category="none", latency_bucket="none"
        )
    reservation = reserved.reservation
    client = _client(request)
    try:
        client(_CONNECTION_PROBE)
    except (AIClientError, TimeoutError):
        try:
            budget.finish(reservation, "connection-test", False)
        except Exception:
            pass
        return AITestConnectionResponse(
            status="connection_failed", model_category="none", latency_bucket="none"
        )
    except Exception:
        try:
            budget.finish(reservation, "connection-test", False)
        except Exception:
            pass
        raise
    finished = budget.finish(reservation, "connection-test", True, "fast")
    status = "ok" if finished.ok else "schema_failure"
    injected = request.app.state.ai_fake_client
    return AITestConnectionResponse(
        status=status,
        model_category="injected_fake" if callable(injected) and client is injected else "live",
        latency_bucket="fast",
    )


@router.post("/filter-intent")
def filter_intent(body: dict, request: Request):
    """Typed request → list filters. Local provider only: nothing leaves this machine."""
    if type(body) is not dict or type(body.get("session_id")) is not str \
            or type(body.get("question")) is not str:
        return _error("invalid_request", 422)
    try:
        if not valid_id(body["session_id"]):
            raise UploadError(404, "upload_not_found", "")
        store = request.app.state.storage.uploads
        store.ensure_available()
        _session, meta = store.get_session(body["session_id"], touch=False)
    except UploadError as exc:
        return _error(exc.code, exc.status)
    records = meta.get("candidate_records", [])
    context = {"positions": sorted({item.get("position") for item in records
            if isinstance(item.get("position"), str) and item["position"]}),
        "hospitals": sorted({item.get("hospital") for item in records
            if isinstance(item.get("hospital"), str) and item["hospital"]})}
    result = interpret(body["question"], context)
    _FILTER_LOG.info("ai_filter_intent status=%s keys=%s provider=local", result["status"],
        ",".join(sorted(result["filters"])) or "none")
    return {**result, "provider": "local"}
