"""Secret-safe application configuration."""

from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator, model_validator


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

    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)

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
    ai_batch_concurrency: int = Field(default=4, ge=1, le=10, exclude=True, repr=False)
    demo_mode: bool = False
    demo_password: SecretStr | None = Field(default=None, exclude=True, repr=False)
    demo_secret: SecretStr | None = Field(default=None, exclude=True, repr=False)
    demo_session_id: str | None = Field(default=None, exclude=True, repr=False)
    staff_password: SecretStr | None = Field(default=None, exclude=True, repr=False)
    staff_secret: SecretStr | None = Field(default=None, exclude=True, repr=False)

    @property
    def staff_auth_enabled(self) -> bool:
        return not self.demo_mode and self.staff_password is not None and self.staff_secret is not None

    @model_validator(mode="after")
    def validate_staff(self) -> "Settings":
        if self.demo_mode:
            return self
        password_set = self.staff_password is not None
        secret_set = self.staff_secret is not None
        if password_set != secret_set:
            raise ValueError("staff_auth_incomplete")
        if not password_set:
            return self
        if len(self.staff_password.get_secret_value()) < 12:
            raise ValueError("staff_password_invalid")
        if len(self.staff_secret.get_secret_value()) < 32:
            raise ValueError("staff_secret_invalid")
        return self

    @model_validator(mode="after")
    def validate_demo(self) -> "Settings":
        if not self.demo_mode:
            return self
        password = self.demo_password.get_secret_value() if self.demo_password else ""
        secret = self.demo_secret.get_secret_value() if self.demo_secret else ""
        if len(password) < 8:
            raise ValueError("demo_password_invalid")
        if len(secret) < 32:
            raise ValueError("demo_secret_invalid")
        self.ui_real_data_enabled = False
        return self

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
        demo_mode = source.get("DEMO_MODE", "").lower() in {"1", "true"}
        token = source.get("SMARTSHEET_API_TOKEN") or None
        ai_enabled = source.get("AI_ENABLED", "") in {"1", "true"}
        try:
            default_cap = "50000" if demo_mode else "200000"
            ai_monthly_token_cap = int(source.get("AI_MONTHLY_TOKEN_CAP", default_cap))
            if ai_monthly_token_cap <= 0:
                ai_monthly_token_cap = None
        except ValueError:
            ai_monthly_token_cap = None
        try:
            ai_batch_concurrency = int(source.get("AI_BATCH_CONCURRENCY", "4"))
            if not 1 <= ai_batch_concurrency <= 10:
                raise ValueError
        except ValueError:
            raise ValueError("configuration_invalid: ai_batch_concurrency_invalid") from None
        try:
            return cls(
                app_host=source.get("APP_HOST", "127.0.0.1"),
                app_port=source.get("APP_PORT", "8000"),
                smartsheet_region=source.get("SMARTSHEET_REGION", "us").lower(),
                smartsheet_api_token=token,
                data_dir=(Path(tempfile.mkdtemp(prefix="vinmec-demo-"))
                    if demo_mode else source.get("DATA_DIR", "data")),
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
                ai_batch_concurrency=ai_batch_concurrency,
                demo_mode=demo_mode,
                demo_password=source.get("DEMO_PASSWORD") or None,
                demo_secret=source.get("DEMO_SECRET") or None,
                staff_password=source.get("STAFF_PASSWORD") or None,
                staff_secret=source.get("STAFF_SECRET") or None,
            )
        except ValidationError as exc:
            codes = []
            for error in exc.errors(include_input=False, include_context=False):
                if error["loc"]:
                    codes.append(str(error["loc"][0]))
                elif error["msg"] in {
                    "Value error, demo_password_invalid", "Value error, demo_secret_invalid",
                    "Value error, staff_auth_incomplete", "Value error, staff_password_invalid",
                    "Value error, staff_secret_invalid",
                }:
                    codes.append(error["msg"].removeprefix("Value error, "))
                else:
                    codes.append("settings_invalid")
            raise ValueError("configuration_invalid: " + ", ".join(codes)) from None



def get_settings() -> Settings:
    return Settings.from_env()
