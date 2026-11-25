import os
from pathlib import Path

import pytest


@pytest.fixture
def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def isolate_test_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV_FILE", str(tmp_path / "nonexistent.env"))

    prefixes = (
        "AI_",
        "SMARTSHEET_",
        "UI_REAL_DATA_ENABLED",
        "DATA_DIR",
        "SOURCE_XLSX_PATH",
        "ATTACHMENTS_DIR",
        "DATABASE_URL",
    )
    for key in list(os.environ):
        if key.startswith(prefixes):
            monkeypatch.delenv(key, raising=False)
