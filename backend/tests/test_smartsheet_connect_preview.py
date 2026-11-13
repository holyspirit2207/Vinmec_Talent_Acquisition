import logging
import socket

import httpx
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.smartsheet.client import ReadOnlyClient, RetryPolicy
from app.upload.form_mapping import FORM_HEADERS
from app.web.smartsheet_preview import ConnectionStore


TOKEN = "synthetic-token"


class FakeSmartsheet:
    def __init__(self):
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        sheet_id = request.url.path.rsplit("/", 1)[-1]
        status = {"401": 401, "403": 403, "404": 404, "429": 429,
                  "302": 302, "500": 500}.get(sheet_id)
        if status:
            headers = {"location": "https://example.test/leak"} if status == 302 else {}
            return httpx.Response(status, headers=headers, json={"error": "synthetic"})
        if sheet_id == "998":
            return httpx.Response(200, json=[])
        if sheet_id == "999":
            return httpx.Response(200, json={"name": "broken"})
        return httpx.Response(200, json={
            "name": "Synthetic recruitment sheet",
            "totalRowCount": 12,
            "columns": [{"title": title} for title in [*FORM_HEADERS[:3], "Other"]],
            "rows": [{"id": 987, "cells": [{"value": "candidate data"}]}],
        })


def client(enabled=True, fake=None):
    fake = fake or FakeSmartsheet()
    app = create_app(
        Settings(ui_real_data_enabled=enabled),
        smartsheet_transport=httpx.MockTransport(fake),
    )
    return TestClient(app), fake, app


def connect(api, sheet_id="123", token=TOKEN, confirm=True):
    return api.post("/api/smartsheet/connect", json={
        "token": token, "sheet_id": sheet_id, "confirm_real_data": confirm,
    })


def test_gate_off_constructs_no_client():
    api, fake, _app = client(enabled=False)
    response = connect(api)
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "real_data_disabled"}}
    assert fake.requests == []


def test_confirmation_required_constructs_no_client():
    api, fake, _app = client()
    response = connect(api, confirm=False)
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "confirmation_required"}}
    assert fake.requests == []


def test_malformed_connect_is_coded_and_does_not_echo_input():
    api, _fake, _app = client()
    marker = "do-not-echo-marker"
    response = api.post("/api/smartsheet/connect", json={"token": marker, "sheet_id": "abc"})
    assert response.status_code == 422
    assert response.json() == {"error": {"code": "invalid_request"}}
    assert marker not in response.text and "abc" not in response.text


def test_token_and_sheet_id_bounds_and_printability():
    api, _fake, _app = client()
    for token, sheet_id in [("", "1"), ("x" * 201, "1"), ("bad\nvalue", "1"),
                            (TOKEN, ""), (TOKEN, "1" * 21), (TOKEN, "1a")]:
        assert connect(api, sheet_id, token).status_code == 422


def test_connect_preview_and_disconnect_return_metadata_only():
    api, fake, _app = client()
    connected = connect(api).json()
    assert connected["expires_in"] == 900 and connected["handle"]
    response = api.post("/api/smartsheet/preview", json={"handle": connected["handle"]})
    assert response.status_code == 200
    assert response.json() == {
        "sheet_name": "Synthetic recruitment sheet", "row_count": 12,
        "column_count": 4, "recognized_form_columns": 3,
        "form_columns_total": len(FORM_HEADERS),
    }
    assert "candidate data" not in response.text and "987" not in response.text
    request = fake.requests[0]
    assert request.method == "GET" and request.url.scheme == "https"
    assert request.url.host == "api.smartsheet.com"
    assert request.url.path == "/2.0/sheets/123"
    assert dict(request.url.params) == {"page": "1", "pageSize": "1"}
    assert api.post("/api/smartsheet/disconnect", json={"handle": connected["handle"]}).json() == {}
    expired = api.post("/api/smartsheet/preview", json={"handle": connected["handle"]})
    assert expired.status_code == 404 and expired.json()["error"]["code"] == "handle_expired"


def test_unknown_and_expired_handles_share_safe_error():
    now = [0.0]
    api, _fake, app = client()
    app.state.smartsheet_connections = ConnectionStore(lambda: now[0])
    handle = connect(api).json()["handle"]
    now[0] = 901.0
    for value in (handle, "unknown"):
        response = api.post("/api/smartsheet/preview", json={"handle": value})
        assert response.status_code == 404
        assert response.json() == {"error": {"code": "handle_expired"}}


def test_oldest_of_five_handles_is_evicted():
    api, _fake, _app = client()
    handles = [connect(api, str(number)).json()["handle"] for number in range(1, 6)]
    assert api.post("/api/smartsheet/preview", json={"handle": handles[0]}).status_code == 404
    assert api.post("/api/smartsheet/preview", json={"handle": handles[-1]}).status_code == 200


def test_token_is_absent_from_responses_logs_exceptions_and_repr(caplog):
    api, _fake, _app = client()
    secret = "unique-secret-marker"
    with caplog.at_level(logging.DEBUG):
        response = connect(api, token=secret)
        handle = response.json()["handle"]
        preview = api.post("/api/smartsheet/preview", json={"handle": handle})
    combined = response.text + preview.text + caplog.text
    assert secret not in combined
    assert secret not in repr(_app.state.smartsheet_connections._items)


def test_handle_or_token_in_query_is_not_accepted():
    api, _fake, _app = client()
    assert api.get(f"/api/smartsheet/connect?token={TOKEN}&sheet_id=1").status_code == 405
    assert api.post("/api/smartsheet/preview?handle=query-only").status_code == 422


def test_status_errors_are_mapped():
    expected = {
        "401": (401, "token_invalid"), "403": (403, "forbidden"),
        "404": (404, "sheet_not_found"), "429": (429, "rate_limited"),
        "302": (502, "invalid_response"), "500": (502, "invalid_response"),
    }
    for sheet_id, (status, code) in expected.items():
        api, _fake, _app = client()
        handle = connect(api, sheet_id).json()["handle"]
        response = api.post("/api/smartsheet/preview", json={"handle": handle})
        assert response.status_code == status
        assert response.json() == {"error": {"code": code}}


def test_invalid_success_payload_is_rejected():
    for sheet_id in ("998", "999"):
        api, _fake, _app = client()
        handle = connect(api, sheet_id).json()["handle"]
        response = api.post("/api/smartsheet/preview", json={"handle": handle})
        assert response.status_code == 502
        assert response.json() == {"error": {"code": "invalid_response"}}


def test_network_and_timeout_map_to_connection_failed():
    for error in (httpx.ConnectError("synthetic"), httpx.ReadTimeout("synthetic")):
        transport = httpx.MockTransport(lambda _request, error=error: (_ for _ in ()).throw(error))
        app = create_app(Settings(ui_real_data_enabled=True), smartsheet_transport=transport)
        api = TestClient(app)
        handle = connect(api).json()["handle"]
        response = api.post("/api/smartsheet/preview", json={"handle": handle})
        assert response.status_code == 502
        assert response.json() == {"error": {"code": "connection_failed"}}


def test_client_does_not_follow_redirects():
    requests = []
    transport = httpx.MockTransport(lambda request: (
        requests.append(request) or httpx.Response(302, headers={"location": "https://example.test"})
    ))
    guarded = ReadOnlyClient(region="us", token=TOKEN, transport=transport,
                             retry=RetryPolicy(max_attempts=1))
    try:
        guarded.get("/sheets/1")
    except Exception as exc:
        assert "invalid_response" in str(exc)
    assert len(requests) == 1


def test_proxy_environment_is_ignored(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    fake = FakeSmartsheet()
    guarded = ReadOnlyClient(region="eu", token=TOKEN, transport=httpx.MockTransport(fake))
    assert guarded.get("/sheets/1")["name"] == "Synthetic recruitment sheet"
    assert fake.requests[0].url.host == "api.smartsheet.eu"
    assert guarded._client.trust_env is False


def test_tests_deny_real_sockets(monkeypatch):
    def denied(*_args, **_kwargs):
        raise AssertionError("network sockets are forbidden")
    monkeypatch.setattr(socket, "create_connection", denied)
    fake = FakeSmartsheet()
    guarded = ReadOnlyClient(region="us", token=TOKEN, transport=httpx.MockTransport(fake))
    assert guarded.get("/sheets/1")["totalRowCount"] == 12
