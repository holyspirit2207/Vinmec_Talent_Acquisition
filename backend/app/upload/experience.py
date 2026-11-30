"""Bounded, deterministic parsing of explicitly listed experience ranges."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from collections import OrderedDict
from hashlib import sha256
import re
import unicodedata


MAX_TEXT_LENGTH = 4096
TOLERANCE_MONTHS = 6
_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7,
    "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}
_MONTH_WORD = "(?:" + "|".join(_MONTHS) + ")"
_MONTH_DATE = rf"(?:{_MONTH_WORD}\s+\d{{4}}|\d{{1,2}}/\d{{4}}|thang\s+\d{{1,2}}/\d{{4}})"
_OPEN = r"(?:nay|hien\s+tai|now|present)"
_RANGE = re.compile(
    rf"\s*(?P<start>{_MONTH_DATE}|\d{{4}})\s*(?:-|–|den|to)\s*"
    rf"(?P<end>{_MONTH_DATE}|\d{{4}}|{_OPEN})\s*"
)
_STATED = re.compile(r"\s*(?P<years>\d{1,2}(?:\.\d+)?)\s*(?:nam)?\s*")


@dataclass(frozen=True, slots=True)
class ExperienceRange:
    start: str
    end: str | None


@dataclass(frozen=True, slots=True)
class ExperienceResult:
    ranges: tuple[ExperienceRange, ...]
    total_months: int | None
    flags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ExperienceComparison:
    stated_years: float | str | None
    statuses: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ActualExperience:
    """A cautious, display-only reading of date ranges embedded in free text."""
    total_months: int | None
    verdict: str
    periods: tuple[ExperienceRange, ...]


_FREE_MONTH = (r"(?:\d{1,2}[/.]\d{4}|\d{1,2}/\d{1,2}/\d{4}|t\s*\d{1,2}[/.]\d{4}|"
    rf"(?:thang|tháng)\s+\d{{1,2}}[/.]\d{{4}}|{_MONTH_WORD}\s+\d{{4}})")
_FREE_OPEN = r"(?:nay|hien\s+tai|hiện\s+tại|hien\s+nay|hiện\s+nay|now|present)"
_FREE_TO = r"(?:-|–|—|den|đến|to)"
_SHORT_DATE = r"(?:t\s*\d{1,2}[-/.]['’]?\d{2}|\d{1,2}[-/.]['’]?\d{2})"
_NUMERIC_DATE = re.compile(r"\d{1,2}/\d{1,2}/\d{4}|t\s*\d{1,2}[/.]\d{4}|\d{1,2}[/.]\d{4}|"
    rf"{_SHORT_DATE}|\b(?:19|20)\d{{2}}\b")
_DIGITS = re.compile(r"\d+")
_WORD_DATE = re.compile(rf"(?:t\s*\d{{1,2}}[/.]\d{{4}}|(?:thang|tháng)\s+\d{{1,2}}[/.]\d{{4}}|"
    rf"{_MONTH_WORD}\s+\d{{4}})")
_WORD_DATE_MARKERS = ("thang", "tháng", "jan", "feb", "mar", "apr", "may", "jun",
    "jul", "aug", "sep", "oct", "nov", "dec")
_RANGE_GAP = re.compile(rf"\s*{_FREE_TO}\s*")
_OPEN_GAP = re.compile(rf"\s*{_FREE_TO}\s*(?:{_FREE_OPEN})\b")
_HAS_DIGIT = re.compile(r"[0-9]")
_SHORT_YEAR = r"['’]?\d{2}"
_SHORT_YEAR_TOKEN = rf"(?:{_SHORT_YEAR}\b|(?:nam|năm)\s+{_SHORT_YEAR}\b)"
_SHORT_YEAR_RANGE = re.compile(rf"(?<!\d){_SHORT_YEAR_TOKEN}\s*{_FREE_TO}\s*{_SHORT_YEAR_TOKEN}")
_SHORT_YEAR_HINT = re.compile(r"['’]|\b(?:nam|năm)\b")
_COMBINING = re.compile(r"[\u0300-\u036f\u1ab0-\u1aff\u1dc0-\u1dff\u20d0-\u20ff\ufe20-\ufe2f]+")
_EXCLUDED_CONTEXT = re.compile(r"\b(?:hoc|học|dao tao|đào tạo|thuc tap|thực tập|thuc hanh|"
    r"thực hành|sinh vien|sinh viên|tot nghiep|tốt nghiệp|nien khoa|niên khóa|cchn|study|"
    r"training|internship|intern|practice|practicum|certificate|chung chi|chứng chỉ)\b")
_ACTUAL_CACHE: OrderedDict[tuple[bytes, str, str], ActualExperience] = OrderedDict()
_ACTUAL_CACHE_SIZE = 20_000


def _fold(value: str) -> str:
    return _COMBINING.sub("", unicodedata.normalize("NFD", value).casefold()).replace("đ", "d")


def _actual_fold(value: str) -> str:
    return _fold(value) if not unicodedata.is_normalized("NFC", value) else value.casefold()


def _month(value: str, today: date, *, end: bool) -> tuple[int, int, bool] | None:
    value = value.strip()
    if re.fullmatch(_OPEN, value):
        return today.year, today.month, False
    if value.isdigit():
        year = int(value)
        resolved = year, 12 if end else 1, True
        return resolved if 1950 <= year and resolved[:2] <= (today.year, today.month) else None
    if value.startswith("thang "):
        value = value[6:]
    if "/" in value:
        month_text, year_text = value.split("/", 1)
        month, year = int(month_text), int(year_text)
    else:
        month_text, year_text = value.split()
        month, year = _MONTHS[month_text], int(year_text)
    return (year, month, False) if (1 <= month <= 12 and 1950 <= year
        and (year, month) <= (today.year, today.month)) else None


def _label(value: tuple[int, int, bool]) -> str:
    return f"{value[0]:04d}-{value[1]:02d}"


def parse_experience(text: str, today: date) -> ExperienceResult:
    """Parse a capped list of ranges; incomplete input fails closed."""
    if not isinstance(text, str) or not isinstance(today, date):
        return ExperienceResult((), None, ("unparsed_segments",))
    if len(text) > MAX_TEXT_LENGTH:
        return ExperienceResult((), None, ("input_truncated", "unparsed_segments"))
    normalized = _fold(text)
    segments = [part.strip() for part in re.split(r"[;\n,]", normalized) if part.strip()]
    if not segments:
        return ExperienceResult((), None, ("unparsed_segments",))

    ranges: list[tuple[int, int, str, str | None]] = []
    flags: set[str] = set()
    invalid = False
    for segment in segments:
        match = _RANGE.fullmatch(segment)
        if match is None:
            invalid = True
            continue
        start = _month(match["start"], today, end=False)
        end_open = re.fullmatch(_OPEN, match["end"]) is not None
        finish = _month(match["end"], today, end=True)
        if start is None or finish is None:
            invalid = True
            continue
        if start[2] or finish[2]:
            flags.add("year_only")
        start_index = start[0] * 12 + start[1] - 1
        end_index = finish[0] * 12 + finish[1] - 1
        if end_index < start_index:
            flags.add("end_before_start")
            continue
        ranges.append((start_index, end_index, _label(start), None if end_open else _label(finish)))
    if invalid:
        flags.add("unparsed_segments")
        return ExperienceResult(tuple(ExperienceRange(item[2], item[3]) for item in ranges),
            None, tuple(sorted(flags)))
    if not ranges:
        if not flags:
            flags.add("unparsed_segments")
        return ExperienceResult((), None, tuple(sorted(flags)))

    ordered = sorted((start, end) for start, end, _start_text, _end_text in ranges)
    merged: list[list[int]] = []
    for start, end in ordered:
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    total = sum(end - start + 1 for start, end in merged)
    return ExperienceResult(tuple(ExperienceRange(item[2], item[3]) for item in ranges),
        total, tuple(sorted(flags)))


def compare_experience(result: ExperienceResult, stated: object,
        minimum_years: int | None) -> ExperienceComparison:
    """Compare months using an inclusive six-month tolerance."""
    folded = " ".join(_fold(str(stated)).split()) if stated is not None else ""
    band: str | None = None
    stated_years: float | str | None = None

    if stated is None or folded in {"", "none"}:
        stated_years = None
    elif folded == "duoi 1 nam":
        band = "under_1"
        stated_years = "Dưới 1 năm"
    elif folded == "tren 20 nam":
        band = "over_20"
        stated_years = "Trên 20 năm"
    elif folded == "chua co kinh nghiem":
        stated_years = 0.0
    else:
        clean = folded.replace(",", ".")
        match = _STATED.fullmatch(clean)
        stated_years = float(match["years"]) if match else None

    statuses: list[str] = []
    if stated_years is None:
        statuses.append("no_stated")
    elif result.total_months is not None:
        if band == "under_1":
            statuses.append("matches" if result.total_months < 12 + TOLERANCE_MONTHS else "differs_over")
        elif band == "over_20":
            statuses.append("matches" if result.total_months >= 240 - TOLERANCE_MONTHS else "differs_under")
        else:
            delta = result.total_months - stated_years * 12
            statuses.append("matches" if abs(delta) <= TOLERANCE_MONTHS else
                "differs_over" if delta > 0 else "differs_under")

    if minimum_years is not None:
        if band == "under_1":
            min_months = 0
        elif band == "over_20":
            min_months = 20 * 12
        else:
            min_months = result.total_months
        if min_months is not None:
            statuses.append("meets_minimum" if min_months + TOLERANCE_MONTHS >= minimum_years * 12
                else "below_minimum")
    return ExperienceComparison(stated_years, tuple(statuses))


def _free_month(value: str, reference: date) -> tuple[int, int] | None:
    value = value.strip()
    if re.fullmatch(_FREE_OPEN, value):
        return reference.year, reference.month
    if value.startswith("t") and not value.startswith(("thang ", "tháng ")):
        value = value[1:].strip()
    if value.startswith(("thang ", "tháng ")):
        value = value[6:]
    parts = re.split(r"[/.]", value)
    try:
        if len(parts) == 3:
            day, month, year = map(int, parts)
            date(year, month, day)
        elif len(parts) == 2 and parts[0].isdigit():
            month, year = map(int, parts)
        else:
            month_text, year_text = value.split()
            month, year = _MONTHS[month_text], int(year_text)
    except (KeyError, TypeError, ValueError):
        return None
    if not (1 <= month <= 12 and 1950 <= year <= reference.year
            and (year, month) <= (reference.year, reference.month)):
        return None
    return year, month


def _actual_stated(value: object) -> float | str | None:
    comparison = compare_experience(ExperienceResult((), 0, ()), value, None)
    return comparison.stated_years


def _read_actual(text: str, reference_iso: str, stated_text: str) -> ActualExperience:
    try:
        reference = date.fromisoformat(reference_iso)
    except ValueError:
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    if len(text) > MAX_TEXT_LENGTH:
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    normalized = _actual_fold(text)
    ranges: list[tuple[int, int, ExperienceRange]] = []
    saw_date = False
    for sentence in normalized.replace(";", "\n").splitlines():
        if not sentence.strip():
            continue
        tokens = []
        covered = 0
        for digits in _DIGITS.finditer(sentence):
            start = digits.start() - 1 if digits.start() and sentence[digits.start() - 1] == "t" \
                else digits.start()
            if start < covered:
                continue
            token = _NUMERIC_DATE.match(sentence, start)
            if token is not None:
                tokens.append(token)
                covered = token.end()
        if not tokens and any(marker in sentence for marker in _WORD_DATE_MARKERS):
            words = list(_WORD_DATE.finditer(sentence))
            tokens = [token for token in tokens if not any(word.start() <= token.start()
                and token.end() <= word.end() for word in words)]
            tokens.extend(words)
            tokens.sort(key=lambda token: token.start())
        if tokens and _EXCLUDED_CONTEXT.search(sentence):
            return ActualExperience(None, "Không đủ mốc thời gian", ())
        if ("'" in sentence or "’" in sentence or "nam" in sentence or "năm" in sentence) \
                and _SHORT_YEAR_RANGE.search(sentence):
            return ActualExperience(None, "Không đủ mốc thời gian", ())
        index = 0
        while index < len(tokens):
            token = tokens[index]
            start = _free_month(token.group(), reference)
            if start is None:
                return ActualExperience(None, "Không đủ mốc thời gian", ())
            gap = sentence[token.end():tokens[index + 1].start()] if index + 1 < len(tokens) \
                else sentence[token.end():]
            if _OPEN_GAP.match(gap):
                finish = reference.year, reference.month
                end_open = True
            elif index + 1 < len(tokens) and _RANGE_GAP.fullmatch(gap):
                finish = _free_month(tokens[index + 1].group(), reference)
                if finish is None:
                    return ActualExperience(None, "Không đủ mốc thời gian", ())
                end_open = False
                index += 1
            else:
                return ActualExperience(None, "Không đủ mốc thời gian", ())
            saw_date = True
            start_index = start[0] * 12 + start[1] - 1
            end_index = finish[0] * 12 + finish[1] - 1
            if end_index < start_index:
                return ActualExperience(None, "Không đủ mốc thời gian", ())
            ranges.append((start_index, end_index, ExperienceRange(
                f"{start[0]:04d}-{start[1]:02d}",
                None if end_open else f"{finish[0]:04d}-{finish[1]:02d}")))
            index += 1
    if not saw_date:
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    ordered = sorted(ranges, key=lambda item: item[:2])
    merged: list[list[int]] = []
    for start, finish, _period in ordered:
        if merged and start <= merged[-1][1] + 1:
            merged[-1][1] = max(merged[-1][1], finish)
        else:
            merged.append([start, finish])
    total = sum(finish - start + 1 for start, finish in merged)
    stated = _actual_stated(stated_text or None)
    if stated is None:
        verdict = "Chưa khai số năm"
    elif stated == "Dưới 1 năm":
        verdict = "Khớp" if total <= 24 else "Dài hơn số năm khai"
    elif stated == "Trên 20 năm":
        verdict = "Khớp" if total >= 228 else "Ngắn hơn số năm khai"
    else:
        delta = total - stated * 12
        verdict = "Khớp" if abs(delta) <= 12 else (
            "Dài hơn số năm khai" if delta > 0 else "Ngắn hơn số năm khai")
    return ActualExperience(total, verdict, tuple(ExperienceRange(
        f"{start // 12:04d}-{start % 12 + 1:02d}",
        f"{finish // 12:04d}-{finish % 12 + 1:02d}") for start, finish in merged))


def read_actual_experience(text: object, submission_date: object, stated: object) -> ActualExperience:
    """Read free-text month ranges without changing parsing used by scoring."""
    if not isinstance(text, str) or not isinstance(submission_date, str):
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    if len(text) > MAX_TEXT_LENGTH:
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    if _HAS_DIGIT.search(text) is None:
        return ActualExperience(None, "Không đủ mốc thời gian", ())
    stated_text = stated if isinstance(stated, str) else "" if stated is None else str(stated)
    key = (sha256(text.encode("utf-8")).digest(), submission_date, stated_text)
    cached = _ACTUAL_CACHE.get(key)
    if cached is not None:
        _ACTUAL_CACHE.move_to_end(key)
        return cached
    result = _read_actual(text, submission_date, stated_text)
    _ACTUAL_CACHE[key] = result
    if len(_ACTUAL_CACHE) > _ACTUAL_CACHE_SIZE:
        _ACTUAL_CACHE.popitem(last=False)
    return result
