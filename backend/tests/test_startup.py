from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_and_default_host():
    settings = Settings()
    response = TestClient(create_app(settings)).get("/api/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert settings.app_host == "127.0.0.1"


def test_app_starts_without_credentials():
    app = create_app(Settings.from_env(environ={}))
    assert app.state.settings.smartsheet_api_token is None
