"""Pure, code-only fit score: must-have checks plus weighted bonus criteria per position.

Inputs are only approved form answers (experience, degree, major, licence answer) and the
names of submitted documents. Protected traits (age, gender, photo, address, distance,
religion, marital status, health answers) are never read here.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from functools import lru_cache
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
LICENCE_HEADER = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"
MIN_COVERAGE = 60
HIGH, MEDIUM = 75, 50
LEVELS = ("cao", "trung_binh", "thap", "thieu_du_lieu", "chua_dat")
LEVEL_LABELS = {"cao": "Phù hợp cao", "trung_binh": "Phù hợp trung bình", "thap": "Phù hợp thấp",
    "thieu_du_lieu": "Chưa đủ dữ liệu", "chua_dat": "Chưa đạt điều kiện bắt buộc"}


@dataclass(frozen=True, slots=True)
class FitCriterion:
    id: str
    label: str
    status: str  # met | partly | not_met | unknown | not_applicable
    reason: str
    group: str = "must"  # must (form answers) | docs (uploaded files, never decide the level) | bonus
    weight: int | None = None
    credit: float | None = None


@dataclass(frozen=True, slots=True)
class FitResult:
    percent: int | None
    met: int
    known: int
    unknown: int
    reason: str | None
    criteria: tuple[FitCriterion, ...]
    level: str = "thieu_du_lieu"
    coverage: int = 0
    code_weight: int = 0  # share of the position's weight that code scores; the rest is AI-rated
    docs_missing: bool = False  # a required file is missing: "Cần bổ sung hồ sơ", never "Chưa đạt"


@lru_cache(maxsize=65536)
def _fold_text(value: str) -> str:
    return " ".join("".join(char for char in unicodedata.normalize("NFD", str(value)).casefold()
        if unicodedata.category(char) != "Mn").replace("đ", "d").split())


def _fold(value: object) -> str:
    return _fold_text(str(value))


def _education(value: object) -> str | None:
    text = _fold(value)
    keywords = (
        ("doctorate", ("tien si", "chuyen khoa 2", "doctorate", "phd")),
        ("master", ("thac si", "sau dai hoc", "chuyen khoa 1", "noi tru", "master")),
        ("bachelor", ("dai hoc", "cu nhan", "bachelor")),
        ("college", ("cao dang", "college")),
        ("vocational", ("trung cap", "vocational")),
        ("high_school", ("thpt", "trung hoc pho thong", "high school")),
    )
    return next((level for level, words in keywords if any(word in text for word in words)), None)


_YEARS_CACHE: dict[tuple, float | None] = {}


def experience_years(record: Mapping) -> float | None:
    """Years from dated summary ranges when they parse, else the stated answer."""
    summary = str(record.get("experience_summary") or "")
    key = (summary, record.get("submitted_date"), str(record.get("experience_years")))
    if key in _YEARS_CACHE:
        return _YEARS_CACHE[key]
    try:
        submitted = record.get("submitted_date")
        reference = date.fromisoformat(submitted) if isinstance(submitted, str) else None
    except ValueError:
        reference = None
    # Summaries with no digit cannot hold a date range: skip the slow parser for them.
    result = parse_experience(summary, reference) if reference and any(c.isdigit() for c in summary) \
        else ExperienceResult((), None, ("unparsed_segments",))
    stated = compare_experience(result, record.get("experience_years"), None).stated_years
    years = result.total_months / 12 if result.total_months is not None else (
        stated if isinstance(stated, float) else 20.0 if stated == "Trên 20 năm" else
        0.5 if stated == "Dưới 1 năm" else None)
    if len(_YEARS_CACHE) > 200_000:  # shortcut: whole-cache reset, fine for one app process
        _YEARS_CACHE.clear()
    _YEARS_CACHE[key] = years
    return years


def licence_state(record: Mapping) -> str | None:
    """co | dang_lam | chua | khong_yeu_cau | None, from the form answer first."""
    answers = record.get("form_answers")
    raw = answers.get(LICENCE_HEADER, "") if isinstance(answers, Mapping) else ""
    value = record.get("practising_certificate")
    folded = _fold(raw or (value if isinstance(value, str) else ""))
    if "khong yeu cau" in folded:
        return "khong_yeu_cau"
    if "dang lam" in folded:
        return "dang_lam"
    if "da co" in folded:
        return "co"
    if "chua co" in folded:
        return "chua"
    return {True: "co", False: "chua"}.get(value) if isinstance(value, bool) else None


def _years_text(years: float) -> str:
    return "dưới 1 năm" if years < 1 else f"{years:g} năm"


def _must_experience(years: float | None, minimum: int) -> FitCriterion:
    if years is None:
        return FitCriterion("experience", "Kinh nghiệm", "unknown", "Chưa đủ dữ liệu kinh nghiệm")
    status = "met" if years >= minimum else "not_met"
    return FitCriterion("experience", "Kinh nghiệm", status,
        f"{_years_text(years)}, yêu cầu từ {minimum} năm")


def _must_licence(state: str | None) -> FitCriterion:
    label = "CCHN (khai)"
    if state == "co":
        return FitCriterion("practising_licence", label, "met", "Đã có CCHN")
    if state == "dang_lam":
        return FitCriterion("practising_licence", label, "not_met", "Đang làm CCHN")
    if state == "chua":
        return FitCriterion("practising_licence", label, "not_met", "Chưa có CCHN")
    if state == "khong_yeu_cau":
        return FitCriterion("practising_licence", label, "not_applicable",
            "Ứng viên khai vị trí không yêu cầu CCHN")
    return FitCriterion("practising_licence", label, "unknown", "Chưa có thông tin CCHN")


def _bonus(item: Mapping, record: Mapping, typed: Mapping, years: float | None,
        documents_known: bool = True) -> FitCriterion:
    """Credit in [0, 1] for one code-computable criterion, or unknown / not applicable."""
    kind, weight = item.get("kind"), item["weight"]

    def result(credit: float | None, reason: str, status: str | None = None) -> FitCriterion:
        if status is None:
            status = "unknown" if credit is None else (
                "met" if credit >= 1 else "not_met" if credit <= 0 else "partly")
        return FitCriterion(item["id"], item["label"], status, reason, "bonus", weight,
            None if status in ("unknown", "not_applicable") else round(credit, 4))

    if kind == "experience_years":
        target = item["target_years"]
        if years is None:
            return result(None, "Chưa đủ dữ liệu kinh nghiệm")
        return result(min(years / target, 1.0), f"{_years_text(years)} / mục tiêu {target} năm")
    if kind == "education":
        target = item["target_level"]
        actual = _education(record.get("highest_degree", ""))
        if actual is None:
            return result(None, "Chưa xác định được trình độ")
        gap = EDUCATION_LEVELS.index(actual) - EDUCATION_LEVELS.index(target)
        return result(1.0 if gap >= 0 else 0.5 if gap == -1 else 0.0,
            f"{EDUCATION_LABELS[actual]} / mục tiêu {EDUCATION_LABELS[target]}")
    if kind == "licence":
        state = licence_state(record)
        credit = {"co": 1.0, "dang_lam": 0.5, "chua": 0.0}.get(state)
        if state == "khong_yeu_cau":
            return result(None, "Vị trí không yêu cầu CCHN (ứng viên khai)", "not_applicable")
        return result(credit, {"co": "Đã có CCHN", "dang_lam": "Đang làm CCHN",
            "chua": "Chưa có CCHN"}.get(state, "Chưa có thông tin CCHN"))
    if kind == "major_keywords":
        major = _fold(record.get("major") or "")
        if not major:
            return result(None, "Chưa khai chuyên ngành")
        hit = next((word for word in item["keywords"] if _fold(word) in major), None)
        return result(1.0 if hit else 0.0, f"Chuyên ngành khớp “{hit}”" if hit else
            "Chuyên ngành không khớp từ khóa")
    if kind == "document":
        if not documents_known:
            return result(None, "Chưa tải hồ sơ đính kèm")
        present = bool(typed.get(item["document"]))
        return result(1.0 if present else 0.0, "Đã nộp" if present else "Chưa nộp")
    return result(None, "Tiêu chí AI đánh giá riêng", "not_applicable")


def calculate_fit(record: Mapping, rule: Mapping | None,
        filenames: list[str] | tuple[str, ...], documents_known: bool = True) -> FitResult:
    """Return a deterministic fit without using protected traits or mutating inputs.

    Only form answers (experience, degree, licence answer) can fail a must-have. Uploaded files
    are a separate "docs" group: a missing file marks the applicant "Cần bổ sung hồ sơ" and never
    sets the level. `documents_known` is False when the session has no files at all (Excel only):
    file checks are then unknown instead of missing, so applicants still rank on their answers.
    """
    if rule is None:
        return FitResult(None, 0, 0, 0, "Chưa có tiêu chí cho vị trí này", ())

    typed = type_documents(list(filenames))
    years = experience_years(record) if rule.get("min_experience_years") is not None or any(
        item.get("kind") == "experience_years" for item in rule.get("fit_criteria", ())) else None
    criteria: list[FitCriterion] = []
    minimum = rule.get("min_experience_years")
    if minimum is not None:
        criteria.append(_must_experience(years, minimum))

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
    licence = licence_state(record)
    if "practising_certificate" in required:
        criteria.append(_must_licence(licence))
    for kind in required:
        present = bool(typed.get(kind))
        label = f"{DOCUMENT_LABELS[kind]} (tệp)"
        if kind == "practising_certificate" and licence == "khong_yeu_cau" and not present:
            criteria.append(FitCriterion(f"document_{kind}", label, "not_applicable",
                "Ứng viên khai vị trí không yêu cầu CCHN", "docs"))
        elif not documents_known:
            criteria.append(FitCriterion(f"document_{kind}", label, "unknown",
                "Chưa tải hồ sơ đính kèm", "docs"))
        else:
            criteria.append(FitCriterion(f"document_{kind}", label, "met" if present else "not_met",
                "Đã nộp" if present else "Chưa nộp", "docs"))

    code_items = [item for item in rule.get("fit_criteria", ()) if item.get("kind", "ai") != "ai"]
    bonus = [_bonus(item, record, typed, years, documents_known) for item in code_items]
    criteria.extend(bonus)

    applicable = sum(item.weight for item in bonus if item.status != "not_applicable")
    known_weight = sum(item.weight for item in bonus if item.credit is not None)
    coverage = round(100 * known_weight / applicable) if applicable else 0
    score = round(100 * sum(item.credit * item.weight for item in bonus if item.credit is not None)
        / known_weight) if known_weight and coverage >= MIN_COVERAGE else None

    must = [item for item in criteria if item.group == "must"]
    if any(item.status == "not_met" for item in must):
        level = "chua_dat"
    elif score is None or any(item.status == "unknown" for item in must):
        level = "thieu_du_lieu"
    else:
        level = "cao" if score >= HIGH else "trung_binh" if score >= MEDIUM else "thap"

    met = sum(item.status == "met" for item in criteria)
    known = sum(item.status in ("met", "partly", "not_met") for item in criteria)
    unknown = sum(item.status == "unknown" for item in criteria)
    if not criteria:
        reason = "Chưa có tiêu chí cho vị trí này"
    elif not code_items:
        reason = "Chưa có tiêu chí cộng điểm cho vị trí này"
    elif score is None:
        reason = f"Chưa đủ dữ liệu (mới biết {coverage}% trọng số)"
    else:
        reason = None
    return FitResult(score, met, known, unknown, reason, tuple(criteria), level, coverage,
        sum(item["weight"] for item in code_items),
        any(item.group == "docs" and item.status == "not_met" for item in criteria))
