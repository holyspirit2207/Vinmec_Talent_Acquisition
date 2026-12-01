from dataclasses import FrozenInstanceError, fields, is_dataclass
from datetime import date

import pytest

from app.upload import experience
from app.upload.experience import compare_experience, parse_experience, read_actual_experience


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


@pytest.mark.parametrize(("text", "months"), [
    ("Kinh nghiệm: 03/2018 - 05/2020", 27),
    ("Worked 01/2019 to now", 95),
    ("từ tháng 3/2018 đến nay", 105),
    ("từ tháng 3/2018 đến hiện nay", 105),
    ("T3.2018 – T5.2020", 27),
    ("01/01/2019 - 30/06/2020", 18),
])
def test_actual_reader_finds_month_ranges_anywhere(text, months):
    result = read_actual_experience(text, "2026-11-01", 3)
    assert result.total_months == months


def test_actual_reader_merges_overlaps_and_keeps_gaps_out():
    result = read_actual_experience("01/2019 - 06/2019; 05/2019 - 08/2019; 10/2019 - 10/2019",
        "2026-11-01", 1)
    assert result.total_months == 9
    assert result.periods == (experience.ExperienceRange("2019-01", "2019-08"),
        experience.ExperienceRange("2019-10", "2019-10"))


@pytest.mark.parametrize("text", ["2019 - 2020", "01/2019 -", "06/2020 - 05/2020",
    "01/2027 - now", "01/2020 - 12/2020; 03/18 - 05/22",
    "01/2020 - 12/2020; T3/18 đến nay", "không có ngày"])
def test_actual_reader_fails_closed_for_incomplete_or_unsafe_ranges(text):
    assert read_actual_experience(text, "2026-11-01", 2).total_months is None


@pytest.mark.parametrize("text", [
    "01/2020 - 12/2020; 03-18 - 05-22",
    "01/2020 - 12/2020; \'18 - \'22",
    "01/2020 - 12/2020; ’18 - ’22",
    "01/2020 - 12/2020; 18-22",
    "01/2020 - 12/2020; từ năm 18 đến năm 22",
    "01/2020 - 12/2020; T3-18 đến nay",
    "01/2020 - 12/2020; 05/2018 - 22",
])
def test_actual_reader_fails_closed_for_every_short_year_range_form(text):
    assert read_actual_experience(text, "2026-11-01", 2).total_months is None


@pytest.mark.parametrize("text", [
    "01/2020 - 12/2020; ca 24/7", "01/2020 - 12/2020; khoa Nội 1",
    "01/2020 - 12/2020; 5 năm kinh nghiệm",
])
def test_actual_reader_ignores_ordinary_number_phrases(text):
    assert read_actual_experience(text, "2026-11-01", 1).total_months == 12


def test_actual_reader_fails_closed_when_any_dated_context_is_excluded():
    result = read_actual_experience("Study 01/2018 - 12/2019; Certificate 01/2020 - 12/2020;"
        " Làm việc 01/2021 - now", "2026-11-01", 5)
    assert (result.total_months, result.verdict, result.periods) == (
        None, "Không đủ mốc thời gian", ())


@pytest.mark.parametrize("text", [
    "Đại học Y 09/2008 - 06/2014\n07/2022 - 07/2023 Bác sĩ tại BV A",
    "Khoa học xét nghiệm, BV B 01/2012 - 12/2019\n01/2022 - 12/2022 BV C",
    "Thực hành tại BV A 01/2018 - 06/2019",
    "03/2015 - 02/2016 BV A, từ 03/2018 làm tại BV B",
    "2010 - 05/2014 BV A, 06/2020 - 05/2021 BV B",
])
def test_actual_reader_fails_closed_for_operator_reproductions(text):
    result = read_actual_experience(text, "2026-08-04", 8)
    assert (result.total_months, result.verdict, result.periods) == (
        None, "Không đủ mốc thời gian", ())


def test_actual_reader_ignores_undated_exclusion_words_and_caches_digest_only():
    text = "Sinh viên; 01/2020 - 12/2020"
    result = read_actual_experience(text, "2026-11-01", 1)
    assert (result.total_months, result.verdict) == (12, "Khớp")
    assert all(text not in key for key in experience._ACTUAL_CACHE)


def test_actual_reader_requires_submission_date_and_bounds_input():
    assert read_actual_experience("01/2020 - now", None, 2).total_months is None
    assert read_actual_experience("x" * 4097, "2026-11-01", 2).total_months is None


def test_actual_reader_skips_folding_when_no_date_digit_exists(monkeypatch):
    monkeypatch.setattr(experience, "_fold", lambda _text: (_ for _ in ()).throw(AssertionError))
    assert read_actual_experience("synthetic text only", "2026-11-01", 2).total_months is None


@pytest.mark.parametrize("text", ["từ tháng 3/2018 đến nay", "từ tháng 3/2018 đến nay"])
def test_actual_reader_preserves_composed_and_decomposed_vietnamese_date_reading(text):
    assert read_actual_experience(text, "2026-11-01", 3).total_months == 105


def test_fold_preserves_supported_vietnamese_output():
    assert experience._fold("Chăm sóc người bệnh ở khoa Nội") == "cham soc nguoi benh o khoa noi"


@pytest.mark.parametrize(("stated", "months", "verdict"), [
    (3, 48, "Khớp"), (3, 20, "Ngắn hơn số năm khai"), (3, 50, "Dài hơn số năm khai"),
    ("Dưới 1 năm", 24, "Khớp"), ("Trên 20 năm", 228, "Khớp"),
])
def test_actual_reader_uses_twelve_month_allowance_and_bands(stated, months, verdict):
    start_index = 2026 * 12 + 10 - months + 1
    result = read_actual_experience(f"{start_index % 12 + 1}/{start_index // 12} - now",
        "2026-11-01", stated)
    assert result.verdict == verdict


def test_actual_reader_marks_missing_declaration_without_losing_total():
    result = read_actual_experience("01/2020 - 12/2020", "2026-11-01", None)
    assert (result.total_months, result.verdict) == (12, "Chưa khai số năm")


@pytest.mark.parametrize("text", [
    "tháng 3/2018 đến tháng 5/2020", "Tháng 03/2018 - Tháng 05/2020 BV A",
    "thang 3/2018 den thang 5/2020", "March 2018 - May 2020", "Mar 2018 - 05/2020",
])
def test_actual_reader_reads_month_word_ranges(text):
    assert read_actual_experience(text, "2026-11-01", 2).total_months == 27


def test_actual_reader_reads_open_end_with_partial_accents():
    assert read_actual_experience("03/2018 - hien tại", "2026-11-01", 8).total_months == 105


@pytest.mark.parametrize("line", [
    "Niên khoá 09/2015 - 06/2019", "Niên khóa 09/2015 - 06/2019", "Đao tạo 01/2019 - 12/2019",
    "Thực tâp 01/2019 - 12/2019 BV A",
])
def test_actual_reader_excludes_study_lines_however_they_are_accented(line):
    result = read_actual_experience("06/2022 - 06/2023 BV B\n" + line, "2026-11-01", 5)
    assert result.total_months is None


@pytest.mark.parametrize("text", ["18 - 22 BV A", "18–22 BV A", "18 đến 22 BV A", "18~22 BV A", "18 tới 22 BV A", "18 → 22 BV A", "18 -> 22 BV A", "từ 18 đến nay", "tu nam 18 den nam 22",
    "18-22 Nam khoa BV A", "18-22 Cà Mau", "18-22 H. Củ Chi", "03-18 tại BV A", "năm 18 tại BV A"])
def test_actual_reader_fails_closed_for_spaced_and_open_short_years(text):
    assert read_actual_experience("01/2020 - 12/2020\n" + text, "2026-11-01", 2).total_months is None


@pytest.mark.parametrize("text", [
    "trực 10-15 bệnh nhân mỗi ca", "làm từ 7-17 giờ", "ca 7:00-17:00", "ca 8h30-17h",
    "khoa Nội 1 - 12 bác sĩ", "quản lý 20 - 30 giường", "tổng 5 năm 10 tháng", "nhóm tuổi 18-60 tuổi",
])
def test_actual_reader_keeps_the_range_beside_ordinary_numbers(text):
    assert read_actual_experience("01/2020 - 12/2020\n" + text, "2026-11-01", 1).total_months == 12
