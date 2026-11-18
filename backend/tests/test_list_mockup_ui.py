"""Acceptance coverage for the approved 2026 list mockup (Part of #127)."""

from pathlib import Path
import re


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def test_evaluation_tabs_have_counts_pressed_state_and_select_sync():
    assert '["evaluation", "dat", "Đã đánh giá", "dat"]' in JS
    assert '["evaluation", "chua_danh_gia", "Chưa đánh giá", "chua_danh_gia"]' in JS
    assert 'control.setAttribute("aria-pressed"' in JS
    assert 'byId("evaluation").value = control.dataset.evaluation' in JS
    assert 'evaluationParams.delete("cv_evaluation")' in JS
    assert "evaluated.total" in JS and "unevaluated.total" in JS


def test_sort_headers_toggle_and_sync_with_existing_select():
    assert '<th scope="col">Kinh nghiệm</th>' in HTML
    assert '<th scope="col">% đáp ứng</th>' in HTML
    assert '[2, "years", "Kinh nghiệm"]' in JS
    assert '[4, "fit", "% đáp ứng"]' in JS
    assert 'value="years_desc"' in HTML and 'value="years_asc"' in HTML
    assert 'heading.setAttribute("aria-sort", direction)' in JS
    assert 'byId("fit-sort").value === `${field}_desc`' in JS
    assert 'updateSortHeadings();' in JS


def test_row_criteria_strip_and_caption_legend_have_text_alternatives():
    assert 'legend.setAttribute("aria-label", "Chú giải tiêu chí")' in JS
    for label in ("Đạt", "Chưa đạt", "Chưa rõ"):
        assert label in JS
    assert 'fitStrip.setAttribute("role", "img")' in JS
    assert 'fitStrip.setAttribute("aria-label"' in JS
    assert '[["met", fit.met], ["not_met", notMet], ["unknown", fit.unknown]]' in JS


def test_panel_open_table_fits_and_keeps_action_column_visible():
    desktop = CSS[CSS.index("@media (min-width: 1181px)"):CSS.index("@media (min-width: 861px)")]
    assert "table-layout: fixed" in desktop and "overflow-x: hidden" in desktop
    assert "th:nth-child(8)" not in desktop and "td:nth-child(8)" not in desktop
    assert re.search(r"\.candidate-list-layout\.panel-open th:first-child,[\s\S]+?min-width:\s*0", desktop)


def test_phone_breakpoint_retains_original_table_layout():
    mobile = CSS[CSS.index("@media (max-width: 860px)"):]
    assert ".list-caption" in mobile
    assert "position: absolute" in mobile and "clip: rect(0, 0, 0, 0)" in mobile
