"""Password authentication and deterministic synthetic preload for hosted demo mode."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
from pathlib import Path
import stat
import threading
import time
from urllib.parse import parse_qs

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX
from app.upload.store import UploadStore

COOKIE = "vinmec_demo_session"
MAX_FAILURES = 10
FAILURE_WINDOW = 10 * 60
SESSION_SECONDS = 8 * 60 * 60
LOGIN_ASSETS = {"/demo/login", "/ui/app.css"}


def _secret(settings) -> bytes:
    return settings.demo_secret.get_secret_value().encode()


def demo_session_id(settings) -> str:
    return hmac.new(_secret(settings), b"vinmec-demo-session", hashlib.sha256).hexdigest()[:32]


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
    return path.startswith("/api/") or path == "/api"


class DemoAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app):
        super().__init__(app)
        self.failures: dict[str, list[float]] = {}
        self.lock = threading.Lock()

    async def dispatch(self, request: Request, call_next):
        settings = request.app.state.settings
        if not settings.demo_mode:
            return await call_next(request)
        path = request.url.path
        if request.method == "GET" and path in LOGIN_ASSETS:
            return await call_next(request)
        if request.method == "POST" and path == "/demo/login":
            return await self._login(request)
        if path == "/demo/logout":
            response = RedirectResponse("/demo/login", status_code=303)
            response.delete_cookie(COOKIE, path="/", secure=True, httponly=True,
                samesite="lax")
            return response
        if not _valid_token(settings, request.cookies.get(COOKIE, ""), int(time.time())):
            if _api(path):
                return JSONResponse({"error": {"code": "demo_login_required"}}, status_code=401)
            return RedirectResponse("/demo/login", status_code=303)
        return await call_next(request)

    async def _login(self, request: Request):
        now = time.monotonic()
        peer = request.client.host if request.client else ""
        with self.lock:
            recent = [value for value in self.failures.get(peer, [])
                if now - value < FAILURE_WINDOW]
            self.failures[peer] = recent
            if len(recent) >= MAX_FAILURES:
                return _login_error(429)
        body = await request.body()
        password = parse_qs(body.decode("utf-8", "replace")).get("password", [""])[0]
        expected = request.app.state.settings.demo_password.get_secret_value()
        if not hmac.compare_digest(password.encode(), expected.encode()):
            with self.lock:
                self.failures.setdefault(peer, []).append(now)
            return _login_error(401)
        with self.lock:
            self.failures.pop(peer, None)
        response = RedirectResponse("/ui", status_code=303)
        response.set_cookie(COOKIE, _token(request.app.state.settings, int(time.time())),
            max_age=SESSION_SECONDS, secure=True, httponly=True, samesite="lax", path="/")
        return response


class DemoReadOnlyMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        path, method = request.url.path, request.method
        blocked = ((path.startswith("/api/uploads") and method in {"POST", "PUT", "DELETE"})
            or (path.startswith("/api/smartsheet/") and method == "POST")
            or (path == "/api/rules" and method == "PUT")
            or (path.startswith("/api/ui/jobs") and method == "POST"))
        if request.app.state.settings.demo_mode and blocked:
            return JSONResponse({"error": {"code": "demo_read_only"}}, status_code=403)
        return await call_next(request)


def _login_error(status: int) -> HTMLResponse:
    return HTMLResponse(
        "<!doctype html><html lang='vi'><meta charset='utf-8'><title>Đăng nhập</title>"
        "<link rel='stylesheet' href='/ui/app.css'><main class='login'><h1>Đăng nhập bản demo</h1>"
        "<p role='alert'>Không thể đăng nhập. Vui lòng thử lại.</p>"
        "<form method='post'><label for='password'>Mật khẩu</label>"
        "<input id='password' name='password' type='password' required autofocus>"
        "<button type='submit'>Đăng nhập</button></form></main></html>", status_code=status)


class _BytesStream:
    def __init__(self, payload: bytes): self.payload = payload
    def __aiter__(self):
        self.done = False
        return self
    async def __anext__(self):
        if self.done: raise StopAsyncIteration
        self.done = True
        return self.payload


def _signed(payload: bytes, key: bytes) -> bytes:
    return payload + MARKER_PREFIX + hmac.new(key, payload, hashlib.sha256).hexdigest().encode() + b"\n"


async def _load(store: UploadStore, session_id: str, dataset: Path, key: bytes) -> None:
    store.create_session(session_id=session_id, persistent=True)
    sheet = dataset / "GIA-ung-vien-Vinmec.xlsx"
    payload = _signed(sheet.read_bytes(), key)
    await store.store_stream(session_id, "sheet", sheet.name, _BytesStream(payload), str(len(payload)))
    for path in sorted((dataset / "ho-so").rglob("*")):
        if path.is_file() and path.suffix.lower() in {".pdf", ".docx"}:
            payload = _signed(path.read_bytes(), key)
            name = path.relative_to(dataset / "ho-so").as_posix()
            await store.store_stream(session_id, "attachment", name,
                _BytesStream(payload), str(len(payload)))


def _run_load(store: UploadStore, session_id: str, dataset: Path, key: bytes) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_load(store, session_id, dataset, key))
        return
    errors = []
    def run():
        try: asyncio.run(_load(store, session_id, dataset, key))
        except Exception as exc: errors.append(exc)
    thread = threading.Thread(target=run)
    thread.start()
    thread.join()
    if errors: raise errors[0]


def preload_demo(settings) -> str:
    data_dir = Path(settings.data_dir)
    data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    if hasattr(data_dir, "chmod"):
        data_dir.chmod(stat.S_IRWXU)
    key = hmac.new(_secret(settings), b"vinmec-demo-synthetic-key", hashlib.sha256).digest()
    key_path = data_dir / KEY_FILENAME
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    dataset = Path(__file__).resolve().parents[3] / "demo" / "dataset"
    rules = dataset / "completeness_rules.json"
    if rules.is_file():
        (data_dir / rules.name).write_bytes(rules.read_bytes())
    session_id = demo_session_id(settings)
    store = UploadStore(data_dir)
    try:
        store.get_session(session_id, touch=False)
    except Exception:
        _run_load(store, session_id, dataset, key)
    settings.demo_session_id = session_id
    return session_id
