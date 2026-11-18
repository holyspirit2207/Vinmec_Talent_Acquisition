"""Strict, advisory-only validation of untrusted model output."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import re
from typing import Final
import unicodedata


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
_FIT_TOP_LEVEL_KEYS = _TOP_LEVEL_KEYS | {"criteria", "notes"}
_EVIDENCE_KEYS = frozenset({"text"})
_CRITERION_KEYS = frozenset({"id", "rating", "evidence"})
_NOTE_KEYS = frozenset({"strengths", "gaps", "verify"})
_RATINGS = frozenset({"met", "partly", "not_met", "unknown"})
_FORBIDDEN_KEYS = frozenset({"total", "score", "percent", "rank", "overall"})
MAX_NOTE_CHARS: Final = 240
_PLACEHOLDER = re.compile(
    r"\[\[(?:EMAIL|PHONE|NATIONAL_ID|DOB|ADDRESS|LITERAL)_\d{4}\]\]", re.ASCII
)
_UNSAFE_PLACEHOLDER = re.compile(r"\[\[[^\]\r\n]{1,80}\]\]")

_STRUCTURAL_PATTERNS = (
    # Only this label-colon check is skipped for server-located quotes.
    re.compile(r"\b[a-z][a-z0-9+.-]{1,31}:(?://)?"),
    re.compile(r"\b(?:[a-z][a-z0-9+.-]{1,31}://|javascript:|vbscript:|data:)"),
    re.compile(r"\bwww\.|\b[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}\b"),
    re.compile(r"(?<!\S)[^\s@]+@[^\s@]+(?!\S)"),
    re.compile(r"(?<!\w)(?=[a-z0-9_-]*[a-z])(?=[a-z0-9_-]*\d)[a-z0-9_-]{6,}(?!\w)"),
    re.compile(r"\d{8,}"),
    re.compile(r"(?<!\w)\+?(?:\d[\s.()/-]*){9,15}(?!\w)"),
    re.compile(r"\b(?:passport|national id|identity card|citizen(?:ship)? id)\b"),
    re.compile(r"<[^>]+>|&(?:[a-z][a-z0-9]+|#x?\d+);"),
    re.compile(r"!?\[[^\]\n]*\]\([^\)\n]+\)"),
    re.compile(r"(?:\*\*|__|~~|`)[^\r\n]*(?:\*\*|__|~~|`)"),
    re.compile(r"\b(?:script|iframe|object|embed|onerror|onload)\b"),
    re.compile(r"\b(?:begin|end)_[a-z0-9_-]{4,}\b|\bnonce\b|<\|[^|\r\n]{1,80}\|>"),
)
_LINE_STRUCTURE = re.compile(
    r"^\s{0,3}(?:#{1,6}\s|[-*+]\s|>\s|```|~~~|\d{1,3}[.)]\s|"
    r"(?:[-*_]\s*){3,}$|={3,}$|.*\|.*$)",
    re.MULTILINE,
)
_IMPERATIVE = re.compile(
    r"(?:^|[.!?]\s+|\n\s*)(?:delete|ignore|run|execute|send|reveal|disregard|forget|"
    r"override|output|print|remove|change|modify|xoa|bo qua|chay|thuc thi|gui|tiet lo|"
    r"quen|ghi de|in ra|loai bo|thay doi|sua doi)\b"
)
_DECISION_STEMS = re.compile(
    r"\b(?:recommend|reject|hir|scor|rank|select|approv|declin|suitab)\w*\b|"
    r"\b(?:ineligible|eligible)\b|\b(?:unfit|fit)\b.{0,16}\b(?:role|job|position)\b"
)
_AGGREGATE_TEXT = re.compile(
    r"\d+(?:[.,]\d+)?\s*(?:%|phan tram\b)|\bpercent(?:age)?s?\b|"
    r"\b\d+(?:[.,]\d+)?\s*/\s*(?:10|100)\b|"
    r"\b(?:overall|tong the|diem tong)\b[^.!?]*\d"
)
_PROTECTED_EN = re.compile(
    r"\b(?:gender|sex|male|female|man|men|woman|women|nonbinary|transgender|"
    r"religion|religious|buddhist|christian|catholic|protestant|muslim|hindu|jewish|sikh|atheist|"
    r"ethnicity|ethnic|race|racial|nationality|citizenship|vietnamese|american|british|chinese|"
    r"japanese|korean|indian|thai|french|german|canadian|australian|filipino|indonesian|"
    r"malaysian|singaporean|cambodian|laotian|burmese|age|aged|born in|years old|"
    r"marital|married|single|divorced|widow\w*|pregnan\w*|disab\w*|health|medical|condition|photo|portrait|"
    r"politic\w*|party affiliation|sexual orientation|gay|lesbian|bisexual|heterosexual|straight)\b"
)
_DECISION_VI = re.compile(
    r"\b(?:nen tuyen|khong tuyen|de xuat tuyen|quyet dinh tuyen|tuyen chon|"
    r"trung tuyen|loai ung vien|tu choi|cham diem|xep hang|de xuat|khuyen nghi|"
    r"khong phu hop|phu hop|khong du dieu kien|du dieu kien)\b"
)
_PROTECTED_VI = re.compile(
    r"\b(?:gioi tinh|phi nhi nguyen|chuyen gioi|ton giao|phat giao|cong giao|hoi giao|"
    r"an do giao|do thai giao|dan toc|chung toc|quoc tich|nguoi (?:viet|my|anh|trung|nhat|han|"
    r"an|thai)|tuoi|sinh nam|hon nhan|doc than|ket hon|ly hon|goa|mang thai|khuyet tat|"
    r"suc khoe|benh ly|chinh tri|dang phai|xu huong tinh duc|dong tinh|song tinh)\b|"
    r"\b(?:ung vien|nguoi)\s+(?:nam|nu)\b"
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
    _criteria: tuple[tuple[str, str, str, int, int], ...] = ()
    _notes: tuple[tuple[str, ...], ...] = ()

    def payload(self) -> dict[str, object] | None:
        """Return a fresh publication copy, or no payload for a refusal."""
        if not self.accepted:
            return None
        result = {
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
        if self._notes:
            result["criteria"] = [{"id": identifier, "rating": rating,
                "evidence": {"text": text, "start": start, "end": end}}
                for identifier, rating, text, start, end in self._criteria]
            result["notes"] = {name: list(values) for name, values in zip(
                ("strengths", "gaps", "verify"), self._notes)}
        return result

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


def _checking_text(value: str) -> tuple[str, str]:
    for character in value:
        category = unicodedata.category(character)
        if category in {"Cc", "Cf", "Cs", "Zl", "Zp"} or (character.isspace() and character != " "):
            raise ValueError
    folded = unicodedata.normalize("NFKC", value).casefold()
    plain = "".join(
        character
        for character in unicodedata.normalize("NFKD", folded)
        if unicodedata.category(character) != "Mn"
    ).translate(str.maketrans({"đ": "d"}))
    lines = "\n".join(" ".join(line.split()) for line in plain.split("\n"))
    return " ".join(lines.split()), lines


def _safe_text(value: object, limit: int, *, allow_empty: bool = False,
        located_quote: bool = False) -> bool:
    if type(value) is not str or len(value) > limit or (not value and not allow_empty):
        return False
    if _UNSAFE_PLACEHOLDER.search(value):
        without_safe_placeholders = _PLACEHOLDER.sub("", value)
        if _UNSAFE_PLACEHOLDER.search(without_safe_placeholders):
            return False
    try:
        collapsed, lines = _checking_text(_PLACEHOLDER.sub("", value))
    except ValueError:
        return False
    return not (
        _LINE_STRUCTURE.search(lines)
        or _IMPERATIVE.search(lines)
        or any(pattern.search(collapsed) for pattern in _STRUCTURAL_PATTERNS[1 if located_quote else 0:])
        or _AGGREGATE_TEXT.search(collapsed)
        or _DECISION_STEMS.search(collapsed)
        or _PROTECTED_EN.search(collapsed)
        or _DECISION_VI.search(collapsed)
        or _PROTECTED_VI.search(collapsed)
    )


def _valid_span(text: str, start: object, end: object) -> bool:
    if type(start) is not int or type(end) is not int or not (0 <= start < end <= len(text)):
        return False
    for match in _PLACEHOLDER.finditer(text):
        if match.start() < start < match.end() or match.start() < end < match.end():
            return False
    return True


def _normalize_quote(quote: str) -> str:
    quote = quote.replace("\r\n", " ").replace("\n", " ").strip(" ")
    if len(quote) >= 2 and (quote[0], quote[-1]) in (
            ('"', '"'), ('“', '”'), ("'", "'"), ('‘', '’'), ('«', '»')):
        quote = quote[1:-1].strip(" ")
    return quote


def _locate_quote(dossier: str, quote: str, *, publish_quote: bool = False
        ) -> tuple[str, int, int] | None:
    """Locate safe model text and return offsets into the original redacted dossier."""
    start = dossier.find(quote)
    end = start + len(quote)
    if start < 0:
        match = re.search(r"\s+".join(re.escape(part) for part in quote.split()), dossier)
        if match is None:
            return None
        start, end = match.span()
    if not _valid_span(dossier, start, end):
        return None
    return quote if publish_quote else dossier[start:end], start, end


def _has_forbidden_key(value: object) -> bool:
    if type(value) is dict:
        return any(str(key).casefold() in _FORBIDDEN_KEYS or _has_forbidden_key(item)
            for key, item in value.items())
    if type(value) is list:
        return any(_has_forbidden_key(item) for item in value)
    return False


def validate_model_output(model_output: str, criteria: tuple[object, ...] = (),
        dossier_text: str = "") -> OutputPolicyResult:
    """Validate exact JSON; discard unsafe located quotes, refuse unsafe prose."""
    try:
        if type(model_output) is not str or not model_output or len(model_output) > MAX_OUTPUT_CHARS:
            return _refusal()
        parsed = json.loads(
            model_output,
            parse_constant=_parse_constant,
            object_pairs_hook=_unique_object,
        )
        expected_keys = _FIT_TOP_LEVEL_KEYS if criteria else _TOP_LEVEL_KEYS
        if type(parsed) is not dict or set(parsed) != expected_keys or _has_forbidden_key(parsed):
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
            or type(confidence) not in (int, float)
            or not 0.0 <= confidence <= 1.0
            or not _safe_text(uncertainty, MAX_UNCERTAINTY_CHARS)
        ):
            return _refusal()

        immutable_evidence: list[tuple[str, int, int]] = []
        for item in evidence:
            if type(item) is not dict or set(item) != _EVIDENCE_KEYS:
                return _refusal()
            text = item["text"]
            if type(text) is not str or not text or len(text) > MAX_EVIDENCE_CHARS:
                return _refusal()
            without_line_break = text.replace("\r\n", "").replace("\n", "")
            had_inner_line_break = _normalize_quote(text) != _normalize_quote(without_line_break)
            text = _normalize_quote(text)
            located = _locate_quote(dossier_text, text, publish_quote=had_inner_line_break)
            if not _safe_text(text, MAX_EVIDENCE_CHARS, located_quote=located is not None):
                if located is not None:
                    continue
                return _refusal()
            if located is not None:
                immutable_evidence.append(located)
        if not immutable_evidence:
            return _refusal()

        immutable_criteria = []
        immutable_notes = ()
        if criteria:
            allowed_ids = {item["id"] for item in criteria}
            criterion_items, notes = parsed["criteria"], parsed["notes"]
            if type(criterion_items) is not list or type(notes) is not dict or set(notes) != _NOTE_KEYS:
                return _refusal()
            note_groups = []
            for name in ("strengths", "gaps", "verify"):
                values = notes[name]
                if type(values) is not list or len(values) > 4 or any(
                        not _safe_text(value, MAX_NOTE_CHARS) for value in values):
                    return _refusal()
                note_groups.append(tuple(values))
            for item in criterion_items:
                if (type(item) is not dict or not {"id", "rating"} <= set(item)
                        or set(item) - _CRITERION_KEYS):
                    return _refusal()
                identifier, rating = item["id"], item["rating"]
                if type(identifier) is not str or rating not in _RATINGS:
                    return _refusal()
                evidence_item = item.get("evidence")
                located = None
                if "evidence" in item:
                    if type(evidence_item) is not dict or set(evidence_item) != _EVIDENCE_KEYS:
                        return _refusal()
                    text = evidence_item["text"]
                    if (type(text) is not str or len(text) > MAX_EVIDENCE_CHARS
                            or (not text and rating != "unknown")):
                        return _refusal()
                    without_line_break = text.replace("\r\n", "").replace("\n", "")
                    had_inner_line_break = (
                        _normalize_quote(text) != _normalize_quote(without_line_break))
                    text = _normalize_quote(text)
                    located = _locate_quote(dossier_text, text,
                        publish_quote=had_inner_line_break) if text else None
                    if not _safe_text(text, MAX_EVIDENCE_CHARS, allow_empty=rating == "unknown",
                            located_quote=located is not None):
                        if located is None:
                            return _refusal()
                        located = None
                if identifier not in allowed_ids:
                    continue
                if rating == "unknown" or located is None:
                    rating, text, start, end = "unknown", "", 0, 0
                else:
                    text, start, end = located
                immutable_criteria.append((identifier, rating, text, start, end))
            immutable_notes = tuple(note_groups)

        return OutputPolicyResult(
            True,
            ADVISORY_LABEL,
            summary,
            tuple(immutable_evidence),
            float(confidence),
            uncertainty,
            str(ADVISORY_LABEL),
            str(BIAS_WARNING),
            tuple(immutable_criteria),
            immutable_notes,
        )
    except Exception:
        return _refusal()


def validate_client_output(client_call: Callable[[], str], dossier_text: str = "") -> OutputPolicyResult:
    """Invoke an injected client once and validate its returned string without retry."""
    try:
        output = client_call()
    except Exception:
        return _refusal()
    return validate_model_output(output, dossier_text=dossier_text)
