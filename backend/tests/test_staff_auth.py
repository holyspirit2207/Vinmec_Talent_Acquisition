from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import logging
from pathlib import Path
import threading
import time
import traceback

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from app.config import Settings
from app.main import create_app
import app.web.staff_auth as staff_auth
from app.web.staff_auth import COOKIE, _token

PASSWORD = "throwaway-staff-password"
SECRET = "throwaway-staff-session-secret-000000000000"
ORIGIN = "http://127.0.0.1:8000"


def configured(tmp_path: Path) -> Settings:
    return Settings(data_dir=tmp_path, staff_password=SecretStr(PASSWORD),
        staff_secret=SecretStr(SECRET))


def client(tmp_path: Path, *, https: bool = False) -> tuple[TestClient, Settings]:
    settings = configured(tmp_path)
    app = create_app(settings)

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    scheme = "https" if https else "http"
    return TestClient(loopback, base_url=f"{scheme}://127.0.0.1:8000"), settings


def login(api: TestClient, password: str = PASSWORD):
    return api.post("/login", data={"password": password}, follow_redirects=False)


def concurrent_login_results(api, path, monkeypatch, module, password):
    start = threading.Barrier(31)
    gate = threading.Event()
    condition = threading.Condition()
    comparisons = [0]
    original = module.hmac.compare_digest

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
        return api.post(path, data={"password": password}, follow_redirects=False)

    monkeypatch.setattr(module.hmac, "compare_digest", blocked_compare)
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
    return statuses, comparisons


def test_protects_pages_and_multiple_api_boundaries(tmp_path):
    api, _ = client(tmp_path)
    for path in ("/", "/ui", "/ui/app.js", "/anything"):
        response = api.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login"
    for path in ("/api/candidates", "/api/health", "/api"):
        response = api.get(path)
        assert response.status_code == 401
        assert response.json() == {"error": {"code": "login_required"}}
    assert api.post("/api/health").status_code == 401


def test_unauthenticated_allowlist_is_exact(tmp_path):
    api, _ = client(tmp_path)
    assert api.get("/login").status_code == 200
    assert api.get("/ui/app.css").status_code == 200
    assert api.get("/ui/fonts/be-vietnam-pro-vietnamese-400-normal.woff2").status_code == 200
    for path in ("/ui/fonts/OFL.txt", "/ui/fonts/other.woff2", "/ui/app.js", "/demo/login"):
        response = api.get(path, follow_redirects=False)
        assert response.status_code == 303 and response.headers["location"] == "/login"


def test_wrong_and_correct_password_do_not_echo_input(tmp_path):
    api, _ = client(tmp_path)
    wrong = "throwaway-wrong-password"
    response = login(api, wrong)
    assert response.status_code == 401
    assert "Mật khẩu không đúng." in response.text and wrong not in response.text
    response = login(api)
    assert response.status_code == 303 and response.headers["location"] == "/ui"
    assert api.get("/ui").status_code == 200
    assert api.get("/api/health").json() == {"status": "ok"}


@pytest.mark.parametrize("https,secure", [(False, False), (True, True)])
def test_login_cookie_has_required_flags(tmp_path, https, secure):
    api, _ = client(tmp_path, https=https)
    cookie = login(api).headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=strict" in cookie and "Path=/" in cookie
    assert ("Secure" in cookie) is secure
    assert PASSWORD not in cookie and SECRET not in cookie


def test_valid_tampered_and_expired_cookies(tmp_path):
    api, settings = client(tmp_path)
    api.cookies.set(COOKIE, _token(settings, int(time.time())))
    assert api.get("/api/health").status_code == 200
    api.cookies.clear()
    api.cookies.set(COOKIE, _token(settings, int(time.time())) + "tampered")
    assert api.get("/api/health").status_code == 401
    api.cookies.clear()
    api.cookies.set(COOKIE, _token(settings, int(time.time()) - 9 * 60 * 60))
    assert api.get("/api/health").status_code == 401


def test_eleventh_failure_is_rate_limited_and_never_echoes_input(tmp_path):
    api, _ = client(tmp_path)
    wrong = "throwaway-eleventh-attempt"
    for _ in range(10):
        assert login(api, wrong).status_code == 401
    response = login(api, wrong)
    assert response.status_code == 429
    assert "Bạn đã thử quá nhiều lần. Vui lòng thử lại sau 10 phút." in response.text
    assert wrong not in response.text


def test_concurrent_failures_reserve_only_ten_evaluations(tmp_path, monkeypatch):
    api, _ = client(tmp_path)
    statuses, comparisons = concurrent_login_results(
        api, "/login", monkeypatch, staff_auth, "throwaway-concurrent-wrong",
    )
    assert len(statuses) == 30
    assert statuses.count(401) == 10
    assert statuses.count(429) == 20
    assert comparisons[0] == 10
    assert login(api).status_code == 429
    assert comparisons[0] == 10


def test_failed_comparison_releases_reserved_slot(tmp_path, monkeypatch):
    api, _ = client(tmp_path)
    original = staff_auth.hmac.compare_digest

    def broken_compare(_supplied, _expected):
        raise RuntimeError("throwaway comparison failure")

    monkeypatch.setattr(staff_auth.hmac, "compare_digest", broken_compare)
    with pytest.raises(RuntimeError, match="throwaway comparison failure"):
        login(api, "throwaway-exception-password")
    monkeypatch.setattr(staff_auth.hmac, "compare_digest", original)
    for _ in range(10):
        assert login(api, "throwaway-wrong-password").status_code == 401
    assert login(api).status_code == 429


def test_success_clears_failure_counter(tmp_path):
    api, _ = client(tmp_path)
    for _ in range(9):
        assert login(api, "throwaway-wrong-password").status_code == 401
    assert login(api).status_code == 303
    for _ in range(10):
        assert login(api, "throwaway-wrong-password").status_code == 401
    assert login(api, "throwaway-wrong-password").status_code == 429


@pytest.mark.parametrize("header", [
    {"origin": ORIGIN}, {"referer": ORIGIN + "/ui"},
])
def test_logout_requires_same_origin_and_clears_cookie(tmp_path, header):
    api, _ = client(tmp_path)
    login(api)
    assert api.post("/logout", follow_redirects=False).status_code == 403
    assert api.post("/logout", headers={"origin": "http://other.invalid"},
        follow_redirects=False).status_code == 403
    response = api.post("/logout", headers=header, follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert api.get("/api/health").status_code == 401


@pytest.mark.parametrize("values,code", [
    ({"STAFF_PASSWORD": PASSWORD}, "staff_auth_incomplete"),
    ({"STAFF_SECRET": SECRET}, "staff_auth_incomplete"),
    ({"STAFF_PASSWORD": "too-short", "STAFF_SECRET": SECRET}, "staff_password_invalid"),
    ({"STAFF_PASSWORD": PASSWORD, "STAFF_SECRET": "too-short"}, "staff_secret_invalid"),
])
def test_invalid_staff_settings_have_named_safe_errors(tmp_path, values, code):
    with pytest.raises(ValueError) as caught:
        Settings.from_env(values, tmp_path / "absent")
    assert str(caught.value) == "configuration_invalid: " + code
    rendered = "".join(traceback.format_exception(caught.value))
    assert all(value not in rendered for value in values.values())


def test_direct_settings_validation_rejects_incomplete_pair():
    with pytest.raises(ValidationError, match="staff_auth_incomplete"):
        Settings(staff_password=SecretStr(PASSWORD))


def test_staff_values_are_absent_from_repr_dump_and_logs(tmp_path, caplog):
    settings = configured(tmp_path)
    with caplog.at_level(logging.INFO):
        create_app(settings)
    rendered = repr(settings) + repr(settings.model_dump()) + caplog.text
    assert "staff_password" not in settings.model_dump()
    assert "staff_secret" not in settings.model_dump()
    assert PASSWORD not in rendered and SECRET not in rendered


def test_unset_settings_preserve_auth_off_behavior(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    api = TestClient(loopback, base_url=ORIGIN)
    assert api.get("/", follow_redirects=False).status_code == 307
    assert api.get("/ui").status_code == 200
    assert api.get("/api/health").status_code == 200
    assert api.get("/login").status_code == 404
    assert api.post("/login").status_code == 404
    assert api.get("/api/auth").json() == {"staff_auth": False}


def test_demo_mode_ignores_staff_values_and_keeps_staff_auth_off(tmp_path):
    settings = Settings(data_dir=tmp_path, demo_mode=True,
        demo_password=SecretStr("throwaway-demo-password"), demo_secret=SecretStr("d" * 32),
        staff_password=SecretStr("short"), staff_secret=SecretStr("short"))
    assert settings.staff_auth_enabled is False
