"""FastAPI application entry point."""

import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from .config import Settings, get_settings
from .web.guard import LoopbackGuardMiddleware
from .web.jobs import JobManager
from .web.page import router as page_router
from .web.routes import router
from .web.uploads import router as upload_router
from .web.candidates_api import router as candidates_router
from .web.rules_api import router as rules_router
from .upload.store import UploadError, UploadStore

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    app = FastAPI(title="Recruitment Dossier API", version="0.1.0")
    app.state.settings = settings or get_settings()
    app.state.job_manager = JobManager(app.state.settings)
    app.add_middleware(LoopbackGuardMiddleware)
    app.include_router(page_router)
    app.include_router(router)
    app.include_router(upload_router)
    app.include_router(candidates_router)
    app.include_router(rules_router)

    try:
        UploadStore(app.state.settings.data_dir).purge_all()
    except UploadError as exc:
        log.warning("Upload startup cleanup skipped error_code=%s", exc.code)

    @app.exception_handler(Exception)
    async def internal_error(_request: Request, _exc: Exception):
        log.error("UI request failed error_code=internal_error")
        return JSONResponse({"error": {"code": "internal_error"}}, status_code=500)

    @app.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app


app = create_app()
