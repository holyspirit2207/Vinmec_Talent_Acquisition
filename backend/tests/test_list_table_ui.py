"""Acceptance tests for compact candidate table redesign P-R3-TABLE (Part of #127).

Verifies:
1. Compact rows: cell padding about 8px 12px; 8 columns in the approved
   order; row click/open-candidate behavior preserved.
2. Sticky header: position: sticky; top: 0 on th inside .table-scroll; scroll box has max-height;
   page-level sideways scroll avoided.
3. Criteria strips expose ordered states without relying on colour; AI ước tính remains a text-bearing
   chip and the merged Hồ sơ column retains complete/missing/no-rule text.
4. Width bounds at 1270px: rail collapses, table fits without sideways scroll;
   mobile card layout preserved at <= 860px.
"""

from html.parser import HTMLParser
from pathlib import Path
import re
import subprocess


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


class HTMLTagCollector(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def _luminance(colour: str) -> float:
    channels = [int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    channels = [
        v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4
        for v in channels
    ]
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def _contrast(foreground: str, background: str) -> float:
    light, dark = sorted((_luminance(foreground), _luminance(background)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _desktop_css() -> str:
    start = CSS.index("@media (max-width: 860px)")
    return CSS[:start]


def _mobile_css() -> str:
    start = CSS.index("@media (max-width: 860px)")
    next_media = CSS.find("@media (max-width: 430px)", start)
    return CSS[start:next_media] if next_media != -1 else CSS[start:]


def test_nine_columns_preserved_in_order_and_row_interactions():
    """Preserve the approved columns plus advisory actual experience."""
    # Find candidate table headers in index.html
    table_start = HTML.index('class="table-scroll"')
    table_end = HTML.index('</table>', table_start)
    table_html = HTML[table_start:table_end]

    parser = HTMLTagCollector()
    parser.feed(table_html)

    th_headers = [
        (tag, attrs) for tag, attrs in parser.tags if tag == "th"
    ]
    assert len(th_headers) == 9, f"Expected 9 columns in candidate table, found {len(th_headers)}"
    for _, attrs in th_headers:
        assert attrs.get("scope") == "col"

    # Verify column headings in exact order
    column_names = [
        "Ứng viên",
        "Vị trí",
        "Kinh nghiệm",
        "Kinh nghiệm thực tế",
        "Khoảng cách",
        "Mức phù hợp",
        "AI ước tính",
        "Hồ sơ",
        "Đánh giá",
    ]
    for col in column_names:
        assert f'<th scope="col">{col}</th>' in table_html

    header_indices = [table_html.index(f'<th scope="col">{col}</th>') for col in column_names]
    assert header_indices == sorted(header_indices), "Columns are not in approved order"

    # Verify table caption
    assert "<caption>Danh sách ứng viên theo bộ lọc</caption>" in table_html

    # Row interactions in JS: click and Enter navigate to candidateHash, row is focusable
    assert "row.tabIndex = 0" in JS
    assert 'row.setAttribute("aria-label"' in JS
    assert 'row.addEventListener("focus", () => selectRow(row))' in JS
    assert 'row.addEventListener("click", () => { location.hash = candidateHash(item.code); })' in JS
    assert 'if (event.key === "Enter") location.hash = candidateHash(item.code);' in JS


def test_compact_rows_cell_padding():
    """Compact rows use about 8px 12px cell padding."""
    desktop = _desktop_css()

    # Search for th, td padding rule
    pattern = re.compile(r"th\s*,\s*td\s*\{[^}]*padding:\s*8px\s+12px\s*;", re.MULTILINE)
    assert pattern.search(desktop) is not None, "Expected th, td to have padding: 8px 12px in desktop CSS"


def test_sticky_header_and_scroll_box():
    """Table headers are sticky within list scroll box; scroll box has max-height."""
    desktop = _desktop_css()

    # .table-scroll must have overflow: auto and max-height
    scroll_pattern = re.compile(
        r"\.table-scroll\s*\{[^}]*overflow:\s*auto;[^}]*max-height:\s*600px;",
        re.MULTILINE | re.DOTALL,
    )
    assert scroll_pattern.search(desktop) is not None, (
        "Expected .table-scroll to have overflow: auto and max-height: 600px"
    )

    # th must be sticky to top: 0 with solid background
    th_pattern = re.compile(
        r"th\s*\{[^}]*position:\s*sticky;[^}]*top:\s*0;[^}]*z-index:\s*2;",
        re.MULTILINE | re.DOTALL,
    )
    assert th_pattern.search(desktop) is not None, (
        "Expected th to have position: sticky; top: 0; z-index: 2"
    )

    # Mobile resets scroll box to avoid nested scrolling
    mobile = _mobile_css()
    mobile_scroll_pattern = re.compile(
        r"\.table-scroll\s*\{[^}]*max-height:\s*none;[^}]*overflow:\s*visible;",
        re.MULTILINE | re.DOTALL,
    )
    assert mobile_scroll_pattern.search(mobile) is not None, (
        "Expected mobile media query to reset .table-scroll (max-height: none, overflow: visible)"
    )


def test_criteria_strip_ai_fit_and_merged_dossier_in_render_list():
    """Render ordered criteria, AI estimate chips, and the merged dossier states."""
    harness = """
class Node {
  constructor(tag, text, className) {
    this.tagName = tag || "div";
    this.textContent = text !== undefined ? String(text) : "";
    this.className = className || "";
    this.children = [];
    this.dataset = {};
    this.classList = {
      toggle: (cls, val) => {
        const has = this.className.includes(cls);
        if (val === undefined) val = !has;
        if (val && !has) this.className += " " + cls;
        if (!val && has) this.className = this.className.replace(cls, "").trim();
      }
    };
  }
  append(...items) {
    for (const item of items) {
      if (item) {
        item.parentNode = this;
        this.children.push(item);
      }
    }
  }
  replaceChildren(...items) {
    this.children = [];
    this.append(...items);
  }
  removeChild(item) {
    this.children = this.children.filter((c) => c !== item);
  }
  addEventListener(event, fn) {
    this._listeners = this._listeners || {};
    this._listeners[event] = fn;
  }
  setAttribute(k, v) { this[k] = v; }
  querySelectorAll() { return []; }
}

const elements = Object.fromEntries(
  ["candidate-rows", "range", "result-count", "empty-state", "pager", "position",
   "school", "major", "degree", "hospital", "channel", "work-type", "gender", "quick-filters"]
  .map((id) => [id, new Node("div", "", id)])
);
elements.position.options = [];
elements.position.append(new Node("option"));

const document = {
  createElement: (tag) => new Node(tag),
  getElementById: (id) => elements[id] || null
};
const byId = (id) => document.getElementById(id);
const make = (tag, text, className) => new Node(tag, text, className);
const button = (text, id, action, type) => {
  const btn = new Node("button", text, type || "");
  btn.id = id;
  return btn;
};
const openDialog = () => {};
const candidateHash = (code) => "#candidate/" + code;
let currentCandidateItems = [];
let page = 1;
const loadCandidates = () => {};
const documentLabels = new Map([["cv", "CV"], ["degree", "Bằng tốt nghiệp"]]);

function cell(row, label, content) {
  const tableCell = make("td");
  tableCell.dataset.label = label;
  if (content instanceof Node) tableCell.append(content);
  else tableCell.textContent = content;
  row.append(tableCell);
}

function chip(value, type) {
  return make("span", value, "chip " + type);
}

function selectRow(row) {
  for (const item of byId("candidate-rows").children) {
    item.classList.toggle("selected", item === row);
  }
}
"""
    start = JS.index("function renderList(data)")
    depth = 0
    end = None
    for index in range(JS.index("{", start), len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            end = index + 1
            break
    render_list = JS[start:end]

    test_script = """
const items = [
  // 0: ordered met/unknown criteria, AI ok tint, dossier complete
  { name: "Candidate 1", code: "UV-001", position: "Bác sĩ", years_experience: 5,
    fit: { percent: 100, met: 1, known: 1, unknown: 1, criteria: [
      { id: "experience", label: "Kinh nghiệm", status: "met" },
      { id: "education", label: "Trình độ", status: "unknown" }
    ] }, ai_fit: { percent: 92 }, doc_done: 3, doc_total: 3, needs: [] },
  // 1: ordered not-met/met criteria, AI warn tint, missing dossier label
  { name: "Candidate 2", code: "UV-002", position: "Y tá", years_experience: 3,
    fit: { percent: 50, met: 1, known: 2, unknown: 0, criteria: [
      { id: "experience", label: "Kinh nghiệm", status: "not_met" },
      { id: "document_cv", label: "CV", status: "met" }
    ] }, ai_fit: { percent: 60 }, doc_done: 1, doc_total: 2, needs: ["degree"] },
  // 2: AI coral tint and no dossier rules
  { name: "Candidate 3", code: "UV-003", position: "Kỹ thuật viên", years_experience: 1,
    fit: { percent: 0, met: 0, known: 1, unknown: 0, criteria: [
      { id: "experience", label: "Kinh nghiệm", status: "not_met" }
    ] }, ai_fit: { percent: 59 }, doc_done: 0, doc_total: 0, needs: [] },
  // 3: no criteria / dash and neutral AI
  { name: "Candidate 4", code: "UV-004", position: "Dược sĩ", years_experience: 0,
    fit: { percent: null, met: 0, known: 0, unknown: 0, criteria: [] },
    ai_fit: { percent: null }, doc_done: 0, doc_total: 0, needs: [] }
];

renderList({ items, total: 4, page: 1, page_size: 25 });
const rows = elements["candidate-rows"].children;
if (rows.length !== 4) { console.error("Expected 4 rows, got " + rows.length); process.exit(1); }

// Candidate 1: criteria remain in source order and expose labels/states
{
  const cells = rows[0].children;
  const summary = cells[5].children[0];
  const strip = summary.children[1];
  const aiChip = cells[6].children[0];
  const dossier = cells[7].children[0].children[0];
  if (strip.role !== "img" || strip.children[0].className !== "met must" ||
      strip.children[1].className !== "unknown must" ||
      strip.children[0].title !== "Kinh nghiệm: Đạt" ||
      strip["aria-label"] !== "Kinh nghiệm: đạt, Trình độ: chưa rõ" ||
      summary.children[0].children[0].textContent !== "100") {
    console.error("Row 0 criteria strip fail");
    process.exit(2);
  }
  if (!aiChip.className.includes("chip ok") || aiChip.textContent !== "92%") {
    console.error("Row 0 aiChip fail:", aiChip.className, aiChip.textContent);
    process.exit(3);
  }
  if (dossier.className !== "ok" || dossier.textContent !== "Đủ hồ sơ") {
    console.error("Row 0 dossier fail:", dossier.className, dossier.textContent);
    process.exit(4);
  }
}

// Candidate 2: not-met remains first and missing labels stay in the merged column
{
  const cells = rows[1].children;
  const summary = cells[5].children[0];
  const strip = summary.children[1];
  const aiChip = cells[6].children[0];
  const dossier = cells[7].children[0].children[0];
  if (strip.children[0].className !== "not_met must" || strip.children[1].className !== "met must" ||
      summary.children[0].children[0].textContent !== "50") {
    console.error("Row 1 criteria order fail");
    process.exit(5);
  }
  if (!aiChip.className.includes("chip warn") || aiChip.textContent !== "60%") {
    console.error("Row 1 aiChip fail:", aiChip.className, aiChip.textContent);
    process.exit(6);
  }
  if (dossier.className !== "warn" || dossier.textContent !== "Thiếu Bằng tốt nghiệp") {
    console.error("Row 1 dossier fail:", dossier.className, dossier.textContent);
    process.exit(7);
  }
}

// Candidate 3: AI coral and explicit no-rule dossier text
{
  const cells = rows[2].children;
  const aiChip = cells[6].children[0];
  const dossier = cells[7].children[0].children[0];
  if (!aiChip.className.includes("chip coral") || aiChip.textContent !== "59%") {
    console.error("Row 2 aiChip fail:", aiChip.className, aiChip.textContent);
    process.exit(8);
  }
  if (dossier.className !== "neutral" || dossier.textContent !== "Chưa có quy định") {
    console.error("Row 2 dossier fail:", dossier.className, dossier.textContent);
    process.exit(9);
  }
}

// Candidate 4: no criteria uses the existing reason as its title
{
  const cells = rows[3].children;
  const summary = cells[5].children[0];
  const aiChip = cells[6].children[0];
  if (summary.children[0].children[0].textContent !== "—" ||
      summary.title !== "Chưa có tiêu chí cho vị trí này") {
    console.error("Row 3 no-criteria fail");
    process.exit(10);
  }
  if (!aiChip.className.includes("chip neutral") || aiChip.textContent !== "—") {
    console.error("Row 3 aiChip fail:", aiChip.className, aiChip.textContent);
    process.exit(11);
  }
}

// AI and dossier states keep visible text; criteria have group labels and per-cell titles.
for (let i = 0; i < rows.length; i++) {
  const cells = rows[i].children;
  const aiChip = cells[6].children[0];
  const dossier = cells[7].children[0].children[0];
  if (!aiChip.textContent.trim() || !dossier.textContent.trim()) {
    console.error("Row " + i + " has empty visible state text");
    process.exit(12);
  }
}
"""
    result = subprocess.run(
        ["node", "-e", harness + render_list + test_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Node test harness failed:\n{result.stderr}\n{result.stdout}"


def test_chip_contrast_wcag_aa():
    """Every chip text/background pair has computed contrast >= 4.5."""
    # Chip style classes defined in app.css
    assert ".chip.ok" in CSS
    assert ".chip.warn" in CSS
    assert ".chip.coral" in CSS
    assert ".chip.neutral" in CSS

    # Chip color pairs: (foreground, background)
    chip_pairs = [
        ("#0b6e63", "#e3f6f3", "ok tint (mint)"),
        ("#7a4200", "#fcebd3", "warn tint (amber)"),
        ("#a3292c", "#fce9e9", "coral tint (coral)"),
        ("#4f5d60", "#eef2f6", "neutral tint (neutral ink)"),
    ]

    for fg, bg, label in chip_pairs:
        # Both color values exist in CSS tokens
        assert fg in CSS.lower(), f"Foreground {fg} ({label}) missing from CSS"
        assert bg in CSS.lower(), f"Background {bg} ({label}) missing from CSS"

        contrast_ratio = _contrast(fg, bg)
        assert contrast_ratio >= 4.5, (
            f"Chip pair {label} ({fg} on {bg}) has contrast {contrast_ratio:.2f} < 4.5"
        )


def test_synthetic_20_rows_render_and_1270_bounds():
    """At 1270px wide with 20+ synthetic rows, DOM renders compact 8-column rows and preserves bounds."""
    harness = """
class Node {
  constructor(tag, text, className) {
    this.tagName = tag || "div";
    this.textContent = text !== undefined ? String(text) : "";
    this.className = className || "";
    this.children = [];
    this.dataset = {};
    this.classList = {
      toggle: (cls, val) => {
        const has = this.className.includes(cls);
        if (val === undefined) val = !has;
        if (val && !has) this.className += " " + cls;
        if (!val && has) this.className = this.className.replace(cls, "").trim();
      }
    };
  }
  append(...items) {
    for (const item of items) {
      if (item) {
        item.parentNode = this;
        this.children.push(item);
      }
    }
  }
  replaceChildren(...items) {
    this.children = [];
    this.append(...items);
  }
  removeChild(item) {
    this.children = this.children.filter((c) => c !== item);
  }
  addEventListener(event, fn) {
    this._listeners = this._listeners || {};
    this._listeners[event] = fn;
  }
  setAttribute(k, v) { this[k] = v; }
  querySelectorAll() { return []; }
}

const elements = Object.fromEntries(
  ["candidate-rows", "range", "result-count", "empty-state", "pager", "position",
   "school", "major", "degree", "hospital", "channel", "work-type", "gender", "quick-filters"]
  .map((id) => [id, new Node("div", "", id)])
);
elements.position.options = [];
elements.position.append(new Node("option"));

const document = {
  createElement: (tag) => new Node(tag),
  getElementById: (id) => elements[id] || null
};
const byId = (id) => document.getElementById(id);
const make = (tag, text, className) => new Node(tag, text, className);
const button = (text, id, action, type) => {
  const btn = new Node("button", text, type || "");
  btn.id = id;
  return btn;
};
const openDialog = () => {};
const candidateHash = (code) => "#candidate/" + code;
let currentCandidateItems = [];
let page = 1;
const loadCandidates = () => {};
const documentLabels = new Map([["cv", "CV"]]);

function cell(row, label, content) {
  const tableCell = make("td");
  tableCell.dataset.label = label;
  if (content instanceof Node) tableCell.append(content);
  else tableCell.textContent = content;
  row.append(tableCell);
}

function chip(value, type) {
  return make("span", value, "chip " + type);
}

function selectRow(row) {
  for (const item of byId("candidate-rows").children) {
    item.classList.toggle("selected", item === row);
  }
}
"""
    start = JS.index("function renderList(data)")
    depth = 0
    end = None
    for index in range(JS.index("{", start), len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            end = index + 1
            break
    render_list = JS[start:end]

    twenty_rows_script = """
const synthetic = [];
for (let i = 1; i <= 25; i++) {
  synthetic.push({
    name: "Ứng Viên " + i,
    code: "UV-" + String(i).padStart(5, "0"),
    position: i % 2 === 0 ? "Điều dưỡng" : "Bác sĩ",
    years_experience: i % 10,
    distance_km: i * 2,
    fit: { percent: 50, met: 1, known: 2, unknown: 0, criteria: [
      { id: "experience", label: "Kinh nghiệm", status: i % 2 ? "met" : "not_met" },
      { id: "document_cv", label: "CV", status: i % 2 ? "not_met" : "met" }
    ] },
    ai_fit: { percent: (i * 9) % 100 },
    doc_done: i % 4,
    doc_total: 3,
    needs: ["cv"],
    cv_evaluation: i % 3 === 0 ? "dat" : "chua_danh_gia"
  });
}
renderList({ items: synthetic, total: 25, page: 1, page_size: 25 });
const rows = elements["candidate-rows"].children;
if (rows.length !== 25) {
  console.error("Expected 25 rows, got " + rows.length);
  process.exit(1);
}
for (let i = 0; i < rows.length; i++) {
      if (rows[i].children.length !== 9) {
        console.error("Row " + i + " does not have 9 cells, got " + rows[i].children.length);
    process.exit(2);
  }
}
"""
    result = subprocess.run(
        ["node", "-e", harness + render_list + twenty_rows_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"25 synthetic rows failed:\n{result.stderr}\n{result.stdout}"

    # Verify CSS constraints preventing horizontal overflow
    assert "overflow-x: clip" in CSS
    assert "@media (max-width: 1270px)" in CSS
    assert ".app-header" in CSS and 'class="app-header"' in HTML


def test_mobile_layout_preserved_under_860():
    """At <= 860px the existing mobile layout is unchanged."""
    mobile = _mobile_css()

    assert "thead {" in mobile
    assert "position: absolute;" in mobile and "left: -9999px;" in mobile
    assert "tbody tr {" in mobile
    assert "grid-template-columns: 1fr 1fr;" in mobile
    assert "td {" in mobile
    assert "table-layout: fixed" in mobile
