"""Acceptance coverage for the R4 candidate-list quick-view panel (Part of #127)."""

import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def test_app_javascript_parses():
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable; cannot check app.js syntax")
    result = subprocess.run(
        [node, "--check", str(STATIC / "app.js")], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr or result.stdout


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def _function(name: str) -> str:
    start = JS.index(f"function {name}")
    brace = JS.index("{", start)
    depth = 0
    for index in range(brace, len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            return JS[start:index + 1]
    raise AssertionError(f"Could not extract {name}")


def test_panel_controls_and_row_selection_are_accessible():
    parser = Tags()
    parser.feed(HTML)
    asides = [attrs for tag, attrs in parser.tags if tag == "aside"]
    assert any(item.get("aria-label") == "Xem nhanh ứng viên" for item in asides)
    assert 'quickViewClose.type = "button"' in JS
    assert 'quickViewClose.setAttribute("aria-label", "Đóng xem nhanh")' in JS
    render = _function("renderList")
    assert 'quickView.setAttribute("aria-label", `Xem nhanh ${item.name}`)' in render
    assert 'quickView.type = "button"' in render
    assert 'row.setAttribute("aria-selected", "false")' in render
    assert 'event.stopPropagation()' in render
    assert "min-height: 44px" in CSS and "#quick-view-close" in CSS


def test_panel_uses_encoded_detail_get_and_ignores_stale_responses():
    open_panel = _function("openQuickView")
    assert "const generation = ++quickViewGeneration" in open_panel
    assert "const code = encodeURIComponent(item.code)" in open_panel
    assert 'json(`/api/candidates/${code}?session_id=${uploadSessionId || ""}`)' in open_panel
    assert open_panel.count("generation !== quickViewGeneration") == 2
    assert "quick-view-status" in open_panel and "Không thể tải xem nhanh" in open_panel


def test_close_escape_focus_and_list_changes_close_panel():
    close = _function("closeQuickView")
    load = _function("loadCandidates")
    assert "quickViewTrigger.focus()" in close
    assert 'byId("candidate-quick-view").hidden = true' in close
    assert 'event.key === "Escape"' in JS
    assert 'byId("quick-view-heading").focus()' in JS
    assert "closeQuickView(false);" in load
    assert 'byId("quick-view-close").addEventListener("click"' in JS


def test_stored_ai_and_adjacent_missing_ai_states_are_read_only():
    render = _function("renderQuickView")
    assert "if (item.ai_result)" in render
    assert 'item.ai_result.summary' in render and 'item.ai_result.created_at' in render
    assert "Kết quả AI lúc" in render and "Chưa có kết quả AI" in render
    assert 'item.cv_evaluation || "Chưa đánh giá"' in render
    assert "fit.criteria" in render and "criterion.status" in render
    assert 'byId("quick-view-profile").href = `#${candidateHash(item.code)}`' in render
    assert "fetch(" not in render and "/analyze" not in render and "aiSend" not in render
    assert "select" not in HTML[HTML.index('id="candidate-quick-view"'):HTML.index("</aside>", HTML.index('id="candidate-quick-view"'))]


def test_api_text_is_rendered_without_html_parsing():
    panel_code = _function("renderQuickView") + _function("openQuickView")
    assert "innerHTML" not in JS
    assert ".textContent" in panel_code
    assert "replaceChildren" in panel_code
    assert re.search(r'return make\("li", `\$\{symbol\}', panel_code)


def test_panel_breakpoints_keep_mobile_and_narrow_desktop_layouts():
    assert "@media (min-width: 1181px)" in CSS
    assert "clamp(360px, 30vw, 420px)" in CSS
    assert "@media (min-width: 861px) and (max-width: 1180px)" in CSS
    assert re.search(r"@media \(min-width: 861px\) and \(max-width: 1180px\).*?"
                     r"grid-template-columns: minmax\(0, 1fr\)", CSS, re.S)
    mobile = CSS[CSS.index("@media (max-width: 860px)"):]
    assert ".quick-view-button" in mobile and ".candidate-quick-view" in mobile
    assert "display: none" in mobile
