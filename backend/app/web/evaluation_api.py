"""Loopback-only writes to the local HR evaluation store."""
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from app.upload.evaluation_store import EvaluationError, EvaluationStore
from app.upload.store import UploadError, UploadStore, valid_id
from .rules_api import _error, _guard

router = APIRouter(prefix="/api/candidates", tags=["candidates"])


def _update(request, code, session_id, value):
    if not valid_id(session_id):
        return _error("upload_not_found", 404)
    data_dir = request.app.state.settings.data_dir
    store = UploadStore(data_dir)
    try:
        store.ensure_available()
        _, meta = store.get_session(session_id)
    except UploadError:
        return _error("upload_not_found", 404)
    record = next((item for item in meta.get("candidate_records", [])
        if item["candidate_code"] == code), None)
    if record is None:
        return _error("candidate_not_found", 404)
    try:
        evaluation, source = EvaluationStore(data_dir).update(record, value)
    except EvaluationError as exc:
        error = str(exc)
        return _error(error, {"evaluation_store_corrupt": 409,
            "evaluation_store_unavailable": 503}.get(error, 422))
    return {"evaluation": evaluation, "source": source}


@router.api_route("/{code}/evaluation", methods=["PUT", "DELETE"])
async def update_evaluation(request: Request, code: str):
    if request.app.state.settings.demo_mode:
        return _error("demo_read_only", 403)
    if response := _guard(request):
        return response
    value = None
    if request.method == "PUT":
        try:
            body = await request.json()
        except ValueError:
            return _error("invalid_evaluation", 422)
        if not isinstance(body, dict) or not isinstance(body.get("evaluation"), str):
            return _error("invalid_evaluation", 422)
        value = body["evaluation"]
    return await run_in_threadpool(_update, request, code, request.query_params.get("session_id", ""), value)
