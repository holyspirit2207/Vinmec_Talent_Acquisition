import os
from pathlib import Path

import pytest


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def isolate_test_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest
) -> None:
    if request.node.name in {
        "test_dotenv_ai_values_reach_create_client",
        "test_process_env_overrides_dotenv_for_create_client",
    }:
        monkeypatch.setenv("APP_ENV_FILE", str(tmp_path / ".env"))
    else:
        monkeypatch.setenv("APP_ENV_FILE", str(tmp_path / "nonexistent.env"))

    prefixes = (
        "AI_",
        "SMARTSHEET_",
        "UI_REAL_DATA_ENABLED",
        "DATA_DIR",
        "SOURCE_XLSX_PATH",
        "ATTACHMENTS_DIR",
    )
    for key in list(os.environ):
        if key.startswith(prefixes):
            monkeypatch.delenv(key, raising=False)
