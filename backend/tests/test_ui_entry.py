import pytest
from fastapi.testclient import TestClient

from app.main import create_app


@pytest.fixture
def client():
    app = create_app()

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(local, base_url="http://127.0.0.1:8000")


def test_root_redirects_to_ui(client: TestClient):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/ui"


def test_asset_routes_cache_control(client: TestClient):
    for path in ("/ui", "/ui/app.css", "/ui/app.js", "/demo/login"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-cache"


def test_asset_routes_content_security_policy(client: TestClient):
    for path in ("/ui", "/ui/app.css", "/ui/app.js", "/demo/login"):
        response = client.get(path)
        assert response.status_code == 200
        assert response.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"


def test_unknown_asset_returns_404(client: TestClient):
    response = client.get("/ui/unknown")
    assert response.status_code == 404
