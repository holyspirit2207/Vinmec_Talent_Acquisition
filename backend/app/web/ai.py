"""Manual, loopback-guarded AI routes with fake-only client injection."""

from __future__ import annotations

from collections.abc import Callable
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.ai.client import AIClientError, create_client
from app.ai.fit_estimate import calculate_fit_estimate
from app.ai.pipeline import prepare_dossier, run_prepared
from app.config import env_source
from app.contracts import (
    AIAnalyzeRequest,
    AIAnalyzeResponse,
    AIPreviewRequest,
    AIPreviewResponse,
    AITestConnectionRequest,
    AITestConnectionResponse,
)
from app.upload.store import UploadError, UploadStore
from app.upload.completeness import fold, load_rules


router = APIRouter(prefix="/api/ui/ai", tags=["ai"])
FakeClient = Callable[[str], str]
_CONNECTION_PROBE = "Reply with the single word OK."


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
    budget = request.app.state.ai_budget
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

    def __call__(self, value):
        try:
            return self.client(value)
        except AIClientError as exc:
            self.failed = exc.args == ("ai_client_transport",)
            raise
        except TimeoutError:
            self.failed = True
            raise


def _prepared(body, request: Request):
    try:
        store = UploadStore(request.app.state.settings.data_dir)
        store.ensure_available()
        sheet, cv, _record = store.ai_sources(body.upload_id, body.candidate_id)
    except UploadError as exc:
        return _error(exc.code, 404)
    return prepare_dossier(sheet, cv, request.app.state.settings.data_dir, body.candidate_id)


def _criteria(record: dict, data_dir) -> tuple[object, ...]:
    rules = load_rules(data_dir)
    position = record.get("position", "")
    canonical = rules["aliases"].get(fold(position), position)
    rule = rules["positions"].get(canonical, rules["blocks"].get(record.get("block", "")))
    return tuple(rule.get("fit_criteria", ())) if rule else ()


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
    budget_store = request.app.state.ai_budget
    if budget_store is None:
        return _analyze_response("not_wired")
    if not getattr(budget_store, "ready", True):
        return _analyze_response("config_invalid")
    prepared = _prepared(body, request)
    if isinstance(prepared, JSONResponse):
        return prepared
    if prepared.reason == "synthetic_only":
        return _analyze_response("synthetic_only")
    if prepared.reason == "blocked_injection":
        return _analyze_response("blocked_injection")
    if not prepared.sendable:
        return _analyze_response("schema_failure")
    client_value = _client(request)
    if client_value is None:
        return _analyze_response("config_invalid")
    budget = _BudgetProbe(request.app.state.ai_budget)
    client = _ClientProbe(client_value)
    store = UploadStore(request.app.state.settings.data_dir)
    _sheet, _cv, record = store.ai_sources(body.upload_id, body.candidate_id)
    criteria = _criteria(record, request.app.state.settings.data_dir)
    result = run_prepared(prepared, body.candidate_id, body.upload_id, budget, client, criteria)
    if budget.exhausted:
        return _analyze_response("budget_exhausted")
    if client.failed:
        return _analyze_response("connection_failed")
    if not result.accepted:
        return _analyze_response(result.category if result.category in {
            "budget_exhausted", "blocked_injection", "synthetic_only"} else "schema_failure")
    payload = result.payload()
    if criteria:
        fit = calculate_fit_estimate(criteria, payload["criteria"])
        payload = {**payload, "fit": fit}
        store.save_ai_fit(body.upload_id, body.candidate_id, fit)
    payload = store.save_ai_result(body.upload_id, body.candidate_id, payload)
    return _analyze_response("ok", payload)


@router.post("/test-connection", response_model=AITestConnectionResponse)
def test_connection(_body: AITestConnectionRequest, request: Request):
    state = _state(request)
    if state:
        return AITestConnectionResponse(
            status=state, model_category="none", latency_bucket="none"
        )
    budget = request.app.state.ai_budget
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
