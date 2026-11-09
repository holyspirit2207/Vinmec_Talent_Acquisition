from tests.synthetic_fixture import baseline_sheet, edge_case_sheet


def test_baseline_shape_and_counts():
    fixture = baseline_sheet()
    candidates = [row for row in fixture["rows"] if not row["is_placeholder"]]
    placeholders = [row for row in fixture["rows"] if row["is_placeholder"]]
    assert fixture["synthetic_only"] is True
    assert len(fixture["columns"]) == 36
    assert [row["candidate_code"] for row in candidates] == ["SYN-001", "SYN-002", "SYN-003", "SYN-004"]
    assert len(placeholders) == 5
    assert [len(row["attachments"]) for row in candidates] == [2, 1, 1, 6]


def test_edge_cases_are_present():
    edges = edge_case_sheet()["edge_cases"]
    text = repr(edges)
    for expected in ("duplicate", "DISCUSSION_FILE", "LINK", "SHEET_FILE", "../cv.pdf", "900719925474099312345678901234567890", "0012345678", "placeholder_attachment"):
        assert expected in text


def test_raw_and_display_values_are_separate_and_leading_zero_survives():
    cell = baseline_sheet()["rows"][0]["cells"][16]
    assert cell["raw_value"] == "0012345601"
    assert cell["display_value"] == "0012345601"
