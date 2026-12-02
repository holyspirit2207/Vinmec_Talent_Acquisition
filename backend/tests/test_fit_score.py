"""Weighted, code-only fit score: hand-worked numbers, levels, coverage and protected traits."""

import json

import pytest

from app.upload.completeness import CompletenessConfigError, load_rules, validate_rules
from app.upload.fit_basic import LEVELS, calculate_fit, licence_state

LICENCE = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"


def crit(identifier, weight, kind, **params):
    return {"id": identifier, "label": identifier.title(), "description": "", "weight": weight,
        "kind": kind, **params}


def rule_of(criteria, required=(), years=None, education=None):
    rules = validate_rules({"blocks": {}, "aliases": {}, "positions": {"P": {
        "required": list(required), "optional": [], "min_experience_years": years,
        "min_education": education, "fit_criteria": criteria}}})
    return rules["positions"]["P"]


NURSE = rule_of([crit("experience", 45, "experience_years", target_years=3),
    crit("education", 25, "education", target_level="bachelor"),
    crit("major", 20, "major_keywords", keywords=["điều dưỡng", "hộ sinh"]),
    crit("licence", 10, "licence")], required=["cv"], education="vocational")


def record(**values):
    return {"submitted_date": "2025-11-01", "experience_summary": "", "experience_years": None,
        "highest_degree": "", "practising_certificate": None, "major": "", "form_answers": {},
        **values}


def test_hand_worked_nurse_score():
    # 2/3 years ×45 = 30; Cao đẳng is one level under Đại học → 0.5×25 = 12.5;
    # major matches ×20 = 20; licence in progress 0.5×10 = 5. Total 67.5 → 68, Trung bình.
    result = calculate_fit(record(experience_years=2, highest_degree="Cao đẳng",
        major="Điều dưỡng đa khoa", form_answers={LICENCE: "Tôi đang làm CCHN"}), NURSE, ["CV.pdf"])
    assert (result.percent, result.coverage, result.level) == (68, 100, "trung_binh")
    credits = {item.id: item.credit for item in result.criteria if item.group == "bonus"}
    assert credits == {"experience": pytest.approx(2 / 3, abs=1e-4), "education": 0.5,
        "major": 1.0, "licence": 0.5}


def test_hand_worked_high_and_low():
    high = calculate_fit(record(experience_years=5, highest_degree="Đại học", major="Hộ sinh",
        form_answers={LICENCE: "Tôi đã có CCHN"}), NURSE, ["CV.pdf"])
    # 45 + 25 + 20 + 10 = 100.
    assert (high.percent, high.level) == (100, "cao")
    low = calculate_fit(record(experience_years="Dưới 1 năm", highest_degree="Trung cấp",
        major="Kế toán", form_answers={LICENCE: "Tôi chưa có CCHN"}), NURSE, ["CV.pdf"])
    # 0.5/3 ×45 = 7.5; two levels under → 0; no keyword → 0; no licence → 0. 7.5 → 8.
    assert (low.percent, low.level) == (8, "thap")


def test_missing_file_is_cần_bổ_sung_never_chưa_đạt():
    result = calculate_fit(record(experience_years=5, highest_degree="Đại học", major="Hộ sinh",
        form_answers={LICENCE: "Tôi đã có CCHN"}), NURSE, [])
    assert result.level == "cao" and result.percent == 100 and result.docs_missing
    cv = next(item for item in result.criteria if item.id == "document_cv")
    assert (cv.group, cv.status) == ("docs", "not_met")


def test_failed_form_answer_is_the_only_way_to_chưa_đạt():
    result = calculate_fit(record(experience_years=5, highest_degree="THPT", major="Hộ sinh",
        form_answers={LICENCE: "Tôi đã có CCHN"}), NURSE, ["CV.pdf"])
    assert result.level == "chua_dat" and not result.docs_missing


def test_session_without_files_marks_file_checks_unknown():
    result = calculate_fit(record(experience_years=5, highest_degree="Đại học", major="Hộ sinh",
        form_answers={LICENCE: "Tôi đã có CCHN"}), NURSE, [], documents_known=False)
    assert result.level == "cao" and not result.docs_missing
    assert next(item for item in result.criteria if item.id == "document_cv").status == "unknown"


def test_low_coverage_gives_no_score():
    # Only licence (10) and major (20) unknown → 70% known: still scored.
    partial = calculate_fit(record(experience_years=3, highest_degree="Đại học"), NURSE, ["CV.pdf"])
    assert (partial.coverage, partial.percent, partial.level) == (70, 100, "cao")
    # Only education known (25 of 100) → below 60%: no score.
    thin = calculate_fit(record(highest_degree="Đại học"), NURSE, ["CV.pdf"])
    assert (thin.coverage, thin.percent, thin.level) == (25, None, "thieu_du_lieu")
    assert thin.reason == "Chưa đủ dữ liệu (mới biết 25% trọng số)"


def test_licence_not_required_is_not_applicable_and_leaves_the_denominator():
    answers = {LICENCE: "Vị trí của tôi không yêu cầu CCHN"}
    assert licence_state(record(form_answers=answers)) == "khong_yeu_cau"
    result = calculate_fit(record(experience_years=3, highest_degree="Đại học",
        major="Điều dưỡng", form_answers=answers), NURSE, ["CV.pdf"])
    licence = next(item for item in result.criteria if item.id == "licence")
    assert (licence.status, licence.credit) == ("not_applicable", None)
    assert (result.coverage, result.percent) == (100, 100)
    must = rule_of([crit("experience", 100, "experience_years", target_years=1)],
        required=["practising_certificate"])
    checked = calculate_fit(record(experience_years=1, form_answers=answers), must, [])
    assert {item.id: item.status for item in checked.criteria if item.group in ("must", "docs")} == {
        "practising_licence": "not_applicable", "document_practising_certificate": "not_applicable"}
    assert checked.level == "cao"


@pytest.mark.parametrize("trait", [
    {"gender": "Nữ"}, {"gender": "Nam"}, {"area": "Hà Nội", "distance_km": 3},
    {"distance_km": 900}, {"form_answers": {LICENCE: "Tôi đã có CCHN",
        "Giới tính:": "Nữ", "Ngày tháng năm sinh:": "01/01/1960", "Địa chỉ hiện tại:": "xa"}},
])
def test_protected_traits_never_change_score_or_level(trait):
    base = record(experience_years=2, highest_degree="Đại học", major="Điều dưỡng",
        form_answers={LICENCE: "Tôi đã có CCHN"})
    changed = {**base, **trait}
    if "form_answers" not in trait:
        changed["form_answers"] = base["form_answers"]
    assert calculate_fit(changed, NURSE, ["CV.pdf"]) == calculate_fit(base, NURSE, ["CV.pdf"])


def test_identical_applicants_score_identically_and_inputs_are_not_mutated():
    first = record(experience_years=4, highest_degree="Thạc sĩ", major="Hộ sinh")
    snapshot = json.dumps(first, sort_keys=True)
    assert calculate_fit(first, NURSE, ["CV.pdf"]) == calculate_fit(dict(first), NURSE, ["CV.pdf"])
    assert json.dumps(first, sort_keys=True) == snapshot


def test_levels_are_exhaustive_for_a_grid_of_inputs():
    seen = set()
    for years in (None, 0, "Dưới 1 năm", 1, 3, 10):
        for degree in ("", "THPT", "Trung cấp", "Cao đẳng", "Đại học"):
            for files in ([], ["CV.pdf"]):
                result = calculate_fit(record(experience_years=years, highest_degree=degree,
                    major="Điều dưỡng"), NURSE, files)
                assert result.level in LEVELS
                assert result.percent is None or 0 <= result.percent <= 100
                assert 0 <= result.coverage <= 100
                assert (result.level == "chua_dat") == any(item.status == "not_met"
                    for item in result.criteria if item.group == "must")
                seen.add(result.level)
    assert seen == set(LEVELS)


def test_ai_criteria_stay_out_of_the_code_score():
    mixed = rule_of([crit("experience", 60, "experience_years", target_years=2),
        {"id": "cv_consistency", "label": "CV nhất quán", "description": "", "weight": 40}])
    result = calculate_fit(record(experience_years=1), mixed, [])
    assert [item.id for item in result.criteria] == ["experience"]
    assert (result.percent, result.coverage) == (50, 100)


@pytest.mark.parametrize("bad", [
    crit("experience", 100, "experience_years", target_years=0),
    crit("experience", 100, "experience_years", target_years="3"),
    crit("education", 100, "education", target_level="phd"),
    crit("major", 100, "major_keywords", keywords=[]),
    crit("major", 100, "major_keywords", keywords=["ảnh chân dung"]),
    crit("doc", 100, "document", document="photo"),
    crit("licence", 100, "licence", extra=1),
    crit("x", 100, "age"),
    {"id": "x", "label": "X", "description": "", "weight": 100, "kind": ["ai"]},
])
def test_invalid_kinds_and_params_are_refused(bad):
    with pytest.raises(CompletenessConfigError):
        rule_of([bad])


def test_shipped_defaults_are_code_scored_and_marked_pending(tmp_path):
    rules = load_rules(tmp_path)
    for name in ("Chuyên môn", "Hỗ trợ", "Bác sĩ", "Điều dưỡng/KTV/Hộ sinh", "Dược sĩ",
            "Trợ giúp chăm sóc/Hộ lý"):
        assert all(item.get("kind", "ai") != "ai" for item in rules["blocks"][name]["fit_criteria"])
        assert name in rules["pending_blocks"]
