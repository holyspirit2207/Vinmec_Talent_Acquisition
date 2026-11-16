import json

import pytest

from app.config import Settings, env_source


@pytest.mark.parametrize("region", ["us", "eu", "US", "EU"])
def test_supported_regions(region):
    assert Settings.from_env({"SMARTSHEET_REGION": region}).smartsheet_region == region.lower()


def test_rejects_unsupported_region():
    with pytest.raises(ValueError, match="configuration_invalid: smartsheet_region"):
        Settings.from_env({"SMARTSHEET_REGION": "au"})


def test_token_is_optional_and_redacted():
    settings = Settings.from_env({"SMARTSHEET_API_TOKEN": "synthetic-secret"})
    assert "synthetic-secret" not in repr(settings)
    assert "synthetic-secret" not in str(settings)
    assert "synthetic-secret" not in settings.model_dump_json()
    assert "synthetic-secret" not in json.dumps(settings.model_dump(mode="json"))


def test_empty_token_is_none():
    assert Settings.from_env({"SMARTSHEET_API_TOKEN": ""}).smartsheet_api_token is None


def test_candidate_code_column_title_default_and_override():
    assert Settings.from_env({}).candidate_code_column_title == "Primary Column"
    configured = Settings.from_env({"CANDIDATE_CODE_COLUMN_TITLE": "  Candidate Code  "})
    assert configured.candidate_code_column_title == "Candidate Code"


@pytest.mark.parametrize("value", ["", "   "])
def test_blank_candidate_code_column_title_uses_default(value):
    settings = Settings.from_env({"CANDIDATE_CODE_COLUMN_TITLE": value})
    assert settings.candidate_code_column_title == "Primary Column"


def test_cwd_dotenv_ai_settings_ignored_under_fixture(tmp_path, monkeypatch):
    cwd_dir = tmp_path / "backend_sim"
    cwd_dir.mkdir()
    (cwd_dir / ".env").write_text("AI_ENABLED=1\nAI_API_KEY=synthetic-cwd-key\n", encoding="utf-8")
    monkeypatch.chdir(cwd_dir)
    source = env_source()
    assert not any(key.startswith("AI_") for key in source)
    assert Settings.from_env().ai_enabled is False


def test_app_env_file_pointing_at_tmp_dotenv_is_honoured(tmp_path, monkeypatch):
    custom_env = tmp_path / "custom.env"
    custom_env.write_text("AI_ENABLED=1\nAI_MODEL=synthetic-custom-model\n", encoding="utf-8")
    monkeypatch.setenv("APP_ENV_FILE", str(custom_env))
    source = env_source()
    assert source.get("AI_ENABLED") == "1"
    assert source.get("AI_MODEL") == "synthetic-custom-model"
    assert Settings.from_env().ai_enabled is True

    explicit_env = tmp_path / "explicit.env"
    explicit_env.write_text("AI_ENABLED=0\nAI_MODEL=synthetic-explicit-model\n", encoding="utf-8")
    explicit_source = env_source(env_file=explicit_env)
    assert explicit_source.get("AI_MODEL") == "synthetic-explicit-model"
    assert Settings.from_env(env_file=explicit_env).ai_enabled is False
