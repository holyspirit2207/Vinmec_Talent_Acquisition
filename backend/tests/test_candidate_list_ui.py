import re
import subprocess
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


def test_candidate_shell_and_exact_navigation_copy():
    for text in ("Vinmec Talent Acquisition", "Ứng viên", "Vị trí tuyển dụng"):
        assert text in HTML
    assert 'aria-current="page"' in HTML
    nav = HTML[HTML.index('<nav id="primary-nav"'):HTML.index("</nav>")]
    assert "Sắp có" not in nav and 'aria-disabled="true"' not in nav


def test_table_has_approved_fit_column_and_no_row_menu():
    parser = Tags()
    parser.feed(HTML)
    headings = [attrs for tag, attrs in parser.tags if tag == "th"]
    assert len(headings) == 11
    assert "AI ước tính" in HTML
    assert all(item.get("scope") == "col" for item in headings)
    assert "row-menu" not in HTML + JS


def test_banners_and_source_strip_are_permanent():
    assert "Không có xác thực" in HTML and "Dữ liệu thật" in HTML
    assert 'id="real-data-banner"' in HTML and 'id="source-counts"' in HTML
    assert "updated-at" in JS and "/api/candidates" in JS


def test_safe_dom_rendering_and_no_sensitive_fields():
    assert "innerHTML" not in JS
    assert "textContent" in JS and "createElement" in JS
    outside_profile = JS[:JS.index("const formAnswerGroups")] + JS[
        JS.index("function selectDetailSummaryTab"):]
    for field in ("phone", "email", "address", "date_of_birth", "identity"):
        assert field not in outside_profile.lower()


def test_dialog_accessibility_and_existing_upload_routes():
    assert 'role="dialog"' in HTML and 'aria-modal="true"' in HTML
    for route in ('"/api/uploads"', '"DELETE"', 'route: "sheet"', 'route: "attachments"'):
        assert route in JS
    for marker in ("Escape", "shiftKey", "restoreFocus", "trapDialogFocus"):
        assert marker in JS


def test_filters_paging_and_empty_action():
    for marker in ("q", "position", "doc-status", "evaluation", "pageSize", "empty-action"):
        assert marker in HTML + JS
    assert "aria-live" in HTML


def test_advanced_filters_are_accessible_collapsed_and_vietnamese():
    assert 'id="advanced-filter-panel" class="card advanced-filter-panel" hidden' in HTML
    assert 'aria-controls="advanced-filter-panel"' in HTML
    for marker in ("Thêm bộ lọc (0)", "Xoá bộ lọc", "Trường học", "Chuyên ngành",
            "Bằng cấp", "Bệnh viện", "Kênh tuyển dụng", "Hình thức làm việc",
            "Chứng chỉ hành nghề", "Số năm kinh nghiệm", "Có thể nhận việc trước ngày"):
        assert marker in HTML
    assert 'setAttribute("aria-expanded"' in JS


def test_advanced_filters_use_repeatable_server_queries_and_reset():
    assert "params.append(key, value)" in JS
    for key in ("school", "major", "degree", "hospital", "channel", "work_type",
            "certificate", "years_min", "years_max", "available_by"):
        assert f'"{key}"' in JS
    assert "activeAdvancedFilterCount" in JS and "resetCandidateFilters()" in JS


def test_advanced_panel_has_narrow_width_overflow_protection():
    assert "@media (max-width: 1270px)" in CSS
    assert "grid-template-columns: repeat(2, minmax(0, 1fr))" in CSS
    assert "overflow-x: clip" in CSS


def test_empty_action_is_idempotent_and_removed_for_populated_results():
    harness = r'''
class Node {
  constructor() { this.children = []; this.options = this.children; this.classList = { toggle() {} }; }
  append(...items) { for (const item of items) { item.parentNode = this; this.children.push(item); } }
  replaceChildren(...items) { this.children = []; this.options = this.children; this.append(...items); }
  removeChild(item) { this.children = this.children.filter((child) => child !== item); }
  addEventListener() {}
  setAttribute() {}
}
const elements = Object.fromEntries(
  ["candidate-rows", "range", "result-count", "empty-state", "pager", "position",
    "school", "major", "degree", "hospital", "channel", "work-type", "gender"]
    .map((id) => [id, new Node()])
);
elements.position.append(new Node());
const document = {
  createElement: () => new Node(),
  getElementById: (id) => id === "empty-action"
    ? elements["empty-state"].children.find((item) => item.id === id) || null
    : elements[id]
};
const byId = (id) => document.getElementById(id);
const make = () => new Node();
const button = (_text, id) => Object.assign(new Node(), { id });
const openDialog = () => {};
const cell = () => {};
const chip = () => new Node();
const selectRow = () => {};
const selectedValues = () => [];
const updateFacetSummary = () => {};
for (const id of ["school", "major", "degree", "hospital", "channel", "work-type", "gender"]) {
  elements[id].closest = () => ({ hidden: false });
}
'''
    start = JS.index("function renderList(data)")
    depth = 0
    end = None
    for index in range(JS.index("{", start), len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            end = index + 1
            break
    render_list = JS[start:end]
    cases = r'''
const empty = { items: [], total: 0, page: 1, page_size: 25, facets: { position: [] } };
renderList(empty);
renderList(empty);
if (elements["empty-state"].children.filter((item) => item.id === "empty-action").length !== 1) process.exit(1);
renderList({
  items: [{ name: "Ứng viên", code: "UV-001", position: "Bác sĩ", years_experience: 2,
    file_count: 1, doc_status: "du_ho_so", cv_evaluation: "dat" }],
  total: 1, page: 1, page_size: 25, facets: { position: [] }
});
if (elements["empty-state"].children.some((item) => item.id === "empty-action")) process.exit(2);
'''
    result = subprocess.run(["node", "-e", harness + render_list + cases], check=False)
    assert result.returncode == 0


def test_mobile_cards_no_page_overflow_and_targets():
    assert "@media (max-width: 860px)" in CSS
    assert "display: grid" in CSS and "min-height: 44px" in CSS
    assert "overflow-x: clip" in CSS and "dataset.label" in JS


def luminance(colour):
    channels = [int(colour[index:index + 2], 16) / 255 for index in (1, 3, 5)]
    channels = [
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in channels
    ]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast(foreground, background):
    light, dark = sorted((luminance(foreground), luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def test_required_primary_and_chip_pairs_have_computed_contrast():
    pairs = (
        ("#ffffff", "#0a5f6b"),
        ("#0b6e63", "#e3f6f3"),
        ("#7a4200", "#fcebd3"),
        ("#4f5d60", "#eef2f6"),
        ("#073f47", "#e3f0f1"),
    )
    for foreground, background in pairs:
        assert (foreground in CSS.lower() or foreground == "#ffffff" and "#fff" in CSS.lower())
        assert background in CSS.lower()
        assert contrast(foreground, background) >= 4.5
    assert "system-ui" in CSS
    assert not re.search(r"https?://|@import", HTML + CSS + JS)


def test_skip_link_reduced_motion_and_full_tab_path():
    assert HTML.index("skip-link") < HTML.index("no-auth")
    assert 'lang="vi"' in HTML and ":focus-visible" in CSS
    assert "prefers-reduced-motion" in CSS
    assert HTML.count('tabindex="0"') >= 5
    assert 'id="safety-notice-toggle"' in HTML and 'event.key === "Escape"' in JS
    assert 'class="real-data" role="note"' in HTML
    assert "row.tabIndex = 0" in JS and 'row.setAttribute("aria-label"' in JS
    assert "#pager button" in CSS and "selectRow(row)" in JS


def test_delete_session_restores_complete_upload_and_session_state():
    assert 'for (const id of ["sheet-file", "attachment-files", "attachment-folder"])' in JS
    for marker in (
        'byId("unmatched-attachments").replaceChildren()',
        'byId("unmatched-section").hidden = true',
        'byId("upload-badge").textContent = "Chưa có phiên"',
        'byId("delete-upload").hidden = true',
        "clearUploadError()",
        "resetCandidateFilters()",
    ):
        assert marker in JS
    assert "Đã xoá phiên và toàn bộ tệp đã tải lên." in JS


def test_saved_uploads_have_truthful_retention_open_and_confirmed_delete_ui():
    for marker in ('id="saved-uploads"', 'id="saved-upload-list"',
            "Đã lưu · giữ đến khi bạn xoá", "loadSavedUploads", "applicant_count"):
        assert marker in HTML + JS
    assert JS.count("Xác nhận xoá vĩnh viễn") >= 2
    assert "Tệp tải lên tạm thời trên máy này" in HTML
    assert "Bộ hồ sơ giả lập này đã lưu trong cơ sở dữ liệu" in JS
    assert "vì chưa được xác minh là dữ liệu giả lập" in JS
    assert "Tạm thời · chưa xác minh dữ liệu giả lập" in JS


def test_starting_upload_does_not_delete_saved_session_and_resets_confirmation():
    assert "uploadSessionId && !currentUploadSaved && !await deleteUploadSession()" in JS
    assert JS.index("resetDeleteConfirmation();", JS.index("async function startUpload")) \
        < JS.index("deleteUploadSession()", JS.index("async function startUpload"))
    armed = re.search(r'remove\.dataset\.(\w+) = "true"', JS).group(1)
    reset = re.search(r'control\.dataset\.(\w+) = "false"', JS).group(1)
    assert armed == reset == "deleteConfirmed"
    assert "remove.dataset.confirmed" not in JS
    assert "data-delete-confirmed='true'" in JS
    row_delete = JS[JS.index('const remove = button("Xoá"'):JS.index("remove.dataset.deleteAction")]
    assert row_delete.index("resetDeleteConfirmation()") < row_delete.index(
        'remove.dataset.deleteConfirmed = "true"')
    assert 'event.target.id !== "delete-upload"' in JS


def test_update_time_only_follows_successful_upload_and_retention_is_separate():
    assert 'id="updated-at" hidden' in HTML
    assert "Tự xoá sau 60 phút không dùng" in HTML
    assert "updated.hidden = !showUpdatedTime" in JS
    assert "renderUploadResult(result, true)" in JS
    assert ".then((data) => renderUploadResult(data, false))" in JS
    assert 'setSource();' in JS


def test_upload_attachment_and_export_continuity():
    for marker in (
        'accept=".xlsx"',
        'accept=".pdf,.docx" multiple',
        "webkitdirectory",
        "renderUploadResult",
        "unmatched_attachments",
        'start("/api/ui/jobs")',
        "setTimeout(poll, 1000)",
        "/retry",
        "/download",
        'json("/api/ui/sources")',
        "job.real_data",
    ):
        assert marker in HTML + JS
    for message in (
        "Chỉ chấp nhận bảng tính XLSX và hồ sơ PDF hoặc DOCX.",
        "Tệp tải lên vượt giới hạn cho phép.",
        "Phiên tải lên không còn tồn tại.",
    ):
        assert message in JS


def test_legacy_export_safe_fields_remain():
    for marker in (
        "candidate_code",
        "attachment_count",
        "item.status",
        'body: path.endsWith("/jobs")',
    ):
        assert marker in JS
    assert 'id="unmatched-section"' in HTML


def test_static_sources_are_conventionally_formatted():
    for name in ("index.html", "app.css", "app.js"):
        lines = (STATIC / name).read_text().splitlines()
        long_lines = [line for line in lines if len(line) > 120]
        if name == "index.html":
            assert long_lines == [line for line in lines if 'class="no-auth" role="note"' in line]
        else:
            assert not long_lines, name
        assert len(lines) > 100, name
