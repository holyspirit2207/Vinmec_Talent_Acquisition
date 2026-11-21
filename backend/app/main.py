"""FastAPI application entry point."""

import logging
import sys
import time

from fastapi import FastAPI, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .config import Settings, get_settings
from .web.guard import LoopbackGuardMiddleware
from .web.demo_mode import DemoAuthMiddleware, DemoReadOnlyMiddleware, preload_demo
from .web.staff_auth import StaffAuthMiddleware
from .web.jobs import JobManager
from .web.page import router as page_router
from .web.routes import router
from .web.uploads import router as upload_router
from .web.candidates_api import router as candidates_router
from .web.evaluation_api import router as evaluation_router
from .web.rules_api import router as rules_router
from .web.ai import router as ai_router
from .web.smartsheet_preview import ConnectionStore, router as smartsheet_preview_router
from .upload.store import UploadError, UploadStore
from .ai.budget import BudgetStore

log = logging.getLogger(__name__)


def _configure_ai_audit_log() -> None:
    audit_log = logging.getLogger("app.ai.list_chat")
    handler = next((item for item in audit_log.handlers
        if getattr(item, "_ai_list_audit", False)), None)
    if handler is None:
        handler = logging.StreamHandler()
        handler.setLevel(logging.INFO)
        handler.setFormatter(logging.Formatter("%(message)s"))
        handler._ai_list_audit = True
        audit_log.addHandler(handler)
    else:
        with handler.lock:
            handler.stream = sys.stderr
    audit_log.setLevel(logging.INFO)
    audit_log.propagate = False


def create_app(settings: Settings | None = None, *, ai_client=None, ai_budget=None,
               smartsheet_transport=None) -> FastAPI:
    _configure_ai_audit_log()
    app = FastAPI(title="Recruitment Dossier API", version="0.1.0")
    app.state.settings = settings or get_settings()
    app.state.job_manager = JobManager(app.state.settings)
    app.state.ai_fake_client = ai_client
    app.state.ai_budget = ai_budget
    app.state.smartsheet_transport = smartsheet_transport
    app.state.smartsheet_connections = ConnectionStore()
    if app.state.settings.demo_mode:
        preload_demo(app.state.settings)
    if (
        app.state.settings.ai_enabled
        and app.state.ai_budget is None
        and app.state.settings.ai_monthly_token_cap is not None
    ):
        app.state.ai_budget = BudgetStore(
            app.state.settings.data_dir,
            app.state.settings.ai_monthly_token_cap,
            time.time,
        )
    app.add_middleware(LoopbackGuardMiddleware)
    app.add_middleware(DemoReadOnlyMiddleware)
    app.add_middleware(DemoAuthMiddleware)
    app.add_middleware(StaffAuthMiddleware)
    app.include_router(page_router)
    app.include_router(router)
    app.include_router(upload_router)
    app.include_router(candidates_router)
    app.include_router(rules_router)
    app.include_router(evaluation_router)
    app.include_router(ai_router)
    app.include_router(smartsheet_preview_router)

    try:
        if not app.state.settings.demo_mode:
            UploadStore(app.state.settings.data_dir).purge_all()
    except UploadError as exc:
        log.warning("Upload startup cleanup skipped error_code=%s", exc.code)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith(("/api/ui/ai/", "/api/smartsheet/")):
            return JSONResponse({"error": {"code": "invalid_request"}}, status_code=422)
        return await request_validation_exception_handler(request, exc)

    @app.exception_handler(Exception)
    async def internal_error(_request: Request, _exc: Exception):
        log.error("UI request failed error_code=internal_error")
        return JSONResponse({"error": {"code": "internal_error"}}, status_code=500)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
