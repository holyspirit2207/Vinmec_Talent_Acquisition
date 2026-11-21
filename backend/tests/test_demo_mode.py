from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import stat
import subprocess
import sys
import threading
import time
import traceback
from urllib.request import urlopen
import zipfile

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.ai.synthetic_gate import verify_synthetic_file
from app.ai.pdf_parser import parse_pdf
from app.config import Settings
from app.filesource.xlsx import read_xlsx
from app.main import create_app
from app.upload.store import UploadStore
from app.web.demo_mode import COOKIE, _token
import app.web.demo_mode as demo_mode

PASSWORD = "demo-password"
SECRET = "s" * 32


def settings(tmp_path: Path, **values) -> Settings:
    return Settings(data_dir=tmp_path, demo_mode=True,
        demo_password=SecretStr(PASSWORD), demo_secret=SecretStr(SECRET), **values)


def client(tmp_path: Path, **values):
    configured = settings(tmp_path, **values)
    api = TestClient(create_app(configured), base_url="https://demo.example")
    return api, configured


def login(api: TestClient, password: str = PASSWORD):
    return api.post("/demo/login", data={"password": password}, follow_redirects=False)


def test_demo_settings_refuse_missing_or_short_values(tmp_path):
    with pytest.raises(ValidationError, match="demo_password_invalid"):
        Settings(data_dir=tmp_path, demo_mode=True, demo_secret=SecretStr(SECRET))
    with pytest.raises(ValidationError, match="demo_secret_invalid"):
        Settings(data_dir=tmp_path, demo_mode=True,
            demo_password=SecretStr(PASSWORD), demo_secret=SecretStr("short"))


@pytest.mark.parametrize("password,secret,extra,code", [
    ("tiny", "fictional-secret-" * 3, {}, "demo_password_invalid"),
    ("fictional-password", "tiny-secret", {}, "demo_secret_invalid"),
    ("fictional-password", "fictional-secret-" * 3, {"APP_PORT": "fictional-bad-port"}, "app_port"),
])
def test_demo_env_validation_diagnostics_hide_supplied_secrets(tmp_path, password, secret, extra, code):
    with pytest.raises(ValueError) as caught:
        Settings.from_env({"DEMO_MODE": "1", "DEMO_PASSWORD": password,
            "DEMO_SECRET": secret, **extra}, tmp_path / "none")
    exc = caught.value
    assert type(exc) is ValueError
    assert str(exc) == "configuration_invalid: " + code
    representations = [str(exc), repr(exc), "".join(traceback.format_exception(exc)),
        repr(exc.__dict__), repr(exc.args)]
    for rendered in representations:
        assert all(value not in rendered for value in (password, secret, *extra.values()))
    assert exc.__cause__ is None
    assert exc.__suppress_context__ is True


def test_demo_env_forces_safe_defaults(monkeypatch, tmp_path):
    configured = Settings.from_env({"DEMO_MODE": "true", "DEMO_PASSWORD": PASSWORD,
        "DEMO_SECRET": SECRET, "UI_REAL_DATA_ENABLED": "1"}, tmp_path / "none")
    assert configured.ui_real_data_enabled is False
    assert configured.ai_monthly_token_cap == 50_000
    assert stat.S_IMODE(configured.data_dir.stat().st_mode) == 0o700


def test_explicit_demo_token_cap_wins(monkeypatch, tmp_path):
    configured = Settings.from_env({"DEMO_MODE": "1", "DEMO_PASSWORD": PASSWORD,
        "DEMO_SECRET": SECRET, "AI_MONTHLY_TOKEN_CAP": "1234"}, tmp_path / "none")
    assert configured.ai_monthly_token_cap == 1234


def test_login_success_sets_strict_cookie(tmp_path):
    api, _ = client(tmp_path)
    response = login(api)
    cookie = response.headers["set-cookie"]
    assert response.status_code == 303 and "HttpOnly" in cookie and "Secure" in cookie
    assert "SameSite=lax" in cookie and "Path=/" in cookie and PASSWORD not in cookie


def test_login_failure_is_generic(tmp_path):
    api, _ = client(tmp_path)
    response = login(api, "wrong-password")
    assert response.status_code == 401
    assert "Không thể đăng nhập" in response.text and "wrong-password" not in response.text


def test_login_rate_limit_after_ten_failures(tmp_path):
    api, _ = client(tmp_path)
    for _ in range(10):
        assert login(api, "wrong-password").status_code == 401
    assert login(api, "wrong-password").status_code == 429


def test_demo_concurrent_failures_share_atomic_limiter(tmp_path, monkeypatch):
    api, _ = client(tmp_path)
    start = threading.Barrier(31)
    gate = threading.Event()
    condition = threading.Condition()
    comparisons = [0]
    original = demo_mode.hmac.compare_digest

    def blocked_compare(supplied, expected):
        with condition:
            comparisons[0] += 1
            condition.notify_all()
        assert gate.wait(5)
        return original(supplied, expected)

    def completed(_future):
        with condition:
            condition.notify_all()

    def request():
        start.wait()
        return login(api, "throwaway-demo-wrong")

    monkeypatch.setattr(demo_mode.hmac, "compare_digest", blocked_compare)
    with ThreadPoolExecutor(max_workers=30) as pool:
        futures = [pool.submit(request) for _ in range(30)]
        for future in futures:
            future.add_done_callback(completed)
        start.wait()
        with condition:
            ready = condition.wait_for(
                lambda: comparisons[0] > 10 or sum(future.done() for future in futures) >= 20,
                timeout=5,
            )
        gate.set()
        assert ready
        statuses = [future.result().status_code for future in futures]
    assert len(statuses) == 30
    assert statuses.count(401) == 10
    assert statuses.count(429) == 20
    assert comparisons[0] == 10
    assert login(api).status_code == 429
    assert comparisons[0] == 10


def test_pages_redirect_and_api_returns_coded_401(tmp_path):
    api, _ = client(tmp_path)
    assert api.get("/ui", follow_redirects=False).status_code == 303
    response = api.get("/api/demo")
    assert response.status_code == 401
    assert response.json() == {"error": {"code": "demo_login_required"}}


def test_tampered_and_expired_cookies_are_rejected(tmp_path):
    api, configured = client(tmp_path)
    api.cookies.set(COOKIE, _token(configured, int(time.time())) + "x")
    assert api.get("/api/demo").status_code == 401
    api.cookies.set(COOKIE, _token(configured, int(time.time()) - 9 * 60 * 60))
    assert api.get("/api/demo").status_code == 401


def test_logout_clears_cookie(tmp_path):
    api, _ = client(tmp_path)
    login(api)
    response = api.get("/demo/logout", follow_redirects=False)
    assert response.status_code == 303 and "Max-Age=0" in response.headers["set-cookie"]


@pytest.mark.parametrize("method,path", [
    ("post", "/api/uploads"),
    ("post", "/api/smartsheet/connect"), ("post", "/api/ui/jobs")])
def test_demo_mutations_are_read_only(tmp_path, method, path):
    api, _ = client(tmp_path); login(api)
    response = getattr(api, method)(path, json={})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "demo_read_only"}}


def test_demo_rules_read_succeeds_and_write_is_read_only(tmp_path):
    api, _ = client(tmp_path); login(api)
    assert api.get("/api/rules").status_code == 200
    response = api.put("/api/rules", json={})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "demo_read_only"}}


def test_demo_preloads_21_candidates_and_signed_files(tmp_path):
    api, configured = client(tmp_path); login(api)
    response = api.get("/api/candidates", params={"session_id": configured.demo_session_id})
    assert response.status_code == 200 and response.json()["total"] == 21
    session, meta = UploadStore(configured.data_dir).get_session(configured.demo_session_id, touch=False)
    assert meta["persistent"] is True and len(meta["files"]) == 51
    for item in meta["files"].values():
        folder = "sheet" if item["kind"] == "sheet" else "attachments"
        assert verify_synthetic_file(session / folder /
            f"{item['file_id']}{item['extension']}", configured.data_dir).allowed


def test_same_secret_has_same_session_and_content_hashes(tmp_path):
    first = settings(tmp_path / "one"); second = settings(tmp_path / "two")
    create_app(first); create_app(second)
    assert first.demo_session_id == second.demo_session_id
    def hashes(configured):
        session, _ = UploadStore(configured.data_dir).get_session(configured.demo_session_id, touch=False)
        return sorted(hashlib.sha256(path.read_bytes()).hexdigest()
            for path in session.rglob("*") if path.is_file() and path.name != "meta.json")
    assert hashes(first) == hashes(second)


def test_uvicorn_entrypoint_serves_demo_login():
    root = Path(__file__).resolve().parents[2]
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    env = {**os.environ, "DEMO_MODE": "1", "DEMO_PASSWORD": PASSWORD,
        "DEMO_SECRET": SECRET}
    process = subprocess.Popen([sys.executable, "-m", "uvicorn", "api.index:app",
        "--host", "127.0.0.1", "--port", str(port)], cwd=root, env=env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            if process.poll() is not None:
                pytest.fail(process.stdout.read())
            try:
                with urlopen(f"http://127.0.0.1:{port}/demo/login", timeout=.2) as response:
                    assert response.status == 200
                    break
            except OSError:
                time.sleep(.05)
        else:
            pytest.fail("uvicorn startup timed out")
    finally:
        process.terminate()
        try: process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def test_persistent_demo_session_survives_sweep_and_purge(tmp_path):
    _, configured = client(tmp_path)
    store = UploadStore(configured.data_dir)
    store.sweep_expired(now=time.time() + 100_000); store.purge_all()
    assert store.get_session(configured.demo_session_id, touch=False)[1]["persistent"] is True


@pytest.mark.parametrize("metadata", [None, "{broken", "[]", "null"])
def test_purge_removes_orphan_uploads_and_preserves_demo(tmp_path, metadata):
    _, configured = client(tmp_path)
    store = UploadStore(configured.data_dir)
    orphan = store.root / ("a" * 32)
    orphan.mkdir()
    (orphan / "payload.txt").write_text("fictional upload")
    if metadata is not None:
        (orphan / "meta.json").write_text(metadata)
    store.purge_all()
    assert not orphan.exists()
    assert store.get_session(configured.demo_session_id, touch=False)[1]["persistent"] is True


def test_ai_preview_uses_signed_demo_session_without_network(tmp_path, monkeypatch):
    api, configured = client(tmp_path); login(api)
    def denied(*_args, **_kwargs): raise AssertionError("network forbidden")
    monkeypatch.setattr(socket, "create_connection", denied)
    monkeypatch.setattr(socket.socket, "connect", denied)
    monkeypatch.setattr(socket.socket, "connect_ex", denied)
    response = api.post("/api/ui/ai/preview", json={
        "candidate_id": "UV-00001", "upload_id": configured.demo_session_id})
    assert response.status_code == 200
    assert response.json()["sendable"] is True


def test_ui_contains_demo_accessibility_contract():
    root = Path(__file__).resolve().parents[2]
    html = (root / "backend/app/web/static/index.html").read_text()
    login_html = (root / "backend/app/web/static/login.html").read_text()
    css = (root / "backend/app/web/static/app.css").read_text()
    assert "BẢN DEMO · DỮ LIỆU GIẢ" in html and "Đăng xuất" in html
    assert 'label for="password"' in login_html and 'type="password"' in login_html
    assert "grid-template-columns: minmax(0, 1fr)" in css and "Không khả dụng trong bản demo" in (
        root / "backend/app/web/static/app.js").read_text()


def test_committed_dataset_is_synthetic_and_safe():
    root = Path(__file__).resolve().parents[2] / "demo/dataset"
    headers, rows = read_xlsx(root / "GIA-ung-vien-Vinmec.xlsx")
    email = headers.index("EMAIL của Anh/Chị thường sử dụng:")
    assert len(rows) == 21 and all(row[email].endswith("example.invalid") for row in rows)
    assert all(any("giả" in cell.casefold() or "minh họa" in cell.casefold()
        for cell in row) for row in rows)
    assert "GIẢ / SYNTHETIC" in (root / "README.md").read_text()
    for path in (root / "ho-so").rglob("*"):
        if not path.is_file(): continue
        payload = path.read_bytes()
        if path.suffix.lower() == ".pdf":
            assert "SYNTHETIC" in parse_pdf(payload).text
            assert not any(token in payload for token in
                (b"/OpenAction", b"/JavaScript", b"/Launch", b"/EmbeddedFile"))
        else:
            with zipfile.ZipFile(path) as archive:
                assert b"SYNTHETIC" in archive.read("word/document.xml")


def test_vercel_and_docs_contract():
    root = Path(__file__).resolve().parents[2]
    config = json.loads((root / "vercel.json").read_text())
    assert "demo/dataset/**" in config["functions"]["api/index.py"]["includeFiles"]
    assert "runtime" not in config["functions"]["api/index.py"]
    entrypoint = (root / "api/index.py").read_text()
    assert "from app.main import app" in entrypoint and "create_app" not in entrypoint
    docs = (root / "docs/DEMO_HOSTED.md").read_text()
    assert "50.000" in docs and "phi thương mại" in docs and "mỗi instance" in docs
