import json

import pytest
from pydantic import ValidationError

from app.config import Settings


@pytest.mark.parametrize("region", ["us", "eu", "US", "EU"])
def test_supported_regions(region):
    assert Settings.from_env({"SMARTSHEET_REGION": region}).smartsheet_region == region.lower()


def test_rejects_unsupported_region():
    with pytest.raises(ValidationError):
        Settings.from_env({"SMARTSHEET_REGION": "au"})


def test_token_is_optional_and_redacted():
    settings = Settings.from_env({"SMARTSHEET_API_TOKEN": "synthetic-secret"})
    assert "synthetic-secret" not in repr(settings)
    assert "synthetic-secret" not in str(settings)
    assert "synthetic-secret" not in settings.model_dump_json()
    assert "synthetic-secret" not in json.dumps(settings.model_dump(mode="json"))


def test_empty_token_is_none():
    assert Settings.from_env({"SMARTSHEET_API_TOKEN": ""}).smartsheet_api_token is None
