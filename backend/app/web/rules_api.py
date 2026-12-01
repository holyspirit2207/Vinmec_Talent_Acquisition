"""Loopback-only completeness rules read/replace API."""
from __future__ import annotations
import asyncio
from urllib.parse import urlsplit
import re
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from app.upload.completeness import CompletenessConfigError, serializable_rules
from app.upload.rules_store import MAX_RULES_BYTES, RulesStoreError
from app.upload.store import UploadError

router = APIRouter(prefix="/api/rules", tags=["rules"])
def _error(code, status): return JSONResponse({"error": {"code": code}}, status_code=status)
def _guard(request):
    if request.app.state.settings.demo_mode: return None
    peer = request.client.host if request.client else ""
    if peer not in {"127.0.0.1", "::1"}: return _error("forbidden_client", 403)
    host = request.headers.get("host", ""); match = re.fullmatch(r"(127\.0\.0\.1|localhost):([0-9]+)", host.lower())
    if match is None or not 1 <= int(match.group(2)) <= 65535: return _error("forbidden_host", 403)
    origin = request.headers.get("origin")
    if origin:
        parsed = urlsplit(origin)
        if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != host.lower(): return _error("forbidden_origin", 403)
    if request.method == "PUT" and request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json": return _error("unsupported_media_type", 415)

@router.get("")
def get_rules(request: Request):
    if response := _guard(request): return response
    try:
        loaded = request.app.state.storage.rules.load()
        rules = serializable_rules(loaded)
        return {"rules": rules, "aliases": rules["aliases"], "positions": request.app.state.storage.uploads.list_positions(),
            "pending_blocks": sorted(loaded.get("pending_blocks", ())),
            "read_only": not request.app.state.settings.ui_real_data_enabled}
    except CompletenessConfigError as exc: return _error(exc.code, 500)
    except RulesStoreError as exc: return _error(exc.code, 503)
    except UploadError as exc: return _error(exc.code, exc.status)

@router.put("")
async def put_rules(request: Request):
    if response := _guard(request): return response
    if not request.app.state.settings.ui_real_data_enabled: return _error("rules_read_only", 403)
    declared = request.headers.get("content-length")
    if declared:
        try:
            if int(declared) > MAX_RULES_BYTES: return _error("rules_too_large", 413)
        except ValueError: return _error("rules_invalid", 400)
    body = bytearray()
    async for chunk in request.stream():
        body.extend(chunk)
        if len(body) > MAX_RULES_BYTES: return _error("rules_too_large", 413)
    try: return {"rules": await asyncio.to_thread(
        request.app.state.storage.rules.replace, bytes(body))}
    except RulesStoreError as exc: return _error(exc.code, 413 if exc.code == "rules_too_large" else 400 if exc.code == "rules_invalid" or exc.code.startswith("fit_") else 409)
