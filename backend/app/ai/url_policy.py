"""Pure, fail-closed AI gateway configuration validation."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
import ipaddress
import re
import unicodedata
from urllib.parse import urlsplit


AI_GATEWAY_PATH = "/v1"
AI_CONFIG_REFUSED = "ai_config_refused"
_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_INTERNAL_LABELS = frozenset(
    {"internal", "intranet", "local", "localhost", "metadata", "home", "lan"}
)
Resolver = Callable[[str], Iterable[str]]


@dataclass(frozen=True, slots=True, repr=False)
class AIConfig:
    """Immutable validated values, or one content-free refusal."""

    enabled: bool = False
    base_url: str = ""
    model: str = ""
    api_key: str = ""
    allowed_hosts: tuple[str, ...] = ()
    resolved_addresses: tuple[str, ...] = ()
    refusal: str = AI_CONFIG_REFUSED

    def __repr__(self) -> str:
        return "AIConfig(enabled=True)" if self.enabled else "AIConfig(refused)"

    __str__ = __repr__


def _refused() -> AIConfig:
    return AIConfig()


def _clean_scalar(value: object, limit: int) -> str | None:
    if not isinstance(value, str) or not value or len(value) > limit:
        return None
    if value != value.strip():
        return None
    if any(unicodedata.category(char) in {"Cc", "Cf"} for char in value):
        return None
    return value


def _valid_dns_host(host: str) -> bool:
    if (
        not host
        or len(host) > 253
        or host != host.lower()
        or not host.isascii()
        or host.endswith(".")
        or "." not in host
    ):
        return False
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    labels = host.split(".")
    return all(_DNS_LABEL.fullmatch(label) for label in labels) and not any(
        label in _INTERNAL_LABELS for label in labels
    )


def _authority(host: str, port: int | None) -> str:
    return host if port is None else f"{host}:{port}"


def _parse_allowed(raw: object) -> tuple[str, ...] | None:
    text = _clean_scalar(raw, 4096)
    if text is None:
        return None
    entries = text.split(",")
    if not entries or len(entries) > 64:
        return None
    parsed: list[str] = []
    for entry in entries:
        if not entry or entry != entry.strip() or entry.count(":") > 1:
            return None
        host, separator, port_text = entry.partition(":")
        if not _valid_dns_host(host):
            return None
        if separator:
            if not port_text.isascii() or not port_text.isdecimal():
                return None
            if port_text.startswith("0") or not 1 <= int(port_text) <= 65535:
                return None
            authority = f"{host}:{int(port_text)}"
        else:
            authority = host
        if authority in parsed:
            return None
        parsed.append(authority)
    return tuple(parsed)


def _parse_base_url(raw: object) -> tuple[str, str] | None:
    value = _clean_scalar(raw, 2048)
    if value is None or not value.isascii() or "\\" in value:
        return None
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except (TypeError, ValueError):
        return None
    host = parsed.hostname or ""
    if (
        parsed.scheme != "https"
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or parsed.path != AI_GATEWAY_PATH
        or not _valid_dns_host(host)
        or parsed.netloc != _authority(host, port)
    ):
        return None
    return value, _authority(host, port)


def _safe_address(value: object) -> str | None:
    if not isinstance(value, str) or value != value.strip():
        return None
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return None
    mapped = getattr(address, "ipv4_mapped", None)
    forbidden = (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )
    mapped_forbidden = mapped is not None and (
        mapped.is_loopback
        or mapped.is_private
        or mapped.is_link_local
        or mapped.is_multicast
        or mapped.is_reserved
        or mapped.is_unspecified
    )
    if forbidden or mapped_forbidden or not address.is_global:
        return None
    return address.compressed


def validate_ai_config(environ: Mapping[str, str], resolver: Resolver) -> AIConfig:
    """Validate only caller-supplied values; resolver injection is mandatory."""
    try:
        source = dict(environ)
        enabled = source.get("AI_ENABLED")
        if enabled not in {"1", "true"}:
            return _refused()
        model = _clean_scalar(source.get("AI_MODEL"), 256)
        api_key = _clean_scalar(source.get("AI_API_KEY"), 8192)
        allowed = _parse_allowed(source.get("AI_ALLOWED_HOSTS"))
        base = _parse_base_url(source.get("AI_BASE_URL"))
        if model is None or api_key is None or allowed is None or base is None:
            return _refused()
        base_url, authority = base
        if authority not in allowed:
            return _refused()
        host = urlsplit(base_url).hostname
        if host is None:
            return _refused()
        raw_addresses = tuple(resolver(host))
        if not raw_addresses or len(raw_addresses) > 64:
            return _refused()
        addresses = tuple(_safe_address(item) for item in raw_addresses)
        if any(item is None for item in addresses):
            return _refused()
        return AIConfig(
            enabled=True,
            base_url=base_url,
            model=model,
            api_key=api_key,
            allowed_hosts=allowed,
            resolved_addresses=tuple(item for item in addresses if item is not None),
            refusal="",
        )
    except Exception:
        return _refused()
