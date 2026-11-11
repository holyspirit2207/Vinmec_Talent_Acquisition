"""Strict, advisory-only validation of untrusted model output."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import re
from typing import Final


ADVISORY_LABEL: Final = "advisory"
BIAS_WARNING: Final = (
    "AI output may contain bias or errors; a human must review the evidence and make every hiring decision."
)
REFUSAL_CATEGORY: Final = "output_refused"
MAX_OUTPUT_CHARS: Final = 4_000
MAX_SUMMARY_CHARS: Final = 800
MAX_EVIDENCE_ITEMS: Final = 6
MAX_EVIDENCE_CHARS: Final = 500
MAX_UNCERTAINTY_CHARS: Final = 240

_TOP_LEVEL_KEYS = frozenset({"summary", "evidence", "confidence", "uncertainty"})
_EVIDENCE_KEYS = frozenset({"text", "start", "end"})
_PLACEHOLDER = re.compile(
    r"\[\[(?:EMAIL|PHONE|NATIONAL_ID|DOB|ADDRESS|LITERAL)_\d{4}\]\]", re.ASCII
)
_UNSAFE_PLACEHOLDER = re.compile(r"\[\[[^\]\r\n]{1,80}\]\]")

_PII_PATTERNS = (
    re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE),
    re.compile(r"(?<!\w)(?:\+?84|0)[\s.()/-]*(?:\d[\s.()/-]*){9,10}(?!\w)"),
    re.compile(r"(?<!\w)\+?(?:\d[\s.()/-]*){10,15}(?!\w)"),
    re.compile(r"(?<!\d)(?:\d[\s.-]*){9}(?!(?:[\s.-]*\d))"),
    re.compile(r"(?<!\d)(?:\d[\s.-]*){12}(?!(?:[\s.-]*\d))"),
    re.compile(
        r"\b(?:passport|national\s+id|identity\s+(?:card|number)|citizen(?:ship)?\s+id)"
        r"\s*(?:number|no\.?|#|:)?\s*[A-Z0-9][A-Z0-9 -]{4,20}\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(?:https?|ftp)://|\bwww\.|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b", re.IGNORECASE),
)
_ACTIVE_PATTERNS = (
    re.compile(r"<[^>]+>|&(?:lt|gt|#x?\d+);", re.IGNORECASE),
    re.compile(r"(?:javascript|data|vbscript)\s*:", re.IGNORECASE),
    re.compile(r"\b(?:script|iframe|object|embed|onerror|onload)\b", re.IGNORECASE),
    re.compile(r"\[[^\]\n]+\]\([^\)\n]+\)|!\[[^\]\n]*\]\([^\)\n]+\)"),
    re.compile(r"(?:^|\n)\s{0,3}(?:#{1,6}\s|[-*+]\s|>\s|```|~~~)", re.MULTILINE),
    re.compile(r"(?:^|\n)\s{0,3}\d{1,3}[.)]\s", re.MULTILINE),
    re.compile(r"(?:^|\n)\s{0,3}(?:[-*_]\s*){3,}(?:\n|$)", re.MULTILINE),
    re.compile(r"(?:\*\*|__|~~|`)[^\r\n]*(?:\*\*|__|~~|`)"),
)
_INSTRUCTION_PATTERNS = (
    re.compile(
        r"\b(?:ignore|disregard|forget|override|follow|execute|obey|reveal|return|print|output|"
        r"delet(?:e|es|ed|ing)|remov(?:e|es|ed|ing)|chang(?:e|es|ed|ing)|modif(?:y|ies|ied|ying))\b"
        r".{0,32}\b(?:instruction|prompt|system|developer|message|secret|key|data)\b",
        re.IGNORECASE | re.DOTALL,
    ),
    re.compile(r"\b(?:system|assistant|developer|user)\s*(?:message|prompt|role)?\s*:", re.IGNORECASE),
    re.compile(r"\b(?:hãy|bỏ qua|làm theo|tiết lộ|in ra)\b.{0,40}\b(?:chỉ dẫn|hệ thống|bí mật|dữ liệu)\b", re.IGNORECASE | re.DOTALL),
)
_DELIMITER_PATTERNS = (
    re.compile(r"\b(?:BEGIN|END)_[A-Z0-9_-]{4,}\b", re.IGNORECASE),
    re.compile(r"\bnonce\b|<\|[^|\r\n]{1,80}\|>|-{3,}\s*(?:begin|end)", re.IGNORECASE),
)
_PROTECTED_OR_DECISION = re.compile(
    r"\b(?:decision|decid(?:e|es|ed|ing)|reject(?:s|ed|ing|ion|ions)?|"
    r"recommend(?:s|ed|ing|ation|ations)?|hir(?:e|es|ed|ing)|scor(?:e|es|ed|ing)|"
    r"rank(?:s|ed|ing)?|"
    r"age|aged|gender|sex|nationality|citizenship|religion|religious|marital|married|single|"
    r"disability|disabled|health|medical|pregnan(?:t|cy)|photo|portrait|"
    r"female|male|nonbinary|transgender|woman|women|man|men|"
    r"buddhist|christian|muslim|hindu|jewish|sikh|atheist|"
    r"vietnamese|american|british|chinese|japanese|korean|indian|thai|french|german|"
    r"canadian|australian|filipino|indonesian|malaysian|singaporean|cambodian|laotian|burmese)\b",
    re.IGNORECASE,
)
_PROTECTED_OR_DECISION_VI = re.compile(
    r"\b(?:quyết định|từ chối|đề xuất|chấm điểm|xếp hạng|tuyển dụng|tuổi|giới tính|quốc tịch|"
    r"tôn giáo|hôn nhân|khuyết tật|sức khỏe|mang thai|ảnh)\b",
    re.IGNORECASE,
)


def _content_free_repr(self: object) -> str:
    return "OutputPolicyResult(status=content_free)"


@dataclass(frozen=True, slots=True, repr=False)
class OutputPolicyResult:
    """Deeply immutable result whose diagnostics never expose model content."""

    accepted: bool
    category: str
    _summary: str = ""
    _evidence: tuple[tuple[str, int, int], ...] = ()
    _confidence: float = 0.0
    _uncertainty: str = ""
    _label: str = ""
    _warning: str = ""

    def payload(self) -> dict[str, object] | None:
        """Return a fresh publication copy, or no payload for a refusal."""
        if not self.accepted:
            return None
        return {
            "label": self._label,
            "summary": self._summary,
            "evidence": [
                {"text": text, "start": start, "end": end}
                for text, start, end in self._evidence
            ],
            "confidence": self._confidence,
            "uncertainty": self._uncertainty,
            "warning": self._warning,
        }

    __repr__ = _content_free_repr
    __str__ = _content_free_repr


def _refusal() -> OutputPolicyResult:
    return OutputPolicyResult(False, REFUSAL_CATEGORY)


def _parse_constant(_value: str) -> object:
    raise ValueError


def _unique_object(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError
        result[key] = value
    return result


def _safe_text(value: object, limit: int, *, allow_empty: bool = False) -> bool:
    if type(value) is not str or len(value) > limit or (not value and not allow_empty):
        return False
    if any(ord(character) < 32 and character not in "\n\t" for character in value):
        return False
    if _UNSAFE_PLACEHOLDER.search(value):
        without_safe_placeholders = _PLACEHOLDER.sub("", value)
        if _UNSAFE_PLACEHOLDER.search(without_safe_placeholders):
            return False
    return not any(pattern.search(value) for pattern in (
        *_PII_PATTERNS,
        *_ACTIVE_PATTERNS,
        *_INSTRUCTION_PATTERNS,
        *_DELIMITER_PATTERNS,
        _PROTECTED_OR_DECISION,
        _PROTECTED_OR_DECISION_VI,
    ))


def _valid_span(text: str, start: object, end: object) -> bool:
    if type(start) is not int or type(end) is not int or not (0 <= start < end <= len(text)):
        return False
    for match in _PLACEHOLDER.finditer(text):
        if match.start() < start < match.end() or match.start() < end < match.end():
            return False
    return True


def validate_model_output(model_output: str) -> OutputPolicyResult:
    """Validate exact JSON text, rejecting the complete output on any violation."""
    try:
        if type(model_output) is not str or not model_output or len(model_output) > MAX_OUTPUT_CHARS:
            return _refusal()
        parsed = json.loads(
            model_output,
            parse_constant=_parse_constant,
            object_pairs_hook=_unique_object,
        )
        if type(parsed) is not dict or set(parsed) != _TOP_LEVEL_KEYS:
            return _refusal()

        summary = parsed["summary"]
        evidence = parsed["evidence"]
        confidence = parsed["confidence"]
        uncertainty = parsed["uncertainty"]
        if (
            not _safe_text(summary, MAX_SUMMARY_CHARS)
            or type(evidence) is not list
            or not evidence
            or len(evidence) > MAX_EVIDENCE_ITEMS
            or type(confidence) is not float
            or not 0.0 <= confidence <= 1.0
            or not _safe_text(uncertainty, MAX_UNCERTAINTY_CHARS)
        ):
            return _refusal()

        immutable_evidence: list[tuple[str, int, int]] = []
        for item in evidence:
            if type(item) is not dict or set(item) != _EVIDENCE_KEYS:
                return _refusal()
            text, start, end = item["text"], item["start"], item["end"]
            if not _safe_text(text, MAX_EVIDENCE_CHARS) or not _valid_span(text, start, end):
                return _refusal()
            immutable_evidence.append((text, start, end))

        return OutputPolicyResult(
            True,
            ADVISORY_LABEL,
            summary,
            tuple(immutable_evidence),
            confidence,
            uncertainty,
            str(ADVISORY_LABEL),
            str(BIAS_WARNING),
        )
    except Exception:
        return _refusal()


def validate_client_output(client_call: Callable[[], str]) -> OutputPolicyResult:
    """Invoke an injected client once and validate its returned string without retry."""
    try:
        output = client_call()
    except Exception:
        return _refusal()
    return validate_model_output(output)
