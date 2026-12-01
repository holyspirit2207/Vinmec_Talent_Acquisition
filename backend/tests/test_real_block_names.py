"""Real form block labels choose the clinical or support columns and the right default rule."""

from app.upload.completeness import block_kind, completeness, load_rules, resolve_rule
from app.upload.form_mapping import (BLOCK, NAME, PROFESSIONAL_DEPARTMENT, PROFESSIONAL_POSITION,
    SUPPORT_DEPARTMENT, SUPPORT_POSITION, map_form_rows)

REAL_CLINICAL = "Khối Chuyên môn (Bác sỹ, Điều dưỡng, Dược, Chẩn đoán hình ảnh, Xét nghiệm)"
REAL_SUPPORT = "Khối Hỗ trợ (Các vị trí còn lại)"
HEADERS = [NAME, BLOCK, PROFESSIONAL_POSITION, PROFESSIONAL_DEPARTMENT, SUPPORT_POSITION,
    SUPPORT_DEPARTMENT]


def _row(block):
    # Real exports fill the support department for almost every row, clinical rows too.
    return ["Ứng viên giả lập", block, "Điều dưỡng/KTV/Hộ sinh", "Khoa Nhi - Sơ sinh",
        "điều dưỡng nhi (tự do)", "Phòng ban khác"]


def test_real_clinical_block_takes_clinical_columns_even_when_support_is_filled():
    record = map_form_rows(HEADERS, [_row(REAL_CLINICAL)])[0]
    assert (record.position, record.department) == ("Điều dưỡng/KTV/Hộ sinh", "Khoa Nhi - Sơ sinh")


def test_real_support_block_takes_support_columns():
    record = map_form_rows(HEADERS, [_row(REAL_SUPPORT)])[0]
    assert (record.position, record.department) == ("điều dưỡng nhi (tự do)", "Phòng ban khác")


def test_demo_and_short_spellings_still_work():
    for block in ("Khối Y tế (Bác sĩ, Điều dưỡng)", "Chuyên môn", "chuyên môn"):
        assert map_form_rows(HEADERS, [_row(block)])[0].position == "Điều dưỡng/KTV/Hộ sinh"
    for block in ("Khối Phi Y tế (Hành chính)", "Hỗ trợ", "", "Khác"):
        assert map_form_rows(HEADERS, [_row(block)])[0].position == "điều dưỡng nhi (tự do)"


def test_block_kind_never_confuses_phi_y_te_with_y_te():
    assert block_kind("Khối Phi Y tế - giả lập") == "Hỗ trợ"
    assert block_kind("Khối Y tế - giả lập") == "Chuyên môn"
    assert block_kind(REAL_CLINICAL) == "Chuyên môn"
    assert block_kind(REAL_SUPPORT) == "Hỗ trợ"
    assert block_kind("") is None


def test_block_default_rules_match_real_block_names(tmp_path):
    rules = load_rules(tmp_path)
    clinical = resolve_rule(rules, REAL_CLINICAL, "Vị trí lạ không có quy tắc")
    support = resolve_rule(rules, REAL_SUPPORT, "Lễ tân")
    assert clinical is rules["blocks"]["Chuyên môn"]
    assert support is rules["blocks"]["Hỗ trợ"]
    # A clinical position named like a default block rule uses that position default.
    assert resolve_rule(rules, REAL_CLINICAL, "Bác sĩ") is rules["blocks"]["Bác sĩ"]
    status = completeness(REAL_CLINICAL, "Vị trí lạ", ["CV.pdf"], rules)
    assert status["reason"] is None and status["doc_status"] == "can_bo_sung"


def test_position_rule_still_wins_over_block_defaults(tmp_path):
    (tmp_path / "completeness_rules.json").write_text(
        '{"blocks": {}, "aliases": {}, "positions": {"Bác sĩ": ["cv"]}}', encoding="utf-8")
    rules = load_rules(tmp_path)
    assert resolve_rule(rules, REAL_CLINICAL, "Bác sĩ")["required"] == ("cv",)
