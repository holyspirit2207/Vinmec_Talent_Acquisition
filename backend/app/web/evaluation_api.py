"""Loopback-only writes to the local HR evaluation store."""
import json

from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool

from app.upload.evaluation_store import EvaluationError
from app.upload.store import UploadError, valid_id
from .rules_api import _error, _guard

MAX_EVALUATION_BODY_BYTES = 8 * 1024
router = APIRouter(prefix="/api/candidates", tags=["candidates"])


def _update(request, code, session_id, value):
    if not valid_id(session_id):
        return _error("upload_not_found", 404)
    store = request.app.state.storage.uploads
    try:
        store.ensure_available()
        _, meta = store.get_session(session_id)
    except UploadError as exc:
        return _error(exc.code, exc.status)
    record = next((item for item in meta.get("candidate_records", [])
        if item["candidate_code"] == code), None)
    if record is None:
        return _error("candidate_not_found", 404)
    if getattr(request.app.state.storage.evaluations, "database", False):
        try:
            if not store.synthetic_sheet(session_id):
                return _error("database_synthetic_only", 403)
        except UploadError:
            return _error("database_synthetic_only", 403)
    try:
        evaluation, source = request.app.state.storage.evaluations.update(record, value)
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
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > MAX_EVALUATION_BODY_BYTES:
                return _error("invalid_evaluation", 422)
            body.extend(chunk)
        try:
            # Keep object pairs distinct from arrays and reject duplicate keys.
            fields = json.loads(body, object_pairs_hook=tuple)
        except (ValueError, RecursionError):
            return _error("invalid_evaluation", 422)
        if not isinstance(fields, tuple) or len(fields) != 1:
            return _error("invalid_evaluation", 422)
        name, value = fields[0]
        if name != "evaluation" or not isinstance(value, str):
            return _error("invalid_evaluation", 422)
    return await run_in_threadpool(_update, request, code, request.query_params.get("session_id", ""), value)
