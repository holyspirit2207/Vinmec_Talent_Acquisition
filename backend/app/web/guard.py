"""Network boundary checks for the unauthenticated local UI."""

from urllib.parse import urlsplit
import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse


def _error(code: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code}}, status_code=403)


class LoopbackGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if request.app.state.settings.demo_mode:
            return await call_next(request)
        if not (request.url.path == "/ui" or request.url.path.startswith(("/ui/", "/api/ui"))):
            return await call_next(request)
        peer = request.client.host if request.client else ""
        if peer not in {"127.0.0.1", "::1"}:
            return _error("forbidden_client")
        host = request.headers.get("host", "")
        match = re.fullmatch(r"(127\.0\.0\.1|localhost):([0-9]+)", host.lower())
        if match is None or not 1 <= int(match.group(2)) <= 65535:
            return _error("forbidden_host")
        origin = request.headers.get("origin")
        if origin:
            parsed = urlsplit(origin)
            if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != host.lower():
                return _error("forbidden_origin")
        if request.method == "POST" and request.headers.get("content-type", "").split(";", 1)[0].lower() != "application/json":
            return JSONResponse({"error": {"code": "unsupported_media_type"}}, status_code=415)
        return await call_next(request)
