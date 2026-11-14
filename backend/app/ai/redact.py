"""Local reversible PII redaction (AI-IN-07/08, AI-LOG-01/07).

Regex redaction cannot guarantee detection of unusual phone, date, identifier, or free-form address
spellings, so callers must not treat it as proof that arbitrary text is PII-free.
"""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Final
import unicodedata


_PLACEHOLDER = re.compile(r"\[\[(?:NAME|EMAIL|PHONE|NATIONAL_ID|DOB|ADDRESS|LITERAL)_\d{4}\]\]")
_PATTERNS: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        "EMAIL",
        re.compile(r"(?<![\w.+-])[A-Za-z0-9][A-Za-z0-9._%+-]{0,63}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)+", re.ASCII),
    ),
    (
        "PHONE",
        re.compile(r"(?<!\d)(?:\+84|84|0)(?:[ .()-]*\d){9}(?!\d)"),
    ),
    (
        "NATIONAL_ID",
        re.compile(r"(?<!\d)(?:\d[ .-]?){8}\d(?![ .-]?\d)|(?<!\d)(?:\d[ .-]?){11}\d(?!\d)"),
    ),
    (
        "DOB",
        re.compile(r"(?<!\d)(?:0?[1-9]|[12]\d|3[01])[./-](?:0?[1-9]|1[0-2])[./-](?:19|20)\d{2}(?!\d)|(?<!\d)(?:19|20)\d{2}[./-](?:0?[1-9]|1[0-2])[./-](?:0?[1-9]|[12]\d|3[01])(?!\d)"),
    ),
    (
        "ADDRESS",
        re.compile(r"(?im)(?P<label>\b(?:địa\s*chỉ|dia\s*chi|address|residence)\s*:\s*)(?P<value>[^\r\n]{3,200})"),
    ),
)


class RedactionError(ValueError):
    """A fail-closed error containing only a fixed category code."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


@dataclass(frozen=True, slots=True)
class RedactionPreview:
    """Content-free counts suitable for UI previews and audit metadata."""

    counts: tuple[tuple[str, int], ...]
    total: int


@dataclass(frozen=True, slots=True, repr=False)
class RedactionMap:
    """Memory-only reversible entries with content-free string/log forms."""

    _entries: tuple[tuple[str, str], ...]

    def __post_init__(self) -> None:
        if not isinstance(self._entries, tuple):
            raise RedactionError("redaction_invalid_mapping")
        placeholders: set[str] = set()
        for entry in self._entries:
            if (
                not isinstance(entry, tuple)
                or len(entry) != 2
                or not all(isinstance(part, str) for part in entry)
                or not _PLACEHOLDER.fullmatch(entry[0])
                or not entry[1]
                or entry[0] in placeholders
            ):
                raise RedactionError("redaction_invalid_mapping")
            placeholders.add(entry[0])

    def __repr__(self) -> str:
        return f"RedactionMap(entries={len(self._entries)})"

    __str__ = __repr__

    def restore(self, text: str) -> str:
        """Restore locally only when every generated placeholder occurs once."""
        if type(text) is not str:
            raise RedactionError("redaction_invalid_type")
        if any(text.count(placeholder) != 1 for placeholder, _ in self._entries):
            raise RedactionError("redaction_invalid_state")
        restored = text
        for placeholder, original in reversed(self._entries):
            restored = restored.replace(placeholder, original)
        return restored


@dataclass(frozen=True, slots=True)
class RedactedText:
    text: str
    mapping: RedactionMap
    preview: RedactionPreview

    def restore(self) -> str:
        """Restore this result locally without exposing the map."""
        return self.mapping.restore(self.text)


def _fold_accents(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value)
        if unicodedata.category(char) != "Mn").replace("đ", "d").replace("Đ", "D")


def redact_text(text: str, names: tuple[str, ...] = ()) -> RedactedText:
    """Replace supported PII with deterministic, unique typed placeholders."""
    if type(text) is not str:
        raise RedactionError("redaction_invalid_type")

    entries: list[tuple[str, str]] = []
    counts: dict[str, int] = {}

    def replace(kind: str, original: str) -> str:
        placeholder = f"[[{kind}_{len(entries) + 1:04d}]]"
        entries.append((placeholder, original))
        counts[kind] = counts.get(kind, 0) + 1
        return placeholder

    redacted = _PLACEHOLDER.sub(lambda match: replace("LITERAL", match.group(0)), text)
    variants = []
    for name in names:
        normalized = unicodedata.normalize("NFC", name).strip()
        if normalized:
            variants.extend((normalized, _fold_accents(normalized)))
    for name in sorted(set(variants), key=len, reverse=True):
        pattern = re.compile(re.escape(name).replace(r"\ ", r"\s+"), re.IGNORECASE)
        redacted = pattern.sub(lambda match: replace("NAME", match.group(0)), redacted)
    for kind, pattern in _PATTERNS:
        if kind == "ADDRESS":
            redacted = pattern.sub(
                lambda match: match.group("label") + replace(kind, match.group("value")),
                redacted,
            )
        else:
            redacted = pattern.sub(lambda match, category=kind: replace(category, match.group(0)), redacted)

    preview_counts = tuple((kind.lower(), counts[kind]) for kind in counts)
    return RedactedText(
        text=redacted,
        mapping=RedactionMap(tuple(entries)),
        preview=RedactionPreview(preview_counts, len(entries)),
    )
