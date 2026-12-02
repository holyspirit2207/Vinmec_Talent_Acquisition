"""Default rules give no points for uploaded files: files never change a default score or level."""

import itertools
from pathlib import Path

from app.upload.completeness import load_rules
from app.upload.fit_basic import calculate_fit

LICENCE = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"
FILE_SETS = ((), ("CV.pdf",), ("CV.pdf", "Bang cap.pdf", "Chung chi hanh nghe.pdf"),
    ("Bang cap.pdf", "Thu gioi thieu.pdf", "Giay kham suc khoe.pdf"))


def test_default_rules_have_no_document_criteria_and_weights_total_100(tmp_path):
    rules = load_rules(tmp_path)
    for name, rule in rules["blocks"].items():
        criteria = rule.get("fit_criteria", ())
        assert all(item.get("kind") != "document" for item in criteria), name
        if criteria:
            assert sum(item["weight"] for item in criteria) == 100, name


def test_files_never_change_a_default_score_or_level(tmp_path):
    rules = load_rules(tmp_path)
    for name, rule in rules["blocks"].items():
        for years, degree, licence in itertools.product((None, 0, 2, 8), ("", "Cao đẳng", "Đại học"),
                ("", "Tôi đã có CCHN", "Tôi chưa có CCHN")):
            record = {"submitted_date": "2025-11-01", "experience_summary": "",
                "experience_years": years, "highest_degree": degree, "major": "Điều dưỡng",
                "practising_certificate": None, "form_answers": {LICENCE: licence}}
            results = {(calculate_fit(record, rule, files, known).percent,
                calculate_fit(record, rule, files, known).level)
                for files in FILE_SETS for known in (True, False)}
            assert len(results) == 1, (name, years, degree, licence, results)


def test_positions_help_says_a_file_criterion_changes_the_score():
    html = (Path(__file__).parents[1] / "app" / "web" / "static" / "index.html").read_text(encoding="utf-8")
    help_card = html[html.index('id="rules-help-heading"'):html.index("</section>", html.index('id="rules-help-heading"'))]
    assert "Quy định\n                  mặc định không cộng điểm theo tệp" in help_card
    assert "<strong>sẽ làm thay đổi điểm</strong>" in help_card
