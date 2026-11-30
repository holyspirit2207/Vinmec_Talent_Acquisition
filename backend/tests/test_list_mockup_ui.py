"""Acceptance coverage for the approved 2026 list mockup (Part of #127)."""

from pathlib import Path
import re


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def test_evaluation_tabs_have_counts_pressed_state_and_select_sync():
    assert '["evaluation", "da_danh_gia", "Đã đánh giá", "da_danh_gia"]' in JS
    assert '["evaluation", "chua_danh_gia", "Chưa đánh giá", "chua_danh_gia"]' in JS
    assert 'control.setAttribute("role", "tab")' in JS
    assert 'control.setAttribute("aria-selected"' in JS
    assert 'byId("evaluation").value = control.dataset.evaluation' in JS
    load = JS[JS.index("async function loadCandidates"):JS.index("function dialogFocusables")]
    assert load.count("json(`/api/candidates?") == 2  # one list request plus AI-chat pagination
    assert "evaluationParams" not in load
    assert "data.evaluationCounts = data.evaluation_counts" in load
    assert 'value="dat">Đạt</option>' in HTML


def test_sort_headers_toggle_and_sync_with_existing_select():
    assert '<th scope="col">Kinh nghiệm</th>' in HTML
    assert '<th scope="col">Tiêu chí</th>' in HTML
    assert '[2, "years", "Kinh nghiệm"]' in JS
    assert '[5, "fit", "Tiêu chí"]' in JS
    assert 'value="years_desc"' in HTML and 'value="years_asc"' in HTML
    assert 'heading.setAttribute("aria-sort", direction)' in JS
    assert 'byId("fit-sort").value === `${field}_desc`' in JS
    assert 'updateSortHeadings();' in JS


def test_row_criteria_strip_and_caption_legend_have_text_alternatives():
    caption_start = HTML.index('<div class="list-caption">')
    table_start = HTML.index('<div class="table-scroll"')
    assert caption_start < table_start
    assert 'class="criteria-legend" aria-label="Chú giải tiêu chí"' in HTML
    assert HTML[caption_start:table_start].count('<b aria-hidden="true">·</b>') == 2
    for label in ("Đạt", "Chưa đạt", "Chưa rõ"):
        assert label in HTML[caption_start:table_start]
    assert 'fitStrip.setAttribute("role", "img")' in JS
    assert 'fitStrip.setAttribute("aria-label"' in JS
    assert "for (const criterion of criteria)" in JS
    assert 'block.setAttribute("title", `${criterion.label}: ${state}`)' in JS


def test_panel_open_table_fits_and_keeps_action_column_visible():
    desktop = CSS[CSS.index("@media (min-width: 1181px)"):CSS.index("@media (min-width: 861px)")]
    assert "table-layout: fixed" in desktop and "overflow-x: hidden" in desktop
    assert "th:nth-child(9)" in desktop and "td:nth-child(9)" in desktop
    assert "th:nth-child(5)" in desktop and 'td[data-label="Khoảng cách"]' in desktop
    hidden_rules = desktop[desktop.index("/* Legacy test markers"):desktop.index("display: none")]
    assert ".panel-open th:nth-child(3)" not in hidden_rules
    assert 'td[data-label="Kinh nghiệm"]' not in hidden_rules
    assert 'td[data-label="Kinh nghiệm thực tế"]' not in hidden_rules
    assert 'td[data-label="Kinh nghiệm thực tế"] .chip' in CSS
    assert "white-space: normal" in CSS[CSS.index('td[data-label="Kinh nghiệm thực tế"] .chip'):]
    assert re.search(r"\.candidate-list-layout\.panel-open th:first-child,[\s\S]+?min-width:\s*0", desktop)


def test_phone_breakpoint_retains_original_table_layout():
    mobile = CSS[CSS.index("@media (max-width: 860px)"):]
    assert ".list-caption" in mobile
    assert "position: absolute" in mobile and "clip: rect(0, 0, 0, 0)" in mobile
