"""Content-free local audit primitives (AI-LOG-01, AI-LOG-03..05)."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import unicodedata
from typing import Final


AUDIT_STATUSES: Final = ("reserved", "committed", "released", "refused")
GUARDRAIL_DECISIONS: Final = ("allow", "deny")
LATENCY_BUCKETS: Final = ("none", "fast", "medium", "slow")
REFUSAL_REASONS: Final = (
    "none", "invalid_request", "unknown_reservation", "invalid_latency",
    "over_cap", "cooldown", "state_error", "audit_error",
)
IDENTIFIER_DIGEST_BYTES: Final = 32


@dataclass(frozen=True, slots=True, repr=False)
class AuditPolicy:
    statuses: tuple[str, ...]
    decisions: tuple[str, ...]
    latency_buckets: tuple[str, ...]
    refusal_reasons: tuple[str, ...]
    digest_bytes: int

    def __repr__(self) -> str:
        return "AuditPolicy(redacted)"

    __str__ = __repr__


def snapshot_audit_policy() -> AuditPolicy:
    return AuditPolicy(
        tuple(AUDIT_STATUSES),
        tuple(GUARDRAIL_DECISIONS),
        tuple(LATENCY_BUCKETS),
        tuple(REFUSAL_REASONS),
        IDENTIFIER_DIGEST_BYTES,
    )


def safe_identifier(value: object) -> bool:
    """Accept bounded ordinary text, rejecting every control/format character."""
    if type(value) is not str or not value or len(value) > 256:
        return False
    return not any(unicodedata.category(char) in ("Cc", "Cf") for char in value)


def keyed_identifier(key: bytes, value: str, digest_bytes: int) -> str:
    return hmac.new(key, value.encode("utf-8"), hashlib.sha256).hexdigest()[
        : digest_bytes * 2
    ]


def audit_values_valid(
    status: object,
    decision: object,
    latency_bucket: object,
    call_count: object,
    token_count: object,
    statuses: tuple[str, ...],
    decisions: tuple[str, ...],
    latency_buckets: tuple[str, ...],
) -> bool:
    return (
        type(status) is str
        and status in statuses
        and type(decision) is str
        and decision in decisions
        and type(latency_bucket) is str
        and latency_bucket in latency_buckets
        and type(call_count) is int
        and call_count >= 0
        and type(token_count) is int
        and token_count >= 0
    )
