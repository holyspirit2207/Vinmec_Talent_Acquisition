from types import MappingProxyType

import pytest

from app.upload.fit_basic import calculate_fit


def rule(*, years=None, education=None, required=()):
    return MappingProxyType({"min_experience_years": years, "min_education": education,
        "required": tuple(required), "optional": ()})


def record(**values):
    return {"submitted_date": "2026-11-01", "experience_summary": "",
        "experience_years": None, "highest_degree": "", "practising_certificate": None,
        **values}


def criterion(result, criterion_id):
    return next(item for item in result.criteria if item.id == criterion_id)


def test_known_experience_cases_include_two_years_and_zero_years():
    two = calculate_fit(record(experience_years=2), rule(years=3), [])
    zero = calculate_fit(record(experience_years=0), rule(years=1), [])
    assert criterion(two, "experience").status == "not_met"
    assert criterion(zero, "experience").status == "not_met"


def test_parsed_experience_can_meet_minimum():
    result = calculate_fit(record(experience_years=None,
        experience_summary="Jan 2020 - Dec 2024"), rule(years=3), [])
    assert criterion(result, "experience").status == "met"


@pytest.mark.parametrize(("degree", "minimum", "status"), [
    ("THPT", "vocational", "not_met"),
    ("Cao đẳng", "college", "met"),
    ("Đại học", "college", "met"),
    ("Thạc sĩ", "bachelor", "met"),
    ("Tiến sĩ", "doctorate", "met"),
    ("không rõ", "high_school", "unknown"),
])
def test_education_mapping_is_accent_insensitive_and_ordered(degree, minimum, status):
    result = calculate_fit(record(highest_degree=degree), rule(education=minimum), [])
    assert criterion(result, "education").status == status


def test_licence_in_progress_is_known_not_met_with_fixed_reason():
    result = calculate_fit(record(practising_certificate="Tôi đang làm CCHN"),
        rule(required=("practising_certificate",)), ["CCHN.pdf"])
    item = criterion(result, "practising_licence")
    assert (item.status, item.reason) == ("not_met", "Đang làm CCHN")


def test_required_documents_each_become_a_criterion_and_missing_cv_fails():
    result = calculate_fit(record(), rule(required=("cv", "degree")), ["bằng cấp.pdf"])
    assert [(item.id, item.status) for item in result.criteria] == [
        ("document_cv", "not_met"), ("document_degree", "met")]


def test_unknown_is_excluded_from_percentage_denominator():
    result = calculate_fit(record(highest_degree="", experience_years=2),
        rule(years=1, education="bachelor"), [])
    assert (result.percent, result.met, result.known, result.unknown) == (100, 1, 1, 1)


def test_null_percent_distinguishes_missing_rule_from_all_unknown():
    missing = calculate_fit(record(), None, [])
    empty = calculate_fit(record(), rule(), [])
    unknown = calculate_fit(record(), rule(education="bachelor"), [])
    assert (missing.percent, missing.reason, missing.criteria) == (
        None, "Chưa có tiêu chí cho vị trí này", ())
    assert (empty.percent, empty.reason, empty.criteria) == (
        None, "Chưa có tiêu chí cho vị trí này", ())
    assert (unknown.percent, unknown.reason, unknown.unknown) == (None, "Chưa đủ dữ liệu", 1)


def test_education_reason_uses_vietnamese_labels_not_internal_codes():
    result = calculate_fit(record(highest_degree="Đại học"), rule(education="college"), [])
    assert criterion(result, "education").reason == "Đại học, yêu cầu từ Cao đẳng"


def test_helper_does_not_consume_protected_traits():
    base = calculate_fit(record(experience_years=2), rule(years=1), [])
    changed = calculate_fit(record(experience_years=2, gender="x", birth_date="1900-01-01",
        health="private", photo="private"), rule(years=1), [])
    assert changed == base
