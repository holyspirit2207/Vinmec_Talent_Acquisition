"""Optional shared-password authentication for the local staff application."""

from __future__ import annotations

import hashlib
import hmac
from html import escape
from pathlib import Path
import re
import threading
import time
from urllib.parse import parse_qs, urlsplit

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

COOKIE = "vinmec_staff_session"
MAX_FAILURES = 10
FAILURE_WINDOW = 10 * 60
SESSION_SECONDS = 8 * 60 * 60
LOGIN_TEMPLATE = Path(__file__).with_name("static") / "login.html"
FONT_NAME = re.compile(
    r"be-vietnam-pro-(latin|latin-ext|vietnamese)-(400|600|700)-normal\.woff2"
)
CSP = "default-src 'self'; frame-ancestors 'none'"


class FailureLimiter:
    def __init__(self):
        self.failures: dict[str, list[float]] = {}
        self.in_flight: dict[str, int] = {}
        self.lock = threading.Lock()

    def reserve(self, peer: str, now: float) -> bool:
        with self.lock:
            recent = [value for value in self.failures.get(peer, [])
                if now - value < FAILURE_WINDOW]
            self.failures[peer] = recent
            if len(recent) + self.in_flight.get(peer, 0) >= MAX_FAILURES:
                return False
            self.in_flight[peer] = self.in_flight.get(peer, 0) + 1
            return True

    def failed(self, peer: str, now: float) -> None:
        with self.lock:
            self._release(peer)
            self.failures.setdefault(peer, []).append(now)

    def succeeded(self, peer: str) -> None:
        with self.lock:
            self._release(peer)
            self.failures.pop(peer, None)

    def release(self, peer: str) -> None:
        with self.lock:
            self._release(peer)

    def _release(self, peer: str) -> None:
        count = self.in_flight.get(peer, 0)
        if count <= 1:
            self.in_flight.pop(peer, None)
        else:
            self.in_flight[peer] = count - 1


def allowed_font_path(path: str) -> bool:
    prefix = "/ui/fonts/"
    return path.startswith(prefix) and FONT_NAME.fullmatch(path.removeprefix(prefix)) is not None


def login_response(*, demo: bool = False, error: str = "", status_code: int = 200) -> HTMLResponse:
    content = LOGIN_TEMPLATE.read_text(encoding="utf-8")
    if demo:
        content = content.replace("Đăng nhập nhân sự", "Đăng nhập bản demo")
        content = content.replace('action="/login"', 'action="/demo/login"')
        content = content.replace('class="login-demo-notice" hidden', 'class="login-demo-notice"')
    alert = f'<p class="login-error" role="alert">{escape(error)}</p>' if error else ""
    content = content.replace("<!-- LOGIN_ERROR -->", alert)
    return HTMLResponse(content, status_code=status_code, headers={
        "Content-Security-Policy": CSP, "Cache-Control": "no-cache",
    })


def _secret(settings) -> bytes:
    return settings.staff_secret.get_secret_value().encode()


def _token(settings, now: int) -> str:
    expires = str(now + SESSION_SECONDS)
    signature = hmac.new(_secret(settings), expires.encode(), hashlib.sha256).hexdigest()
    return f"{expires}.{signature}"


def _valid_token(settings, token: str, now: int) -> bool:
    try:
        expires, supplied = token.split(".", 1)
        expected = hmac.new(_secret(settings), expires.encode(), hashlib.sha256).hexdigest()
        return int(expires) >= now and hmac.compare_digest(supplied, expected)
    except (AttributeError, TypeError, ValueError):
        return False


def _api(path: str) -> bool:
    return path == "/api" or path.startswith("/api/")


def _same_origin(request: Request) -> bool:
    supplied = request.headers.get("origin") or request.headers.get("referer")
    if not supplied:
        return False
    parsed = urlsplit(supplied)
    return parsed.scheme == request.url.scheme and parsed.netloc.lower() == request.url.netloc.lower()


class StaffAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.limiter = FailureLimiter()

    async def dispatch(self, request: Request, call_next):
        settings = request.app.state.settings
        if not settings.staff_auth_enabled:
            if request.url.path == "/login":
                return JSONResponse({"detail": "Not Found"}, status_code=404)
            return await call_next(request)
        path = request.url.path
        if request.method == "GET" and (
            path in {"/login", "/ui/app.css"} or allowed_font_path(path)
        ):
            return await call_next(request)
        if request.method == "POST" and path == "/login":
            return await self._login(request)
        if not _valid_token(settings, request.cookies.get(COOKIE, ""), int(time.time())):
            if request.method == "GET" and not _api(path):
                return RedirectResponse("/login", status_code=303)
            return JSONResponse({"error": {"code": "login_required"}}, status_code=401)
        if request.method == "POST" and path == "/logout":
            if not _same_origin(request):
                return JSONResponse({"error": {"code": "forbidden_origin"}}, status_code=403)
            response = RedirectResponse("/login", status_code=303)
            response.delete_cookie(COOKIE, path="/", secure=request.url.scheme == "https",
                httponly=True, samesite="strict")
            return response
        return await call_next(request)

    async def _login(self, request: Request):
        now = time.monotonic()
        peer = request.client.host if request.client else ""
        if not self.limiter.reserve(peer, now):
            return login_response(
                error="Bạn đã thử quá nhiều lần. Vui lòng thử lại sau 10 phút.",
                status_code=429,
            )
        try:
            body = await request.body()
            password = parse_qs(body.decode("utf-8", "replace")).get("password", [""])[0]
            expected = request.app.state.settings.staff_password.get_secret_value()
            matches = hmac.compare_digest(password.encode(), expected.encode())
        except BaseException:
            self.limiter.release(peer)
            raise
        if not matches:
            self.limiter.failed(peer, now)
            return login_response(error="Mật khẩu không đúng.", status_code=401)
        self.limiter.succeeded(peer)
        response = RedirectResponse("/ui", status_code=303)
        response.set_cookie(COOKIE, _token(request.app.state.settings, int(time.time())),
            max_age=SESSION_SECONDS, secure=request.url.scheme == "https", httponly=True,
            samesite="strict", path="/")
        return response
