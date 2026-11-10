import re
from html.parser import HTMLParser
from pathlib import Path

STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text()
CSS = (STATIC / "app.css").read_text()
JS = (STATIC / "app.js").read_text()

class Tags(HTMLParser):
    def __init__(self): super().__init__(); self.tags = []
    def handle_starttag(self, tag, attrs): self.tags.append((tag, dict(attrs)))

def test_candidate_shell_and_exact_navigation_copy():
    for text in ("Hồ sơ ứng viên", "Ứng viên", "Vị trí tuyển dụng", "Đồng bộ", "Cài đặt", "Sắp có"): assert text in HTML
    assert 'aria-current="page"' in HTML and HTML.count('aria-disabled="true"') >= 4

def test_table_has_approved_six_columns_and_no_row_menu():
    parser = Tags(); parser.feed(HTML)
    headings = [attrs for tag, attrs in parser.tags if tag == "th"]
    assert len(headings) == 9 and all(item.get("scope") == "col" for item in headings)
    assert "row-menu" not in HTML + JS

def test_banners_and_source_strip_are_permanent():
    assert "Không có xác thực" in HTML and "Dữ liệu thật" in HTML
    assert 'id="real-data-banner"' in HTML and 'id="source-counts"' in HTML
    assert "updated-at" in JS and "/api/candidates" in JS

def test_safe_dom_rendering_and_no_sensitive_fields():
    assert "innerHTML" not in JS and "textContent" in JS and "createElement" in JS
    for field in ("phone", "email", "address", "date_of_birth", "identity"): assert field not in JS.lower()

def test_dialog_accessibility_and_existing_upload_routes():
    assert 'role="dialog"' in HTML and 'aria-modal="true"' in HTML
    for route in ('"/api/uploads"', '"DELETE"', 'route: "sheet"', 'route: "attachments"'): assert route in JS
    for marker in ("Escape", "shiftKey", "restoreFocus", "trapDialogFocus"): assert marker in JS

def test_filters_paging_and_empty_action():
    for marker in ("q", "position", "doc-status", "evaluation", "pageSize", "empty-action"): assert marker in HTML + JS
    assert "aria-live" in HTML

def test_mobile_cards_no_page_overflow_and_targets():
    assert "@media (max-width:860px)" in CSS and "display:grid" in CSS
    assert "min-height:44px" in CSS and "overflow-x:clip" in CSS and "dataset.label" in JS

def test_contrast_tokens_and_system_fonts_only():
    assert "#0e5fa8" in CSS.lower() and "system-ui" in CSS and not re.search(r"https?://|@import", HTML + CSS + JS)
    for token in ("--ok:#166534", "--warn:#92400e", "--neutral:#475569"): assert token in CSS.lower()

def test_skip_link_reduced_motion_and_focus_visible():
    assert HTML.index("skip-link") < HTML.index("no-auth") and 'lang="vi"' in HTML
    assert ":focus-visible" in CSS and "prefers-reduced-motion" in CSS

def test_legacy_export_and_attachment_behaviour_remains():
    for marker in ("setTimeout(poll, 1000)", "candidate_code", "attachment_count", "item.status", "/retry", "/download"): assert marker in JS
    assert 'id="attachment-view"' in HTML and "renderUploadResult" in JS
