"""Routes for the local UI export API."""

import re
from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict

from .jobs import JobError, JobManager
from .sources import local_available

router = APIRouter(prefix="/api/ui")


class StartBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: str


def error(code, status): return JSONResponse({"error": {"code": code}}, status_code=status)


def manager(request): return request.app.state.job_manager


def find(request, job_id):
    if not re.fullmatch(r"[0-9a-f]{32}", job_id): raise JobError("job_not_found")
    return manager(request).get(job_id)


@router.get("/sources")
def sources(request: Request):
    return {"sources": [{"id": "demo", "available": True},
        {"id": "local", "available": local_available(request.app.state.settings), "real_data": True}],
        "auth": "none", "loopback_only": True}


@router.post("/jobs", status_code=202)
def start(body: StartBody, request: Request):
    try:
        job = manager(request).start(body.source)
        return {"job_id": job.job_id, "state": "running"}
    except JobError as exc:
        return error(exc.code, 400 if exc.code == "unknown_source" else 409)


@router.get("/jobs/{job_id}")
def status(job_id: str, request: Request):
    try: return JobManager.view(find(request, job_id))
    except JobError as exc: return error(exc.code, 404)


@router.get("/jobs/{job_id}/candidates")
def candidates(job_id: str, request: Request):
    try: job = find(request, job_id)
    except JobError as exc: return error(exc.code, 404)
    if not job.result: return {"candidates": []}
    return {"candidates": [{"candidate_code": item.candidate_code,
        "attachment_count": len(item.attachments), "status": item.status.value}
        for item in job.result.manifest.dossiers]}


@router.post("/jobs/{job_id}/retry", status_code=202)
def retry(job_id: str, request: Request):
    try:
        job = manager(request).retry(find(request, job_id))
        return {"job_id": job.job_id, "state": "running", "attempt": job.attempt}
    except JobError as exc: return error(exc.code, 404 if exc.code == "job_not_found" else 409)


@router.get("/jobs/{job_id}/download")
def download(job_id: str, request: Request):
    try: job = find(request, job_id)
    except JobError as exc: return error(exc.code, 404)
    if job.state == "running": return error("job_not_finished", 409)
    if not job.result or not job.result.zip_path: return error("download_unavailable", 409)
    return FileResponse(job.result.zip_path, media_type="application/zip",
        filename=f"export-{job.job_id}.zip")
