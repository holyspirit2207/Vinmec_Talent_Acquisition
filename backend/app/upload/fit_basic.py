"""Pure calculation of basic role-requirement fit from approved candidate fields."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from typing import Mapping
import unicodedata

from .completeness import EDUCATION_LEVELS, type_documents
from .experience import ExperienceResult, compare_experience, parse_experience


DOCUMENT_LABELS = {
    "cv": "CV",
    "degree": "Bằng tốt nghiệp",
    "practising_certificate": "Chứng chỉ hành nghề",
    "health_certificate": "Giấy khám sức khỏe",
    "recommendation_letter": "Thư giới thiệu",
}
EDUCATION_LABELS = dict(zip(EDUCATION_LEVELS,
    ("THPT", "Trung cấp", "Cao đẳng", "Đại học", "Thạc sĩ", "Tiến sĩ")))


@dataclass(frozen=True, slots=True)
class FitCriterion:
    id: str
    label: str
    status: str
    reason: str


@dataclass(frozen=True, slots=True)
class FitResult:
    percent: int | None
    met: int
    known: int
    unknown: int
    reason: str | None
    criteria: tuple[FitCriterion, ...]


def _fold(value: object) -> str:
    return " ".join("".join(char for char in unicodedata.normalize("NFD", str(value)).casefold()
        if unicodedata.category(char) != "Mn").replace("đ", "d").split())


def _education(value: object) -> str | None:
    text = _fold(value)
    keywords = (
        ("doctorate", ("tien si", "doctorate", "phd")),
        ("master", ("thac si", "sau dai hoc", "master")),
        ("bachelor", ("dai hoc", "cu nhan", "bachelor")),
        ("college", ("cao dang", "college")),
        ("vocational", ("trung cap", "vocational")),
        ("high_school", ("thpt", "trung hoc pho thong", "high school")),
    )
    return next((level for level, words in keywords if any(word in text for word in words)), None)


def _experience(record: Mapping, minimum: int) -> FitCriterion:
    submitted = record.get("submitted_date")
    try:
        reference = date.fromisoformat(submitted) if isinstance(submitted, str) else None
    except ValueError:
        reference = None
    result = parse_experience(str(record.get("experience_summary") or ""), reference) \
        if reference else ExperienceResult((), None, ("unparsed_segments",))
    comparison = compare_experience(result, record.get("experience_years"), minimum)
    stated = comparison.stated_years
    years = result.total_months / 12 if result.total_months is not None else (
        stated if isinstance(stated, float) else 20.0 if stated == "Trên 20 năm" else
        0.0 if stated == "Dưới 1 năm" else None)
    if years is None:
        return FitCriterion("experience", "Kinh nghiệm", "unknown", "Chưa đủ dữ liệu kinh nghiệm")
    status = "met" if years >= minimum else "not_met"
    reason = f"{years:g} năm, yêu cầu từ {minimum} năm"
    return FitCriterion("experience", "Kinh nghiệm", status, reason)


def _licence(value: object) -> FitCriterion:
    folded = _fold(value) if not isinstance(value, bool) else ""
    if value is True or folded == "toi da co cchn":
        return FitCriterion("practising_licence", "Điều kiện hành nghề", "met", "Đã có CCHN")
    if value is False or folded == "toi dang lam cchn":
        return FitCriterion("practising_licence", "Điều kiện hành nghề", "not_met", "Đang làm CCHN")
    return FitCriterion("practising_licence", "Điều kiện hành nghề", "unknown", "Chưa có thông tin CCHN")


def calculate_fit(record: Mapping, rule: Mapping | None,
        filenames: list[str] | tuple[str, ...]) -> FitResult:
    """Return deterministic fit without using protected traits or mutating inputs."""
    if rule is None:
        return FitResult(None, 0, 0, 0, "Chưa có tiêu chí cho vị trí này", ())

    criteria: list[FitCriterion] = []
    minimum = rule.get("min_experience_years")
    if minimum is not None:
        criteria.append(_experience(record, minimum))

    required_education = rule.get("min_education")
    if required_education is not None:
        actual = _education(record.get("highest_degree", ""))
        if actual is None:
            criteria.append(FitCriterion("education", "Trình độ", "unknown",
                "Chưa xác định được trình độ"))
        else:
            met = EDUCATION_LEVELS.index(actual) >= EDUCATION_LEVELS.index(required_education)
            criteria.append(FitCriterion("education", "Trình độ", "met" if met else "not_met",
                f"{EDUCATION_LABELS[actual]}, yêu cầu từ {EDUCATION_LABELS[required_education]}"))

    required = tuple(rule.get("required", ()))
    if "practising_certificate" in required:
        criteria.append(_licence(record.get("practising_certificate")))
    typed = type_documents(list(filenames))
    for kind in required:
        present = bool(typed.get(kind))
        criteria.append(FitCriterion(f"document_{kind}", DOCUMENT_LABELS[kind],
            "met" if present else "not_met", "Đã nộp" if present else "Chưa nộp"))

    met = sum(item.status == "met" for item in criteria)
    known = sum(item.status != "unknown" for item in criteria)
    unknown = len(criteria) - known
    percent = round(100 * met / known) if known else None
    reason = None if percent is not None else (
        "Chưa có tiêu chí cho vị trí này" if not criteria else "Chưa đủ dữ liệu")
    return FitResult(percent, met, known, unknown, reason, tuple(criteria))
