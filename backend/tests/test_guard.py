from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


def test_demo_allows_remote_host_after_auth(tmp_path: Path):
    settings = Settings(data_dir=tmp_path, demo_mode=True,
        demo_password=SecretStr("demo-password"), demo_secret=SecretStr("s" * 32))
    client = TestClient(create_app(settings), base_url="https://public.example")
    client.post("/demo/login", data={"password": "demo-password"})
    assert client.get("/api/demo", headers={"host": "public.example"}).status_code == 200


def test_non_demo_remote_host_still_rejected():
    client = TestClient(create_app(), base_url="http://public.example")
    response = client.get("/api/ui/sources")
    assert response.status_code == 403
