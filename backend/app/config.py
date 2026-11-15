"""Secret-safe application configuration."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator


def _dotenv(path: Path) -> dict[str, str]:
    """Read the intentionally small KEY=VALUE subset used by this project."""
    if not path.is_file():
        return {}
    values: dict[str, str] = {}
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip("'\"")
    return values


def env_source(
    environ: Mapping[str, str] | None = None, env_file: Path | str | None = None
) -> dict[str, str]:
    resolved_env_file = os.environ.get("APP_ENV_FILE", ".env") if env_file is None else env_file
    return {**_dotenv(Path(resolved_env_file)), **(os.environ if environ is None else environ)}


class Settings(BaseModel):
    """Runtime settings; secrets stay wrapped and are never serialized."""

    model_config = ConfigDict(extra="forbid")

    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)
    smartsheet_region: Literal["us", "eu"] = "us"
    smartsheet_api_token: SecretStr | None = Field(default=None, exclude=True, repr=False)
    data_dir: Path = Path("data")
    candidate_code_column_title: str = "Primary Column"
    ui_real_data_enabled: bool = False
    source_xlsx_path: Path | None = Field(default=None, exclude=True, repr=False)
    attachments_dir: Path | None = Field(default=None, exclude=True, repr=False)
    ai_enabled: bool = Field(default=False, exclude=True, repr=False)
    ai_base_url: str = Field(default="", exclude=True, repr=False)
    ai_model: str = Field(default="", exclude=True, repr=False)
    ai_api_key: SecretStr | None = Field(default=None, exclude=True, repr=False)
    ai_allowed_hosts: str = Field(default="", exclude=True, repr=False)
    ai_monthly_token_cap: int | None = Field(default=200_000, exclude=True, repr=False)

    @field_validator("candidate_code_column_title", mode="before")
    @classmethod
    def normalize_candidate_code_column_title(cls, value: str) -> str:
        normalized = value.strip()
        return normalized or "Primary Column"

    @classmethod
    def from_env(
        cls, environ: Mapping[str, str] | None = None, env_file: Path | str | None = None
    ) -> "Settings":
        source = env_source(environ=environ, env_file=env_file)
        token = source.get("SMARTSHEET_API_TOKEN") or None
        ai_enabled = source.get("AI_ENABLED", "") in {"1", "true"}
        try:
            ai_monthly_token_cap = int(source.get("AI_MONTHLY_TOKEN_CAP", "200000"))
            if ai_monthly_token_cap <= 0:
                ai_monthly_token_cap = None
        except ValueError:
            ai_monthly_token_cap = None
        return cls(
            app_host=source.get("APP_HOST", "127.0.0.1"),
            app_port=source.get("APP_PORT", "8000"),
            smartsheet_region=source.get("SMARTSHEET_REGION", "us").lower(),
            smartsheet_api_token=token,
            data_dir=source.get("DATA_DIR", "data"),
            candidate_code_column_title=source.get(
                "CANDIDATE_CODE_COLUMN_TITLE", "Primary Column"
            ),
            ui_real_data_enabled=source.get("UI_REAL_DATA_ENABLED", "0") == "1",
            source_xlsx_path=source.get("SOURCE_XLSX_PATH") or None,
            attachments_dir=source.get("ATTACHMENTS_DIR") or None,
            ai_enabled=ai_enabled,
            ai_base_url=source.get("AI_BASE_URL", ""),
            ai_model=source.get("AI_MODEL", ""),
            ai_api_key=source.get("AI_API_KEY") or None,
            ai_allowed_hosts=source.get("AI_ALLOWED_HOSTS", ""),
            ai_monthly_token_cap=ai_monthly_token_cap,
        )


def get_settings() -> Settings:
    return Settings.from_env()
