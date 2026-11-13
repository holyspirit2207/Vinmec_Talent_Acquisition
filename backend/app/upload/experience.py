"""Bounded, deterministic parsing of explicitly listed experience ranges."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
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


def _fold(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn").replace("đ", "d")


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
