"""Fail-closed local HMAC verification for synthetic artifacts (AI-IN-10/11)."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import hmac
import os
from pathlib import Path
import stat


KEY_FILENAME = ".synthetic-ai-hmac.key"
MARKER_PREFIX = b"\n%VINMEC-SYNTHETIC-HMAC-SHA256:"
MARKER_LENGTH = len(MARKER_PREFIX) + 64 + 1


@dataclass(frozen=True, slots=True)
class SyntheticGateResult:
    allowed: bool
    code: str


def _key(data_dir: Path) -> bytes | None:
    descriptor = None
    try:
        root = data_dir.resolve(strict=True)
        path = root / KEY_FILENAME
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        details = os.fstat(descriptor)
        if not stat.S_ISREG(details.st_mode) or details.st_mode & 0o077:
            return None
        key = os.read(descriptor, 33)
    except (OSError, ValueError):
        return None
    finally:
        if descriptor is not None:
            os.close(descriptor)
    return key if len(key) == 32 else None


def verify_synthetic_file(path: Path | str, data_dir: Path | str) -> SyntheticGateResult:
    """Verify an artifact marker; this function never creates or changes a key."""
    try:
        key = _key(Path(data_dir))
        document = Path(path).read_bytes()
    except (OSError, TypeError, ValueError):
        return SyntheticGateResult(False, "synthetic_gate_denied")
    if key is None or len(document) < MARKER_LENGTH:
        return SyntheticGateResult(False, "synthetic_gate_denied")

    payload, marker = document[:-MARKER_LENGTH], document[-MARKER_LENGTH:]
    if not marker.startswith(MARKER_PREFIX) or marker[-1:] != b"\n":
        return SyntheticGateResult(False, "synthetic_gate_denied")
    supplied = marker[len(MARKER_PREFIX):-1]
    expected = hmac.new(key, payload, hashlib.sha256).hexdigest().encode("ascii")
    allowed = len(supplied) == 64 and hmac.compare_digest(supplied, expected)
    return SyntheticGateResult(allowed, "synthetic_gate_allowed" if allowed else "synthetic_gate_denied")
