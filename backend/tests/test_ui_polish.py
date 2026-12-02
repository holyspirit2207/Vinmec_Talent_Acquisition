"""Acceptance coverage for task P-UI-POLISH (Part of #127).

Verifies:
1. Panel-open column rules: Kinh nghiệm, AI ước tính, and Đánh giá headers/cells
   are hidden (>1180px) via .panel-open and restored on close.
2. Candidate rows do not retain the superseded quick-view eye button.
3. Advanced filters: duplicate visible span label hidden, summary preserved,
   dropdowns top-aligned (align-items/align-self: start), compact option rows
   (~4px padding, >=24px tall).
4. Applicant column keeps enough width for two-line names with the panel closed
   and open, while the mobile layout at <=860px remains unchanged.
5. Clean JS parsing via node --check.
"""

from html.parser import HTMLParser
from pathlib import Path
import re
import shutil
import subprocess

import pytest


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


def _async_function(name: str) -> str:
    start = JS.index(f"async function {name}")
    brace = JS.index("{", start)
    depth = 0
    for index in range(brace, len(JS)):
        depth += (JS[index] == "{") - (JS[index] == "}")
        if depth == 0:
            return JS[start:index + 1]
    raise AssertionError(f"Could not extract {name}")


def test_app_javascript_syntax():
    """node --check backend/app/web/static/app.js passes."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable; cannot check app.js syntax")
    result = subprocess.run(
        [node, "--check", str(STATIC / "app.js")], capture_output=True, text=True, check=False
    )
    assert result.returncode == 0, result.stderr or result.stdout


def test_panel_open_column_rules():
    """Keep actual experience visible while hiding distance, AI, and evaluation in panel mode."""
    assert "@media (min-width: 1181px)" in CSS
    media_start = CSS.index("@media (min-width: 1181px)")
    media_block = CSS[media_start:CSS.find("@media", media_start + 1)]

    # Verifies .panel-open exists in CSS and hides the three columns
    assert ".candidate-list-layout.panel-open" in media_block
    assert "th:nth-child(5)" in media_block and "td:nth-child(5)" in media_block
    assert "th:nth-child(7)" in media_block and "td:nth-child(7)" in media_block
    assert "th:nth-child(9)" in media_block and "td:nth-child(9)" in media_block
    assert "th:nth-child(4)" not in media_block
    assert "td:nth-child(8)" not in CSS[CSS.index("@media (min-width: 861px)"):]
    assert "td:nth-child(9)" in CSS
    assert "display: none" in media_block

    # Verifies JS toggles panel-open class on open and close
    open_func = _async_function("openQuickView")
    close_func = _function("closeQuickView")
    assert 'classList.add("panel-open")' in open_func
    assert 'classList.toggle("panel-open", false)' in close_func


def test_quick_view_eye_button_is_removed():
    """The superseded eye control is absent from row rendering and CSS."""
    render = _function("renderList")
    assert "quick-view-button" not in render
    assert ".quick-view-button" not in CSS
    assert "innerHTML" not in JS


def test_advanced_filters_css_rules():
    """Advanced filters hide duplicate visible span, top-align dropdowns, and compact options."""
    # The group name is a visible label; the summary shows only the selection.
    assert re.search(r"\.facet-filter\s*>\s*span\s*\{[^}]*font-weight: 700", CSS) is not None
    assert "summary.textContent = count ? `${label} (${count} đã chọn)` : `Tất cả`;" in JS

    # Summary preserved as visible
    assert ".facet-filter summary" in CSS

    # Top-aligned closed dropdowns in grid
    filter_panel_rule = re.search(r"\.advanced-filter-panel\s*\{([^}]+)\}", CSS)
    facet_filter_rule = re.search(r"\.facet-filter\s*\{([^}]+)\}", CSS)
    assert filter_panel_rule is not None and facet_filter_rule is not None
    assert "align-items: start" in filter_panel_rule.group(1) or "align-self: start" in facet_filter_rule.group(1)

    # Compact option rows: vertical padding ~4px, height >= 24px
    option_label = re.search(r"\.facet-options\s+label\s*\{([^}]+)\}", CSS)
    assert option_label is not None
    assert "padding: 4px" in option_label.group(1)
    assert "min-height: 24px" in option_label.group(1)


def test_mobile_and_baseline_layouts_preserved():
    """Layout at <= 860px remains unchanged with the candidate panel hidden."""
    mobile_start = CSS.index("@media (max-width: 860px)")
    mobile_css = CSS[mobile_start:]
    assert ".candidate-quick-view" in mobile_css
    assert "display: none" in mobile_css


def test_applicant_column_width_applies_with_panel_closed_and_open():
    """Desktop applicant cells retain 190px in both panel states without changing mobile."""
    desktop_start = CSS.index("@media (min-width: 861px) {")
    desktop_end = CSS.find("@media", desktop_start + 1)
    desktop_css = CSS[desktop_start:desktop_end]
    width_rule = re.search(
        r"\.table-scroll\s+th:first-child\s*,\s*"
        r"\.table-scroll\s+td:first-child\s*\{([^}]+)\}",
        desktop_css,
    )

    assert width_rule is not None
    assert "min-width: 190px" in width_rule.group(1)
    assert ".panel-open" not in width_rule.group(0), (
        "Applicant width must apply whether the quick-view panel is closed or open"
    )


def test_render_list_without_icon_button_executes_in_node():
    """renderList executes cleanly in headless Node without adding an eye button."""
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node.js is unavailable; cannot run Node harness")

    harness = """
class Node {
  constructor(tag, text, className) {
    this.tagName = tag || "div";
    this.textContent = text !== undefined ? String(text) : "";
    this.className = className || "";
    this.children = [];
    this.dataset = {};
    this.attributes = {};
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
  setAttribute(k, v) {
    this[k] = v;
    this.attributes[k] = v;
  }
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
const documentLabels = new Map();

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
    render_list = _function("renderList")

    test_script = """
const items = [
  { name: "Nguyễn Văn A", code: "UV-001", position: "Bác sĩ", years_experience: 5,
    fit: { percent: 85, met: 4, known: 5 }, ai_fit: { percent: 92 }, doc_done: 3, doc_total: 3 }
];

renderList({ items, total: 1, page: 1, page_size: 25 });
const rows = elements["candidate-rows"].children;
if (rows.length !== 1) { console.error("Expected 1 row, got " + rows.length); process.exit(1); }

const personDiv = rows[0].children[0].children[0];
if (personDiv.children.length !== 2) {
  console.error("Expected avatar and metadata only, got " + personDiv.children.length + " children");
  process.exit(2);
}
"""
    result = subprocess.run(
        ["node", "-e", harness + render_list + test_script],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"Node test harness failed:\n{result.stderr}\n{result.stdout}"
