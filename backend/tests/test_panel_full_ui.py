"""Acceptance coverage for the full candidate-list panel (Part of #127)."""

import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def _function(name: str) -> str:
    start = JS.index(f"function {name}")
    brace = JS.index("{", start)
    depth = 0
    for index in range(brace, len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            return JS[start:index + 1]
    raise AssertionError(f"Could not extract {name}")


def test_row_click_keyboard_arrows_and_default_selection_open_panel():
    render = _function("renderList")
    assert "row.tabIndex = 0" in render
    assert 'row.setAttribute("aria-selected", "false")' in render
    assert 'event.target.closest("a, button")' in render
    assert 'event.key === "Enter" || event.key === " "' in render
    assert 'event.key === "ArrowUp" || event.key === "ArrowDown"' in render
    assert "next.focus()" in render
    assert 'openQuickView(data.items[0], body.children[0], body.children[0])' in render
    assert 'if (typeof openQuickView !== "function")' in render
    assert 'tbody tr[aria-selected="true"] td' in CSS


def test_panel_is_sticky_only_above_1180_and_list_columns_shrink():
    desktop = CSS[CSS.index("@media (min-width: 1181px)"):
                  CSS.index("@media (min-width: 861px) and (max-width: 1180px)")]
    assert re.search(r"\.candidate-quick-view\s*\{[^}]*position:\s*sticky;[^}]*"
                     r"top:\s*16px;[^}]*max-height:\s*calc\(100vh - 32px\);[^}]*"
                     r"overflow-y:\s*auto", desktop, re.S)
    assert "grid-template-columns: minmax(0, 1fr) clamp(360px, 30vw, 420px)" in desktop
    assert "th:nth-child(3)" in desktop and "th:nth-child(6)" in desktop
    narrow = CSS[CSS.index("@media (min-width: 861px) and (max-width: 1180px)"):
                 CSS.index("table {")]
    assert "grid-template-columns: minmax(0, 1fr)" in narrow
    assert "position: static" in narrow


def test_panel_contains_mockup_sections_and_hides_optional_missing_data():
    render = _function("renderQuickView")
    for text in ("Tham khảo, không phải quyết định tuyển dụng.", "TÓM TẮT AI",
                 "Điểm mạnh", "Còn thiếu / chưa rõ", "AI ƯỚC TÍNH PHÙ HỢP",
                 "TIÊU CHÍ CƠ BẢN", "ĐÁNH GIÁ CỦA NHÂN SỰ",
                 "Mở hồ sơ đầy đủ", "Xem CV"):
        assert text in HTML
    assert 'byId("quick-view-verify").hidden = true' in render
    assert 'byId("quick-view-notes").hidden = true' in render
    assert 'aiFitSection.hidden = aiFit.percent === null || aiFit.percent === undefined' in render
    assert 'cvLink.hidden = !cv' in render
    assert 'byId("quick-view-ai-summary").textContent = "Chưa có kết quả AI"' in render
    assert "/analyze" not in render


def test_panel_renders_existing_detail_fields_without_html_parsing():
    render = _function("renderQuickView")
    assert "item.khoi" in render
    assert "fit.criteria" in render and "criterion.reason" in render
    assert "item.ai_result.notes" in render
    assert "notes.verify" in render and "notes.strengths" in render and "notes.gaps" in render
    assert 'file.bucket === "cv"' in render and "mode=preview" in render
    assert "innerHTML" not in JS
    assert "textContent" in render and "replaceChildren" in render and "make(" in render


def test_generation_guard_remains_for_adjacent_fast_row_selections():
    open_panel = _function("openQuickView")
    assert "const generation = ++quickViewGeneration" in open_panel
    assert open_panel.count("generation !== quickViewGeneration") == 2
