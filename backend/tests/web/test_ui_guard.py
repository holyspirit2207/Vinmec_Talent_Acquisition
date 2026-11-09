import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import create_app


def loopback(app):
    async def wrapped(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return wrapped


def local_client(app=None):
    return TestClient(loopback(app or create_app()), base_url="http://127.0.0.1:8000")


def test_non_loopback_client_rejected():
    async def request():
        transport = httpx.ASGITransport(app=create_app(), client=("192.0.2.10", 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            return await client.get("/api/ui/sources")
    response = asyncio.run(request())
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "forbidden_client"}}


def test_foreign_host_rejected():
    response = local_client().get("/api/ui/sources", headers={"host": "evil.example:8000"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_host"


def test_foreign_origin_rejected():
    response = local_client().get("/api/ui/sources", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_origin"


def test_non_json_post_rejected():
    response = local_client().post("/api/ui/jobs", content="source=demo")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_health_unchanged_and_forwarded_for_ignored():
    client = local_client()
    assert client.get("/api/health", headers={"host": "evil.example"}).json() == {"status": "ok"}
    response = client.get("/api/ui/sources", headers={"x-forwarded-for": "203.0.113.1"})
    assert response.status_code == 200


def test_synthetic_testclient_peer_rejected():
    response = TestClient(create_app(), base_url="http://127.0.0.1:8000").get("/api/ui/sources")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_client"


def test_synthetic_testserver_host_rejected():
    response = local_client().get("/api/ui/sources", headers={"host": "testserver:8000"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_host"


@pytest.mark.parametrize("host", ["localhost", "localhost:bad", "localhost:0",
    "127.0.0.1:99999"])
def test_invalid_host_port_rejected(host):
    response = local_client().get("/api/ui/sources", headers={"host": host})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_host"


def test_valid_loopback_hosts():
    client = local_client()
    assert client.get("/api/ui/sources", headers={"host": "localhost:1"}).status_code == 200
    assert client.get("/api/ui/sources", headers={"host": "127.0.0.1:65535"}).status_code == 200


def test_ipv6_loopback_peer_permitted():
    async def request():
        transport = httpx.ASGITransport(app=create_app(), client=("::1", 50000))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost:8000") as client:
            return await client.get("/api/ui/sources")
    assert asyncio.run(request()).status_code == 200
