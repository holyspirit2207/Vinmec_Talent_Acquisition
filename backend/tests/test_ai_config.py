from dataclasses import FrozenInstanceError
from pathlib import Path
import socket

import pytest

from app.ai.url_policy import AI_CONFIG_REFUSED, AIConfig, validate_ai_config
from app.config import Settings


PUBLIC_ADDRESSES = ("93.184.216.34", "2606:2800:220:1:248:1893:25c8:1946")
NO_ENV_FILE = Path(__file__).with_name("synthetic-no-env-file")


def configured(**overrides: str) -> dict[str, str]:
    values = {
        "AI_ENABLED": "1",
        "AI_BASE_URL": "https://example.invalid/v1",
        "AI_MODEL": "synthetic-model",
        "AI_API_KEY": "FAKE_AI_KEY_NEVER_REAL",
        "AI_ALLOWED_HOSTS": "example.invalid",
    }
    values.update(overrides)
    return values


def resolve_public(_host: str) -> tuple[str, ...]:
    return PUBLIC_ADDRESSES


@pytest.mark.parametrize("enabled", [None, "", "0", "false", "TRUE", "yes", " 1 "])
def test_kill_switch_defaults_off_and_ambiguous_values_refuse(enabled):
    values = configured()
    if enabled is None:
        values.pop("AI_ENABLED")
    else:
        values["AI_ENABLED"] = enabled
    assert validate_ai_config(values, resolve_public) == AIConfig()
    assert Settings.from_env(values, env_file=NO_ENV_FILE).ai_enabled is False


@pytest.mark.parametrize("name", ["AI_MODEL", "AI_BASE_URL", "AI_API_KEY", "AI_ALLOWED_HOSTS"])
def test_required_empty_values_refuse(name):
    assert validate_ai_config(configured(**{name: ""}), resolve_public) == AIConfig()


HOSTILE_URLS = (
    "http://example.invalid/v1",
    "ftp://example.invalid/v1",
    "//example.invalid/v1",
    "https://user@example.invalid/v1",
    "https://user:pass@example.invalid/v1",
    "https://example.invalid@evil.invalid/v1",
    "https://example.invalid\\@evil.invalid/v1",
    "https:\\example.invalid\\v1",
    "https://example%2einvalid/v1",
    "https://example.invalid./v1",
    "https://EXAMPLE.invalid/v1",
    "https://127.0.0.1/v1",
    "https://[::1]/v1",
    "https://2130706433/v1",
    "https://0177.0.0.1/v1",
    "https://0x7f.0.0.1/v1",
    "https://localhost.localdomain/v1",
    "https://service.internal/v1",
    "https://metadata.google.internal/v1",
    "https://169.254.169.254/v1",
    "https://examplе.invalid/v1",  # Cyrillic e
    "https://example.invalid/V1",
    "https://example.invalid/",
    "https://example.invalid/v1/",
    "https://example.invalid/v1/models",
    "https://example.invalid/%76%31",
    "https://example.invalid/v1?x=1",
    "https://example.invalid/v1#x",
    " https://example.invalid/v1",
    "https://example.invalid/v1 ",
    "https://example.invalid\n/v1",
    "https://exam\u200bple.invalid/v1",
    "https://example.invalid:0/v1",
    "https://example.invalid:65536/v1",
    "https://example.invalid:0443/v1",
    "https://example.invalid:/v1",
    "https:///v1",
    "https://example..invalid/v1",
    "https://-example.invalid/v1",
    "https://example-.invalid/v1",
    "x" * 2049,
)


@pytest.mark.parametrize("url", HOSTILE_URLS)
def test_hostile_base_url_variants_refuse(url):
    assert validate_ai_config(configured(AI_BASE_URL=url), resolve_public) == AIConfig()


@pytest.mark.parametrize(
    "allowed",
    [
        "",
        "EXAMPLE.invalid",
        "example.invalid.",
        "example%2einvalid",
        "https://example.invalid",
        "example.invalid/v1",
        "example.invalid:0",
        "example.invalid:65536",
        "example.invalid:0443",
        "example.invalid, example.net",
        "example.invalid,example.invalid",
        "127.0.0.1",
        "[::1]",
        "service.internal",
        "examplе.invalid",
        "example.invalid\u200b",
        "x" * 4097,
    ],
)
def test_hostile_allow_list_variants_refuse(allowed):
    assert validate_ai_config(configured(AI_ALLOWED_HOSTS=allowed), resolve_public) == AIConfig()


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://example.invalid/v1", "example.invalid"),
        ("https://gateway.example.invalid/v1", "gateway.example.invalid"),
        ("https://example.invalid:8443/v1", "example.invalid:8443"),
    ],
)
def test_benign_urls_and_exact_explicit_port_pass(url, allowed):
    result = validate_ai_config(
        configured(AI_BASE_URL=url, AI_ALLOWED_HOSTS=allowed), resolve_public
    )
    assert result.enabled is True
    assert result.base_url == url
    assert result.resolved_addresses == PUBLIC_ADDRESSES


def test_non_default_port_requires_exact_allow_list_entry():
    result = validate_ai_config(
        configured(AI_BASE_URL="https://example.invalid:8443/v1"), resolve_public
    )
    assert result == AIConfig()


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.1",
        "169.254.169.254",
        "224.0.0.1",
        "240.0.0.1",
        "0.0.0.0",
        "::1",
        "fc00::1",
        "fe80::1",
        "ff02::1",
        "::",
        "::ffff:127.0.0.1",
        "::ffff:10.0.0.1",
    ],
)
def test_any_forbidden_ipv4_or_ipv6_address_refuses(address):
    resolver = lambda _host: (PUBLIC_ADDRESSES[0], address)
    assert validate_ai_config(configured(), resolver) == AIConfig()


@pytest.mark.parametrize("addresses", [(), ("not-an-ip",), (PUBLIC_ADDRESSES[0], "")])
def test_empty_or_malformed_resolution_refuses(addresses):
    assert validate_ai_config(configured(), lambda _host: addresses) == AIConfig()


def test_resolver_failure_is_content_free_and_never_raises():
    def failing(_host):
        raise RuntimeError("FAKE_AI_KEY_NEVER_REAL https://private.invalid")

    result = validate_ai_config(configured(), failing)
    assert str(result) == "AIConfig(refused)"
    assert repr(result) == "AIConfig(refused)"
    assert result.refusal == AI_CONFIG_REFUSED


def test_result_is_deeply_immutable_and_inputs_are_copied():
    values = configured()
    result = validate_ai_config(values, resolve_public)
    values["AI_MODEL"] = "changed"
    assert result.model == "synthetic-model"
    assert all(isinstance(value, (bool, str, tuple)) for value in result.__getstate__())
    with pytest.raises((FrozenInstanceError, AttributeError)):
        result.model = "changed"


def test_key_is_absent_from_settings_and_result_text(caplog):
    key = "FAKE_AI_KEY_NEVER_REAL"
    url = "https://example.invalid/v1"
    host = "example.invalid"
    values = configured(AI_API_KEY=key)
    settings = Settings.from_env(values, env_file=NO_ENV_FILE)
    result = validate_ai_config(configured(AI_API_KEY=key), resolve_public)
    with pytest.raises(ValueError) as error:
        Settings.from_env({**values, "APP_PORT": "invalid"}, env_file=NO_ENV_FILE)
    rendered = f"{settings!s} {settings!r} {result!s} {result!r} {error.value} {caplog.text}"
    dumped = repr(settings.model_dump())
    for sensitive in (key, url, host):
        assert sensitive not in rendered
        assert sensitive not in dumped
    assert not {
        "ai_base_url",
        "ai_model",
        "ai_api_key",
        "ai_allowed_hosts",
    } & settings.model_dump().keys()


def test_synthetic_dotenv_invalid_url_remains_refused(tmp_path):
    dotenv = tmp_path / "synthetic.env"
    dotenv.write_text(
        "AI_ENABLED=1\n"
        "AI_BASE_URL=http://dotenv.invalid/v1\n"
        "AI_MODEL=synthetic-model\n"
        "AI_API_KEY=FAKE_DOTENV_KEY\n"
        "AI_ALLOWED_HOSTS=dotenv.invalid\n",
        encoding="utf-8",
    )
    settings = Settings.from_env({}, env_file=dotenv)
    result = validate_ai_config(
        {
            "AI_ENABLED": "1" if settings.ai_enabled else "0",
            "AI_BASE_URL": settings.ai_base_url,
            "AI_MODEL": settings.ai_model,
            "AI_API_KEY": settings.ai_api_key.get_secret_value(),
            "AI_ALLOWED_HOSTS": settings.ai_allowed_hosts,
        },
        resolve_public,
    )
    assert result == AIConfig()


def test_explicit_environment_overrides_synthetic_dotenv(tmp_path):
    dotenv = tmp_path / "synthetic.env"
    dotenv.write_text(
        "AI_ENABLED=0\nAI_BASE_URL=http://dotenv.invalid/v1\nAI_MODEL=dotenv-model\n"
        "AI_API_KEY=FAKE_DOTENV_KEY\nAI_ALLOWED_HOSTS=dotenv.invalid\n",
        encoding="utf-8",
    )
    values = configured()
    settings = Settings.from_env(values, env_file=dotenv)
    assert settings.ai_enabled is True
    assert settings.ai_base_url == values["AI_BASE_URL"]
    assert settings.ai_model == values["AI_MODEL"]
    assert settings.ai_api_key.get_secret_value() == values["AI_API_KEY"]
    assert settings.ai_allowed_hosts == values["AI_ALLOWED_HOSTS"]
    assert validate_ai_config(values, resolve_public).enabled is True


def test_absent_working_directory_dotenv_is_fail_closed(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    settings = Settings.from_env({})
    assert settings.ai_enabled is False
    assert settings.ai_base_url == ""
    assert settings.ai_model == ""
    assert settings.ai_api_key is None
    assert settings.ai_allowed_hosts == ""


def test_validator_never_uses_socket_or_module_environment(monkeypatch):
    monkeypatch.setattr(socket, "getaddrinfo", lambda *_a, **_k: pytest.fail("DNS used"))
    result = validate_ai_config(configured(), resolve_public)
    assert result.enabled is True
