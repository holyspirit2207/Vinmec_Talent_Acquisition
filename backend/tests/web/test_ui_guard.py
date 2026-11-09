import asyncio

import httpx
from fastapi.testclient import TestClient

from app.main import create_app


def test_non_loopback_client_rejected():
    async def request():
        transport = httpx.ASGITransport(app=create_app(), client=("192.0.2.10", 5000))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            return await client.get("/api/ui/sources")
    response = asyncio.run(request())
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "forbidden_client"}}


def test_foreign_host_rejected():
    response = TestClient(create_app()).get("/api/ui/sources", headers={"host": "evil.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_host"


def test_foreign_origin_rejected():
    response = TestClient(create_app()).get("/api/ui/sources", headers={"origin": "https://evil.example"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden_origin"


def test_non_json_post_rejected():
    response = TestClient(create_app()).post("/api/ui/jobs", content="source=demo")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_media_type"


def test_health_unchanged_and_forwarded_for_ignored():
    client = TestClient(create_app())
    assert client.get("/api/health", headers={"host": "evil.example"}).json() == {"status": "ok"}
    response = client.get("/api/ui/sources", headers={"x-forwarded-for": "203.0.113.1"})
    assert response.status_code == 200
