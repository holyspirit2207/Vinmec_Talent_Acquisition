from dataclasses import FrozenInstanceError, fields, is_dataclass
from datetime import date

import pytest

from app.upload import experience
from app.upload.experience import compare_experience, parse_experience


TODAY = date(2026, 8, 4)


@pytest.mark.parametrize(("text", "months"), [
    ("Feb 2026 - Jun 2026", 5),
    ("FEBRUARY 2026 – JUNE 2026", 5),
    ("02/2026 - 06/2026", 5),
    ("tháng 2/2026 đến tháng 6/2026", 5),
    ("Feb 2026 to Jun 2026", 5),
    ("Jul 2026 - nay", 2),
    ("Jul 2026 - hiện tại", 2),
    ("Jul 2026 - now", 2),
    ("Jul 2026 - present", 2),
])
def test_approved_month_forms(text, months):
    assert parse_experience(text, TODAY).total_months == months


def test_ranges_are_normalized_and_open_end_is_preserved():
    result = parse_experience("02/2026 - 06/2026; Jul 2026 - now", TODAY)
    assert result.ranges == (experience.ExperienceRange("2026-02", "2026-06"),
        experience.ExperienceRange("2026-07", None))
    assert result.total_months == 7


def test_year_only_is_inclusive_and_flagged():
    result = parse_experience("2019 - 2023", TODAY)
    assert (result.total_months, result.flags) == (60, ("year_only",))


def test_overlap_is_merged_but_gap_is_not_counted():
    result = parse_experience("Jan 2020 - Mar 2020; Mar 2020 - Apr 2020; Jun 2020 - Jun 2020", TODAY)
    assert result.total_months == 5


def test_adjacent_ranges_count_each_month_once():
    assert parse_experience("Jan 2020 - Feb 2020; Mar 2020 - Apr 2020", TODAY).total_months == 4


def test_end_before_start_is_ignored_and_flagged():
    result = parse_experience("Jun 2020 - Feb 2020; Jul 2020 - Jul 2020", TODAY)
    assert (result.total_months, result.flags) == (1, ("end_before_start",))


@pytest.mark.parametrize("text", ["", "five years", "13/2020 - 01/2021", "Jan 1949 - Jan 1950",
    "Jan 2020 - Jan 9999", "Jan 2020 - someday", "Jan 2020 - Feb 2020; broken - range"])
def test_unparseable_or_invalid_input_fails_closed(text):
    result = parse_experience(text, TODAY)
    assert result.total_months is None and "unparsed_segments" in result.flags


@pytest.mark.parametrize("text", ["Sep 2026 - Dec 2026", "2026 - 2027"])
def test_future_experience_fails_closed(text):
    result = parse_experience(text, TODAY)
    assert result.total_months is None and "unparsed_segments" in result.flags


def test_input_is_rejected_before_matching_when_over_cap(monkeypatch):
    class NoMatch:
        def fullmatch(self, _value):
            raise AssertionError("matching must not run")
    monkeypatch.setattr(experience, "_RANGE", NoMatch())
    result = parse_experience("x" * (experience.MAX_TEXT_LENGTH + 1), TODAY)
    assert result.flags == ("input_truncated", "unparsed_segments")


@pytest.mark.parametrize(("stated", "expected"),
    [("5", 5.0), ("5 nam", 5.0), ("5 năm", 5.0), ("2.5", 2.5)])
def test_stated_years_tolerant_forms(stated, expected):
    result = parse_experience("Jan 2020 - Dec 2024", TODAY)
    assert compare_experience(result, stated, None).stated_years == expected


@pytest.mark.parametrize(("months", "stated", "status"), [
    (60, "5", "matches"), (66, "5", "matches"), (67, "5", "differs_over"),
    (53, "5", "differs_under"),
])
def test_stated_comparison_uses_six_month_tolerance(months, stated, status):
    result = experience.ExperienceResult((), months, ())
    assert compare_experience(result, stated, None).statuses == (status,)


def test_missing_or_invalid_stated_value_is_not_guessed():
    result = experience.ExperienceResult((), 60, ())
    assert compare_experience(result, "five", None).statuses == ("no_stated",)


@pytest.mark.parametrize(("months", "minimum", "status"), [
    (30, 3, "meets_minimum"), (29, 3, "below_minimum"),
])
def test_minimum_comparison_uses_six_month_tolerance(months, minimum, status):
    result = experience.ExperienceResult((), months, ())
    assert compare_experience(result, None, minimum).statuses == ("no_stated", status)


def test_results_are_strictly_recursively_immutable():
    result = parse_experience("Jan 2020 - Feb 2020", TODAY)
    assert is_dataclass(result) and result.__dataclass_params__.frozen
    assert all(isinstance(getattr(result, item.name), (int, str, tuple, type(None))) for item in fields(result))
    assert all(is_dataclass(item) and item.__dataclass_params__.frozen for item in result.ranges)
    with pytest.raises(FrozenInstanceError):
        result.total_months = 99


def test_constructed_behavior_does_not_change_when_month_constant_is_rebound(monkeypatch):
    result = parse_experience("Jan 2020 - Feb 2020", TODAY)
    monkeypatch.setattr(experience, "_MONTHS", {})
    assert result == experience.ExperienceResult(
        (experience.ExperienceRange("2020-01", "2020-02"),), 2, ())


def test_repr_and_flags_never_include_source_fragments():
    secret = "PRIVATE-SYNTHETIC-FRAGMENT"
    result = parse_experience(secret, TODAY)
    assert secret not in repr(result) and secret not in str(result) and result.flags == ("unparsed_segments",)
