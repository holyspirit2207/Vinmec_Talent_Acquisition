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


def test_real_support_block_groups_by_department_and_keeps_the_title():
    record = map_form_rows(HEADERS, [_row(REAL_SUPPORT)])[0]
    assert (record.position, record.department) == ("Phòng ban khác", "Phòng ban khác")
    assert record.job_title == "điều dưỡng nhi (tự do)"


def test_support_row_without_department_is_grouped_as_not_chosen():
    row = _row(REAL_SUPPORT)
    row[5] = ""
    record = map_form_rows(HEADERS, [row])[0]
    assert (record.position, record.job_title) == ("Chưa chọn phòng ban", "điều dưỡng nhi (tự do)")


def test_demo_and_short_spellings_still_work():
    for block in ("Khối Y tế (Bác sĩ, Điều dưỡng)", "Chuyên môn", "chuyên môn"):
        assert map_form_rows(HEADERS, [_row(block)])[0].position == "Điều dưỡng/KTV/Hộ sinh"
    for block in ("Khối Phi Y tế (Hành chính)", "Hỗ trợ", "", "Khác"):
        record = map_form_rows(HEADERS, [_row(block)])[0]
        assert (record.position, record.job_title) == ("Phòng ban khác", "điều dưỡng nhi (tự do)")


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


def test_support_list_groups_filters_and_scores_by_department(tmp_path):
    from tests.test_candidate_domain_api import _client, _get
    rows = [_row(REAL_SUPPORT), _row(REAL_SUPPORT), _row(REAL_CLINICAL)]
    rows[1][4] = "kế toán viên (tự nhập)"
    rows[1][5] = "Phòng Kế toán - Tài chính"
    records = [{**record, "submitted_date": "2025-11-01"} for record in
        __import__("app.upload.form_mapping", fromlist=["serialize_records"]).serialize_records(
            map_form_rows(HEADERS, rows))]
    client, session, _data = _client(tmp_path, records)
    body = _get(client, session).json()
    assert body["facets"]["position"] == ["Phòng Kế toán - Tài chính", "Phòng ban khác",
        "Điều dưỡng/KTV/Hộ sinh"]
    picked = _get(client, session, position="Phòng Kế toán - Tài chính").json()["items"]
    assert [(item["position"], item["job_title"]) for item in picked] == [
        ("Phòng Kế toán - Tài chính", "kế toán viên (tự nhập)")]
    # The support default rule scores the department group; no free-text title is needed.
    assert picked[0]["fit"]["criteria"]


def test_saved_evaluations_still_match_support_applicants_after_regrouping():
    from app.upload.evaluation_store import _identity
    before = {"full_name": "A", "submitted_date": "2025-11-01", "position": "Lễ tân", "hospital": "H"}
    after = {**before, "position": "Phòng ban khác", "job_title": "Lễ tân"}
    assert _identity(after) == _identity(before)


def test_typed_request_finds_a_department_by_its_name():
    from app.ai.filter_intent import interpret
    context = {"positions": ["Phòng Kế toán - Tài chính", "Phòng CNTT"], "hospitals": []}
    assert interpret("kế toán trên 2 năm", context)["filters"] == {
        "position": "Phòng Kế toán - Tài chính", "years_min": 2}
