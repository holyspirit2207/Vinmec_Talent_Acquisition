"""Tests for real HR form export shapes: fractional date serials and stated-years bands."""

import io
from pathlib import Path
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.contracts import (
    CandidateDetail,
    CandidateListItem,
    CandidateRequirements,
)
from app.main import create_app
from app.upload import form_mapping
from app.upload.experience import (
    ExperienceComparison,
    ExperienceResult,
    compare_experience,
)
from app.upload.form_mapping import FORM_HEADERS, CandidateRecord, _date, _years
from app.web.candidates_api import CandidateExperience


def _make_xlsx(headers: list[str], rows: list[list[str]]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as zf:
        zf.writestr(
            "[Content_Types].xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>
  <Default Extension="xml" ContentType="application/xml"/>
  <Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>
  <Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>
</Types>""",
        )
        zf.writestr(
            "xl/_rels/workbook.xml.rels",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>
</Relationships>""",
        )
        zf.writestr(
            "xl/workbook.xml",
            """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">
  <sheets>
    <sheet name="Sheet1" sheetId="1" r:id="rId1"/>
  </sheets>
</workbook>""",
        )

        def col_letter(col_idx: int) -> str:
            res = ""
            col_idx += 1
            while col_idx > 0:
                col_idx, rem = divmod(col_idx - 1, 26)
                res = chr(65 + rem) + res
            return res

        sheet_xml = [
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>',
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>',
        ]
        all_rows = [headers] + rows
        for row_idx, row in enumerate(all_rows, start=1):
            sheet_xml.append(f'<row r="{row_idx}">')
            for col_idx, val in enumerate(row):
                ref = f"{col_letter(col_idx)}{row_idx}"
                escaped = (
                    str(val)
                    .replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                )
                sheet_xml.append(
                    f'<c r="{ref}" t="inlineStr"><is><t>{escaped}</t></is></c>'
                )
            sheet_xml.append("</row>")
        sheet_xml.append("</sheetData></worksheet>")
        zf.writestr("xl/worksheets/sheet1.xml", "".join(sheet_xml))
    return buffer.getvalue()


def _client(tmp_path: Path) -> tuple[TestClient, Path]:
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))

    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(local, base_url="http://127.0.0.1:8000"), data


LIVE_HEADERS = tuple(header for header in FORM_HEADERS if header not in {
    "Primary Column", "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:",
})


def _live_row(**values: str) -> list[str]:
    return [values.get(header, "") for header in LIVE_HEADERS]


def test_live_layout_has_exact_contracted_34_column_order():
    assert len(LIVE_HEADERS) == 34
    assert LIVE_HEADERS == tuple(header for header in FORM_HEADERS if header not in {
        "Primary Column", "(Khối Hỗ trợ) Phòng ban Anh/Chị muốn ứng tuyển:",
    })


def test_form_recognition_allows_only_contracted_optional_omissions():
    assert form_mapping.looks_like_form(list(LIVE_HEADERS))
    assert form_mapping.looks_like_form(list(LIVE_HEADERS[:-1]))

    for required in ("Họ tên Anh/Chị:", "Vị trí ứng tuyển thuộc Khối:"):
        assert form_mapping.looks_like_form([
            header for header in FORM_HEADERS if header != required
        ])

    two_other_missing = [header for header in FORM_HEADERS if header not in {
        "Ngày nộp CV", "Đánh giá CV",
    }]
    assert not form_mapping.looks_like_form(two_other_missing)


def test_live_layout_routes_normalized_medical_and_non_medical_blocks():
    rows = [
        _live_row(**{
            "Họ tên Anh/Chị:": "Ứng viên Sao Mai",
            "Vị trí ứng tuyển thuộc Khối:": "  KHỐI   Y TẾ - giả lập ",
            "(Khối Chuyên môn) Vị trí ứng tuyển:": "Chuyên viên Lâm sàng Giả lập",
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa Mô phỏng",
            "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": "Không dùng",
        }),
        _live_row(**{
            "Họ tên Anh/Chị:": "Ứng viên Mây Xanh",
            "Vị trí ứng tuyển thuộc Khối:": "khối phi y tế - mô phỏng",
            "(Khối Chuyên môn) Vị trí ứng tuyển:": "Không dùng",
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Không dùng",
            "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": "Điều phối viên Giả lập",
        }),
    ]
    medical, support = form_mapping.map_form_rows(list(LIVE_HEADERS), rows)

    assert medical.block == "KHỐI   Y TẾ - giả lập"
    assert (medical.position, medical.department) == (
        "Chuyên viên Lâm sàng Giả lập", "Khoa Mô phỏng")
    assert support.block == "khối phi y tế - mô phỏng"
    assert (support.position, support.department, support.job_title) == (
        "Chưa chọn phòng ban", "", "Điều phối viên Giả lập")


def test_us_two_digit_dates_are_month_first_with_deterministic_century():
    assert _date("11/06/25") == "2025-11-06"
    assert _date("11/06/25 8:45 PM") == "2025-11-06"
    assert _date("11/06/25 20:45") == "2025-11-06"
    assert _date("01/02/69") == "2069-01-02"
    assert _date("01/02/70") == "1970-01-02"
    assert _date("13/02/25") == ""


@pytest.mark.parametrize(("raw", "expected"), [
    ("Đã có CCHN bản giả lập", True),
    ("đã có chứng chỉ mô phỏng", True),
    ("Đang làm hồ sơ giả lập", False),
    ("Chưa có CCHN", False),
    ("", None),
    ("yes", True),
    ("No", False),
])
def test_live_certificate_variants_preserve_old_yes_no(raw, expected):
    record = form_mapping.map_form_rows(list(LIVE_HEADERS), [_live_row(**{
        "Họ tên Anh/Chị:": "Ứng viên Chứng Chỉ",
        "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Anh/Chị đã có Chứng chỉ hành nghề chưa?": raw,
    })])[0]
    assert record.practising_certificate is expected


@pytest.mark.parametrize(("raw", "expected"), [
    ("", False), ("No", False), ("KHÔNG", False), ("chưa", False),
    ("N/A", False), ("-", False), ("GPL-GIA-LAP-01", True),
])
def test_licence_presence_discards_value_and_recognizes_negative_variants(raw, expected):
    record = form_mapping.map_form_rows(list(LIVE_HEADERS), [_live_row(**{
        "Họ tên Anh/Chị:": "Ứng viên Giấy Phép",
        "Vị trí ứng tuyển thuộc Khối:": "Hỗ trợ",
        "Số giấy phép hành nghề:": raw,
    })])[0]
    assert record.licence_present is expected
    serialized = form_mapping.serialize_records([record])[0]
    assert "licence_number" not in serialized
    assert serialized["form_answers"]["Số giấy phép hành nghề:"] == raw


def test_36_column_layout_and_legacy_values_remain_unchanged():
    column = {header: index for index, header in enumerate(FORM_HEADERS)}
    row = [""] * len(FORM_HEADERS)
    for header, value in {
        "Primary Column": "MÃ-GIẢ-LẬP",
        "Họ tên Anh/Chị:": "Ứng viên Di Sản",
        "Vị trí ứng tuyển thuộc Khối:": "Chuyên môn",
        "(Khối Chuyên môn) Vị trí ứng tuyển:": "Vị trí Giả lập",
        "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa Giả lập",
        "Ngày nộp CV": "02/11/2025",
        "Anh/Chị đã có Chứng chỉ hành nghề chưa?": "Có",
        "Số giấy phép hành nghề:": "GPL-GIA-LAP-02",
    }.items():
        row[column[header]] = value

    assert form_mapping.looks_like_form(list(FORM_HEADERS))
    record = form_mapping.map_form_rows(list(FORM_HEADERS), [row])[0]
    assert (record.position, record.department) == ("Vị trí Giả lập", "Khoa Giả lập")
    assert record.submitted_date == "2025-11-02"
    assert record.practising_certificate is True
    assert record.licence_present is True


def test_live_34_column_sheet_imports_both_rows_end_to_end(tmp_path):
    client, _ = _client(tmp_path)
    rows = [
        _live_row(**{
            "Họ tên Anh/Chị:": "Ứng viên Bình Minh",
            "Vị trí ứng tuyển thuộc Khối:": "Khối Y tế - giả lập",
            "(Khối Chuyên môn) Vị trí ứng tuyển:": "Vị trí Y khoa Giả lập",
            "(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển": "Khoa Ánh Sáng",
            "Ngày nộp CV": "11/06/25 8:45 AM",
            "Anh/Chị đã có Chứng chỉ hành nghề chưa?": "Đã có CCHN giả lập",
            "Số giấy phép hành nghề:": "GPL-GIA-LAP-03",
        }),
        _live_row(**{
            "Họ tên Anh/Chị:": "Ứng viên Hoàng Hôn",
            "Vị trí ứng tuyển thuộc Khối:": "Khối Phi Y tế - giả lập",
            "Cụ thể vị trí Anh/Chị mong muốn ứng tuyển:": "Vị trí Hỗ trợ Giả lập",
            "Ngày nộp CV": "12/07/24 17:30",
            "Anh/Chị đã có Chứng chỉ hành nghề chưa?": "Chưa có CCHN",
            "Số giấy phép hành nghề:": "Không",
        }),
    ]
    session = client.post("/api/uploads", json={}).json()["session_id"]
    response = client.put(
        f"/api/uploads/{session}/sheet?name=live-layout-invented.xlsx",
        content=_make_xlsx(list(LIVE_HEADERS), rows),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert response.status_code == 200
    assert response.json() == {"kind": "form", "record_count": 2}

    items = client.get(f"/api/candidates?session_id={session}").json()["items"]
    assert [(item["position"], item["department"]) for item in items] == [
        ("Vị trí Y khoa Giả lập", "Khoa Ánh Sáng"),
        ("Chưa chọn phòng ban", ""),
    ]
    medical = client.get(
        f"/api/candidates/{items[0]['code']}?session_id={session}").json()
    support = client.get(
        f"/api/candidates/{items[1]['code']}?session_id={session}").json()
    assert (medical["submitted_date"], medical["practising_certificate"],
        medical["licence_present"]) == ("2025-11-06", True, True)
    assert (support["submitted_date"], support["practising_certificate"],
        support["licence_present"]) == ("2024-12-07", False, False)


# 1. P-IMPORT-FIX.c1: Fractional Excel serial dates map to date floor
def test_c1_fractional_excel_serial_dates():
    assert _date("45962.534722") == "2025-11-01"
    assert _date("45962.000001") == "2025-11-01"
    assert _date("45962.999999") == "2025-11-01"
    assert _date(" 45962.534722 ") == "2025-11-01"


# 2. P-IMPORT-FIX.c1: Integer serials, dd/mm/yyyy and ISO keep working
def test_c1_integer_serial_dd_mm_yyyy_and_iso_dates():
    assert _date("45962") == "2025-11-01"
    assert _date("45962.0") == "2025-11-01"
    assert _date("02/11/2025") == "2025-11-02"
    assert _date("2025-11-02") == "2025-11-02"


# 3. P-IMPORT-FIX.c1: Non-dates or invalid serials stay empty string
def test_c1_invalid_dates_fail_closed_empty_string():
    assert _date("") == ""
    assert _date("   ") == ""
    assert _date("0.5") == ""
    assert _date("0") == ""
    assert _date("-5") == ""
    assert _date("abc") == ""
    assert _date("31/02/2025") == ""
    assert _date("2025-02-31") == ""


# 4. P-IMPORT-FIX.c2: Numbers with zero decimal part and comma variants
def test_c2_stated_years_decimal_zero_and_comma_variants():
    assert _years("2.0") == 2
    assert _years("10.0") == 10
    assert _years("2,0") == 2
    assert _years("10,0") == 10
    assert _years("2") == 2
    assert _years("0") == 0
    assert _years("0.0") == 0
    assert _years("0,0") == 0
    assert _years(" 2.0 ") == 2


# 5. P-IMPORT-FIX.c2: Fixed text answers with accent/case/space folding
def test_c2_stated_years_fixed_answers_and_folding():
    assert _years("Chưa có kinh nghiệm") == 0
    assert _years("chưa có kinh nghiệm") == 0
    assert _years("CHƯA CÓ KINH NGHIỆM") == 0
    assert _years("chua co kinh nghiem") == 0
    assert _years("  Chưa   có    kinh nghiệm  ") == 0

    assert _years("Dưới 1 năm") == "Dưới 1 năm"
    assert _years("dưới 1 năm") == "Dưới 1 năm"
    assert _years("DƯỚI 1 NĂM") == "Dưới 1 năm"
    assert _years("duoi 1 nam") == "Dưới 1 năm"

    assert _years("Trên 20 năm") == "Trên 20 năm"
    assert _years("trên 20 năm") == "Trên 20 năm"
    assert _years("TRÊN 20 NĂM") == "Trên 20 năm"
    assert _years("tren 20 nam") == "Trên 20 năm"


# 6. P-IMPORT-FIX.c2: Other decimals and mojibake remain None
def test_c2_stated_years_other_decimals_and_mojibake_stay_none():
    assert _years("2.5") is None
    assert _years("2,5") is None
    assert _years("10.25") is None
    assert _years("DÆ°á»›i 1 nÄƒm") is None
    assert _years("ChÆ°a cÃ³") is None
    assert _years("five") is None
    assert _years("") is None


# 7. P-IMPORT-FIX.c3: compare_experience for 'Dưới 1 năm' band
def test_c3_compare_experience_under_1_year_band():
    # Tolerance is 6 months; < 12 + 6 (18) months matches, >= 18 differs_over
    res_0 = ExperienceResult((), 0, ())
    res_11 = ExperienceResult((), 11, ())
    res_17 = ExperienceResult((), 17, ())
    res_18 = ExperienceResult((), 18, ())
    res_24 = ExperienceResult((), 24, ())

    assert compare_experience(res_0, "Dưới 1 năm", None).statuses == ("matches",)
    assert compare_experience(res_11, "dưới 1 năm", None).statuses == ("matches",)
    assert compare_experience(res_17, "duoi 1 nam", None).statuses == ("matches",)
    assert compare_experience(res_18, "Dưới 1 năm", None).statuses == ("differs_over",)
    assert compare_experience(res_24, "Dưới 1 năm", None).statuses == ("differs_over",)

    comp = compare_experience(res_0, "Dưới 1 năm", None)
    assert comp.stated_years == "Dưới 1 năm"


# 8. P-IMPORT-FIX.c3: compare_experience for 'Trên 20 năm' band
def test_c3_compare_experience_over_20_years_band():
    # Tolerance is 6 months; >= 240 - 6 (234) months matches, < 234 differs_under
    res_234 = ExperienceResult((), 234, ())
    res_240 = ExperienceResult((), 240, ())
    res_300 = ExperienceResult((), 300, ())
    res_233 = ExperienceResult((), 233, ())
    res_120 = ExperienceResult((), 120, ())

    assert compare_experience(res_234, "Trên 20 năm", None).statuses == ("matches",)
    assert compare_experience(res_240, "trên 20 năm", None).statuses == ("matches",)
    assert compare_experience(res_300, "tren 20 nam", None).statuses == ("matches",)
    assert compare_experience(res_233, "Trên 20 năm", None).statuses == ("differs_under",)
    assert compare_experience(res_120, "Trên 20 năm", None).statuses == ("differs_under",)

    comp = compare_experience(res_240, "Trên 20 năm", None)
    assert comp.stated_years == "Trên 20 năm"


# 9. P-IMPORT-FIX.c3: Minimum checks use 0 for under-1 and 20 for over-20
def test_c3_compare_experience_minimum_checks_for_bands():
    # Under-1 band uses 0 years (0 months): 0 + 6 tolerance >= minimum * 12
    res_none = ExperienceResult((), None, ())
    comp_under_0 = compare_experience(res_none, "Dưới 1 năm", minimum_years=0)
    assert "meets_minimum" in comp_under_0.statuses

    comp_under_1 = compare_experience(res_none, "Dưới 1 năm", minimum_years=1)
    assert "below_minimum" in comp_under_1.statuses

    # Over-20 band uses 20 years (240 months): 240 + 6 >= minimum * 12
    comp_over_20 = compare_experience(res_none, "Trên 20 năm", minimum_years=20)
    assert "meets_minimum" in comp_over_20.statuses

    comp_over_21 = compare_experience(res_none, "Trên 20 năm", minimum_years=21)
    assert "below_minimum" in comp_over_21.statuses

    res_6 = ExperienceResult((), 6, ())
    comp_under_with_months = compare_experience(res_6, "Dưới 1 năm", minimum_years=1)
    assert "below_minimum" in comp_under_with_months.statuses

    res_240 = ExperienceResult((), 240, ())
    comp_over_with_months = compare_experience(res_240, "Trên 20 năm", minimum_years=20)
    assert "meets_minimum" in comp_over_with_months.statuses


# 10. P-IMPORT-FIX.c4: Static app.js verification for band text display
def test_c4_static_app_js_formatting_for_bands_and_numbers():
    app_js = (
        Path(__file__).resolve().parents[1] / "app" / "web" / "static" / "app.js"
    ).read_text(encoding="utf-8")

    # In renderList: check that typeof item.years_experience === "string" renders without appending " năm"
    assert 'typeof item.years_experience === "string"' in app_js
    assert "item.years_experience" in app_js
    assert "`${item.years_experience} năm`" in app_js

    # In renderFacts: check that typeof experience.stated_years === "string" renders without appending " năm"
    assert 'typeof experience.stated_years === "string"' in app_js
    assert "experience.stated_years" in app_js
    assert "`${experience.stated_years} năm`" in app_js


# 11. Contract models support string band types alongside integers
def test_contracts_support_band_strings_and_numbers():
    rec = CandidateRecord(
        candidate_code="UV-00001",
        full_name="Nguyen Van A",
        hospital="Vinmec Times City",
        block="Chuyên môn",
        position="Bác sĩ",
        department="Nội",
        licence_present=True,
        experience_years="Dưới 1 năm",
        highest_degree="Thạc sĩ",
        practising_certificate=True,
        consent=True,
        cv_evaluation="dat",
        interview_result="dat",
        submitted_date="2025-11-02",
        experience_summary="Jan 2026 - present",
    )
    assert rec.experience_years == "Dưới 1 năm"

    list_item = CandidateListItem(
        code="UV-00001",
        name="Nguyen Van A",
        khoi="Chuyên môn",
        position="Bác sĩ",
        department="Nội",
        years_experience="Trên 20 năm",
        file_count=0,
        doc_status="du_ho_so",
        cv_evaluation="dat",
        doc_done=1,
        doc_total=1,
        needs=(),
    )
    assert list_item.years_experience == "Trên 20 năm"

    detail = CandidateDetail(
        code="UV-00001",
        name="Nguyen Van A",
        khoi="Chuyên môn",
        position="Bác sĩ",
        department="Nội",
        years_experience=2,
        highest_degree="Bác sĩ CK1",
        specialty="Nội tổng quát",
        practising_certificate=True,
        licence_present=True,
        licence_issue_date="2020-01-01",
        cme_cne="",
        availability="Ngay lập tức",
        submitted_date="2025-11-02",
        experience_summary="",
        previously_applied="Chưa",
        channel="Website",
        doc_status="du_ho_so",
        cv_evaluation="dat",
        interview_result="dat",
        files=[],
        checklist=(),
        requirements=CandidateRequirements(min_experience_years=2, min_education="bachelor"),
    )
    assert detail.years_experience == 2

    comp = ExperienceComparison(stated_years="Dưới 1 năm", statuses=("matches",))
    assert comp.stated_years == "Dưới 1 năm"

    exp = CandidateExperience(
        total_months=6,
        stated_years="Dưới 1 năm",
        status=("matches",),
    )
    assert exp.stated_years == "Dưới 1 năm"


# 12. P-IMPORT-FIX.c5: End-to-end synthetic workbook form import through real routes
def test_c5_end_to_end_synthetic_form_import_real_shapes(tmp_path):
    client, _ = _client(tmp_path)

    # Build a synthetic row template matching FORM_HEADERS exactly
    def make_row(name, block, pos, submitted_date, stated_years, summary):
        row = [""] * len(FORM_HEADERS)
        col_map = {header: idx for idx, header in enumerate(FORM_HEADERS)}
        row[col_map["Primary Column"]] = "CODE"
        row[col_map["Họ tên Anh/Chị:"]] = name
        row[col_map["Vị trí ứng tuyển thuộc Khối:"]] = block
        row[col_map["(Khối Chuyên môn) Vị trí ứng tuyển:"]] = pos
        row[col_map["(Khối Chuyên môn) Khoa Anh/Chị muốn ứng tuyển"]] = "Nội"
        row[col_map["Ngày nộp CV"]] = submitted_date
        row[col_map["Số năm kinh nghiệm tại vị trí Anh/Chị ứng tuyển:"]] = stated_years
        row[col_map["Tóm tắt về kinh nghiệm của Anh/Chị:"]] = summary
        row[col_map["BẢO VỆ DỮ LIỆU CÁ NHÂN"]] = "Đồng ý"
        return row

    rows = [
        # Candidate 1: fractional serial date, "2.0" stated years, ~29 months summary
        make_row("Ứng viên Một", "Chuyên môn", "Bác sĩ", "45962.534722", "2.0", "Feb 2023 - Jun 2025"),
        # Candidate 2: fractional serial date, "Dưới 1 năm", ~3 months summary (< 18 months matches)
        make_row("Ứng viên Hai", "Chuyên môn", "Điều dưỡng", "45962.25", "Dưới 1 năm", "Jan 2025 - Mar 2025"),
        # Candidate 3: fractional serial date, "Trên 20 năm", ~240 months summary (matches)
        make_row("Ứng viên Ba", "Chuyên môn", "Bác sĩ", "45962.75", "Trên 20 năm", "2005 - 2024"),
        # Candidate 4: fractional serial date, "Chưa có kinh nghiệm", no summary
        make_row("Ứng viên Bốn", "Chuyên môn", "Kỹ thuật viên", "45962.1", "Chưa có kinh nghiệm", ""),
    ]

    xlsx_bytes = _make_xlsx(list(FORM_HEADERS), rows)

    # 1. Create upload session
    res_session = client.post("/api/uploads", json={})
    assert res_session.status_code == 200, res_session.text
    session_id = res_session.json()["session_id"]

    # 2. Upload sheet
    res_upload = client.put(
        f"/api/uploads/{session_id}/sheet?name=form_data.xlsx",
        content=xlsx_bytes,
        headers={"Content-Type": "application/octet-stream"},
    )
    assert res_upload.status_code == 200, res_upload.text
    upload_info = res_upload.json()
    assert upload_info["kind"] == "form"
    assert upload_info["record_count"] == 4

    # 3. Retrieve candidates list
    res_list = client.get(f"/api/candidates?session_id={session_id}")
    assert res_list.status_code == 200, res_list.text
    list_data = res_list.json()
    assert list_data["total"] == 4
    items = list_data["items"]

    assert items[0]["name"] == "Ứng viên Một"
    assert items[0]["years_experience"] == 2

    assert items[1]["name"] == "Ứng viên Hai"
    assert items[1]["years_experience"] == "Dưới 1 năm"

    assert items[2]["name"] == "Ứng viên Ba"
    assert items[2]["years_experience"] == "Trên 20 năm"

    assert items[3]["name"] == "Ứng viên Bốn"
    assert items[3]["years_experience"] == 0

    # 4. Check details of Candidate 1
    code_1 = items[0]["code"]
    res_detail_1 = client.get(f"/api/candidates/{code_1}?session_id={session_id}")
    assert res_detail_1.status_code == 200, res_detail_1.text
    detail_1 = res_detail_1.json()
    # Fractional serial date 45962.534722 floored to 45962 -> 2025-11-01
    assert detail_1["submitted_date"] == "2025-11-01"
    assert detail_1["years_experience"] == 2
    assert detail_1["experience"]["stated_years"] == 2.0
    assert detail_1["experience"]["total_months"] == 29
    assert "matches" in detail_1["experience"]["status"]

    # 5. Check details of Candidate 2 (under-1 band)
    code_2 = items[1]["code"]
    res_detail_2 = client.get(f"/api/candidates/{code_2}?session_id={session_id}")
    assert res_detail_2.status_code == 200, res_detail_2.text
    detail_2 = res_detail_2.json()
    assert detail_2["submitted_date"] == "2025-11-01"
    assert detail_2["years_experience"] == "Dưới 1 năm"
    assert detail_2["experience"]["stated_years"] == "Dưới 1 năm"
    assert detail_2["experience"]["total_months"] == 3
    assert "matches" in detail_2["experience"]["status"]

    # 6. Check details of Candidate 3 (over-20 band)
    code_3 = items[2]["code"]
    res_detail_3 = client.get(f"/api/candidates/{code_3}?session_id={session_id}")
    assert res_detail_3.status_code == 200, res_detail_3.text
    detail_3 = res_detail_3.json()
    assert detail_3["submitted_date"] == "2025-11-01"
    assert detail_3["years_experience"] == "Trên 20 năm"
    assert detail_3["experience"]["stated_years"] == "Trên 20 năm"
    assert detail_3["experience"]["total_months"] == 240
    assert "matches" in detail_3["experience"]["status"]

    # 7. Check details of Candidate 4 (no experience)
    code_4 = items[3]["code"]
    res_detail_4 = client.get(f"/api/candidates/{code_4}?session_id={session_id}")
    assert res_detail_4.status_code == 200, res_detail_4.text
    detail_4 = res_detail_4.json()
    assert detail_4["submitted_date"] == "2025-11-01"
    assert detail_4["years_experience"] == 0
    assert detail_4["experience"]["stated_years"] == 0.0
