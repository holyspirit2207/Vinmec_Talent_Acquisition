"""Pure text normalization with content-free audit data (AI-IN-05/06)."""

from __future__ import annotations

from dataclasses import dataclass
import re
import unicodedata


ZERO_WIDTH = frozenset("\u180e\u200b\u200c\u200d\u2060\ufeff")
BIDI_OVERRIDE = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")

_CONFUSABLES = str.maketrans(
    {
        "\u0410": "A", "\u0412": "B", "\u0415": "E", "\u041a": "K", "\u041c": "M",
        "\u041d": "H", "\u041e": "O", "\u0420": "P", "\u0421": "C", "\u0422": "T",
        "\u0425": "X", "\u0430": "a", "\u0435": "e", "\u043e": "o", "\u0440": "p",
        "\u0441": "c", "\u0445": "x", "\u0443": "y", "\u0456": "i", "\u0458": "j",
    }
)

_BASE64_BLOB = re.compile(r"(?<![A-Za-z0-9+/])[A-Za-z0-9+/]{40,}={0,2}(?![A-Za-z0-9+/=])")
_PERCENT_BLOB = re.compile(r"(?:(?:%[0-9A-Fa-f]{2})){8,}")
_HTML_ENTITY_BLOB = re.compile(r"(?:(?:&(?:#[0-9]{1,7}|#x[0-9A-Fa-f]{1,6}|[A-Za-z][A-Za-z0-9]{1,31});)){8,}")

_MODIFICATION_CODES = (
    "nfkc_folded",
    "zero_width_removed",
    "control_removed",
    "bidi_override_removed",
    "confusable_folded",
)
_DETECTION_CODES = (
    ("base64_blob_detected", _BASE64_BLOB),
    ("percent_blob_detected", _PERCENT_BLOB),
    ("html_entity_blob_detected", _HTML_ENTITY_BLOB),
)


@dataclass(frozen=True, slots=True)
class NormalizedText:
    text: str
    flags: tuple[str, ...]
    counts: tuple[tuple[str, int], ...]


def normalize_text(text: str) -> NormalizedText:
    """Return normalized text and fixed, content-free audit codes/counts."""
    if not isinstance(text, str):
        raise TypeError("normalize_invalid_type")

    normalized = unicodedata.normalize("NFKC", text)
    counts = {code: 0 for code in _MODIFICATION_CODES}
    if normalized != text:
        counts["nfkc_folded"] = sum(unicodedata.normalize("NFKC", char) != char for char in text) or 1
    counts["confusable_folded"] = sum(
        unicodedata.east_asian_width(char) == "F" and unicodedata.normalize("NFKC", char) != char
        for char in text
    )

    retained: list[str] = []
    for character in normalized:
        if character in ZERO_WIDTH:
            counts["zero_width_removed"] += 1
        elif character in BIDI_OVERRIDE:
            counts["bidi_override_removed"] += 1
        elif unicodedata.category(character) == "Cc":
            counts["control_removed"] += 1
        else:
            retained.append(character)

    cleaned = "".join(retained)
    folded = cleaned.translate(_CONFUSABLES)
    counts["confusable_folded"] += sum(left != right for left, right in zip(cleaned, folded))

    audit_counts = [(code, counts[code]) for code in _MODIFICATION_CODES if counts[code]]
    for code, pattern in _DETECTION_CODES:
        count = sum(1 for _ in pattern.finditer(folded))
        if count:
            audit_counts.append((code, count))

    return NormalizedText(
        text=folded,
        flags=tuple(code for code, _ in audit_counts),
        counts=tuple(audit_counts),
    )
