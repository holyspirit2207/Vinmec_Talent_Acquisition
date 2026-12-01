import re
from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text()
CSS = (STATIC / "app.css").read_text()
JS = (STATIC / "app.js").read_text()


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_list_has_one_merged_document_column():
    assert '<th scope="col">Hồ sơ</th>' in HTML
    assert HTML.count('<th scope="col">Hồ sơ</th>') == 1
    assert '<th scope="col">Cần làm</th>' not in HTML
    assert '<th scope="col">Tài liệu</th>' not in HTML


def test_basic_fit_column_controls_advisory_and_hash_state_are_present():
    for marker in ('<th scope="col">Mức phù hợp</th>', 'id="fit-sort"', 'id="min-fit"',
            'id="max-fit"', "chỉ để tham khảo, không loại ứng viên nào; người tuyển dụng quyết định",
            'params.set("sort"', 'params.set("min_fit"', 'params.set("max_fit"',
            'params.append("fit_level"', "history.replaceState", "restoreFitState()"):
        assert marker in HTML + JS
    assert 'cell(row, "Mức phù hợp", fitValue)' in JS


def test_fit_controls_are_labelled_native_keyboard_controls():
    parser = Tags()
    parser.feed(HTML)
    selects = {attrs.get("id") for tag, attrs in parser.tags if tag == "select"}
    inputs = {attrs.get("id"): attrs for tag, attrs in parser.tags if tag == "input"}
    assert "fit-sort" in selects
    assert inputs["min-fit"]["type"] == inputs["max-fit"]["type"] == "number"
    assert 'label for="fit-sort"' in HTML and 'label for="min-fit"' in HTML
    assert 'label for="max-fit"' in HTML


def test_document_summary_uses_merged_fields_exactly():
    for field in ("item.doc_done", "item.doc_total", "item.needs"):
        assert field in JS
    assert 'cell(row, "Cần làm"' not in JS


def test_document_summary_has_fixed_vietnamese_states():
    for text in ('make("span", "Đủ hồ sơ", "ok")',
                 'make("span", `Thiếu ${missing.join(", ")}`, "warn")',
                 'make("span", "Chưa có quy định", "neutral")'):
        assert text in JS
    assert "if (total === 0)" in JS


def test_needs_use_complete_contract_vocabulary():
    expected = {
        "cv": "CV",
        "degree": "Bằng tốt nghiệp",
        "practising_certificate": "Chứng chỉ hành nghề",
        "health_certificate": "Giấy khám sức khỏe",
        "recommendation_letter": "Thư giới thiệu",
    }
    for code, label in expected.items():
        assert f'["{code}", "{label}"]' in JS


def test_unknown_need_has_neutral_fallback_and_is_not_echoed():
    assert 'documentLabels.get(code) || "Cần xem thủ công"' in JS
    assert "make(\"span\", code" not in JS
    assert ".textContent = code" not in JS


def test_quick_filters_have_fixed_labels_and_api_count_keys():
    parser = Tags()
    parser.feed(HTML)
    assert any(attrs.get("id") == "quick-filters" for _, attrs in parser.tags)
    for status, label, key in (
        ('""', "Tất cả", "all"),
        ('"du_ho_so"', "Đủ hồ sơ", "du_ho_so"),
        ('"can_bo_sung"', "Cần bổ sung", "can_bo_sung"),
    ):
        assert f'[{status}, "{label}", "{key}"]' in JS
    assert 'control.type = "button"' in JS


def test_quick_filter_counts_are_copied_from_response():
    assert "const counts = data.counts" in JS
    assert "count.textContent = String(counts[count.dataset.count])" in JS
    assert not re.search(r"counts\.[a-z_]+\s*[+\-]=|reduce\([^)]*counts", JS)


def test_quick_filters_use_existing_doc_status_filter():
    assert 'byId("doc-status").value = control.dataset.docStatus' in JS
    assert '["doc-status", "doc_status"]' in JS
    assert "loadCandidates();" in JS


def test_quick_filter_active_state_is_announced():
    assert 'control.setAttribute("aria-selected"' in JS
    assert '.quick-filters button[aria-selected="true"]' in CSS


def test_existing_search_paging_and_order_are_preserved():
    assert 'byId("q").addEventListener("input"' in JS
    # A compact pager: 14,000 applicants are 560 pages, so no button per page.
    assert 'button("‹ Trước", "page-previous"' in JS and 'button("Sau ›", "page-next"' in JS
    assert "`Trang ${data.page} / ${pages}`" in JS
    assert "currentCandidateItems = data.items;" in JS
    assert "for (const [index, item] of data.items.entries())" in JS
    assert "currentCandidateItems.findIndex" in JS


def test_rows_keep_keyboard_navigation_and_safe_dom():
    assert "row.tabIndex = 0" in JS
    assert 'event.key === "Enter"' in JS
    assert 'row.setAttribute("aria-label"' in JS
    assert "innerHTML" not in JS
    assert "textContent" in JS and "setAttribute" in JS


def test_labels_focus_banner_empty_and_narrow_states_remain():
    assert 'aria-label="Lọc nhanh tình trạng hồ sơ"' in HTML
    assert 'class="no-auth" role="note"' in HTML
    assert 'id="empty-state"' in HTML
    assert ":focus-visible" in CSS
    assert "@media (max-width: 860px)" in CSS
