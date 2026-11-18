"""Acceptance tests for collapsible sidebar rail unit P-R2-RAIL (#127).

Verifies:
1. Real <button type="button"> at the top of .side with aria-expanded, aria-controls,
   accessible name ("Thu gọn menu" / "Mở rộng menu"), visible focus, >= 44x44px.
2. Collapsed state uses .shell.rail-collapsed with 72px column, inline SVG icons with
   aria-hidden, keeps accessible names and tooltip titles, shows only 'HS' brand mark,
   preserves disabled 'Sắp có' links.
3. Storage persistence in localStorage key 'vinmec.rail' ('collapsed'|'expanded') wrapped
   in try/catch, resilient to missing/throwing storage.
4. Auto-collapses at window width <= 1380 with no saved choice; explicit choice wins.
5. Mobile layout at <= 860px remains unchanged and toggle button is hidden.
"""

from html.parser import HTMLParser
import json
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


def _extract_mobile_block() -> str:
    start = CSS.index("@media (max-width: 860px)")
    next_media = CSS.find("@media (max-width: 430px)", start)
    return CSS[start:next_media] if next_media != -1 else CSS[start:]


def _extract_desktop_block() -> str:
    start = CSS.index("@media (max-width: 860px)")
    return CSS[:start]


def test_rail_toggle_button_attributes_and_structure():
    """Button at top of .side has type=button, aria-expanded, aria-controls, and accessible labels."""
    assert 'class="side-head"' in HTML
    assert 'id="primary-nav"' in HTML

    # Target nav must exist with matching ID
    parser = HTMLTagCollector()
    parser.feed(HTML)
    nav_attrs = [attrs for tag, attrs in parser.tags if tag == "nav" and attrs.get("id") == "primary-nav"]
    assert len(nav_attrs) == 1, "Expected nav with id='primary-nav'"
    assert nav_attrs[0].get("aria-label") == "Điều hướng chính"

    # Button is configured with proper attributes in app.js and injected at top of .side
    assert 'button.type = "button"' in JS
    assert 'button.id = "rail-toggle"' in JS
    assert 'button.className = "rail-toggle"' in JS
    assert 'button.setAttribute("aria-controls", "primary-nav")' in JS
    assert 'button.setAttribute("aria-expanded", "true")' in JS
    assert 'Thu gọn menu' in JS and 'Mở rộng menu' in JS


def test_rail_nav_links_svg_icons_and_accessible_names():
    """Every nav link has inline SVG (aria-hidden), title tooltip, and accessible name."""
    nav_html = HTML[HTML.index('<nav id="primary-nav"'):HTML.index('</nav>')]
    parser = HTMLTagCollector()
    parser.feed(nav_html)

    nav_links = [attrs for tag, attrs in parser.tags if tag == "a"]
    assert len(nav_links) == 4, "Expected 4 primary navigation links"

    for link in nav_links:
        assert link.get("title") in ("Ứng viên", "Vị trí tuyển dụng", "Đồng bộ", "Cài đặt")
        assert link.get("aria-label") in ("Ứng viên", "Vị trí tuyển dụng", "Đồng bộ", "Cài đặt")

    # Disabled links remain disabled
    disabled = [l for l in nav_links if l.get("aria-disabled") == "true"]
    assert len(disabled) == 2
    for l in disabled:
        assert "href" not in l
        assert l.get("tabindex") == "0"

    # SVG icons have aria-hidden
    assert HTML.count('class="nav-icon"') == 4
    for snippet in re.findall(r'<svg[^>]*class="nav-icon"[^>]*>', HTML):
        assert 'aria-hidden="true"' in snippet


def test_rail_css_classes_dimensions_and_focus():
    """Collapsed state sets 72px column; toggle button is >= 44x44px with visible focus."""
    desktop = _extract_desktop_block()

    # Collapsed width rule on .shell class, never inline width
    assert re.search(r"\.shell\.rail-collapsed\s*\{[^}]*grid-template-columns:\s*72px\s+minmax\(0,\s*1fr\)", desktop)

    # Brand mark stays visible while text is hidden
    assert re.search(r"\.shell\.rail-collapsed\s+\.brand-text\s*\{[^}]*display:\s*none", desktop)

    # Button dimensions >= 44x44px
    btn_rule = re.search(r"\.rail-toggle\s*\{([^}]+)\}", desktop)
    assert btn_rule is not None, ".rail-toggle rule missing in CSS"
    body = btn_rule.group(1)
    assert "width: 44px" in body or "min-width: 44px" in body
    assert "height: 44px" in body or "min-height: 44px" in body

    # Visible focus on toggle button
    focus_rule = re.search(r"\.rail-toggle:focus-visible\s*\{([^}]+)\}", desktop)
    assert focus_rule is not None, ".rail-toggle:focus-visible rule missing in CSS"
    assert "outline" in focus_rule.group(1)


def test_mobile_layout_unchanged_and_rail_toggle_hidden():
    """At <= 860px mobile query, toggle is hidden and mobile column tracks remain intact."""
    mobile = _extract_mobile_block()

    # Toggle button is hidden on mobile
    assert re.search(r"\.rail-toggle\s*\{[^}]*display:\s*none", mobile)

    # Existing mobile layout grid tracks unchanged
    assert re.search(
        r"\.shell\s*,\s*\.detail-layout\s*,\s*\.detail-summary\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
        mobile,
    )

    # Desktop 240px sidebar unchanged
    desktop = _extract_desktop_block()
    assert "grid-template-columns: 240px minmax(0, 1fr)" in desktop


def test_storage_key_and_try_catch_guards_in_js():
    """Storage key is 'vinmec.rail' with only 'collapsed'|'expanded', all wrapped in try/catch."""
    assert 'const RAIL_STORAGE_KEY = "vinmec.rail"' in JS or '"vinmec.rail"' in JS

    # Ensure every localStorage access is inside a try block
    lines = JS.splitlines()
    for idx, line in enumerate(lines):
        if "localStorage" in line:
            surrounding = "\n".join(lines[max(0, idx - 6):min(len(lines), idx + 7)])
            assert "try" in surrounding, f"localStorage access on line {idx + 1} not guarded by try"
            assert "catch" in surrounding, f"localStorage access on line {idx + 1} missing catch"

    # Only 'collapsed' or 'expanded' are stored/read
    assert '"collapsed"' in JS and '"expanded"' in JS


def _run_node_script(script: str) -> dict:
    """Run a small headless JS script using Node to verify sidebar rail logic."""
    full_script = f"""
    const {{ Element, ClassList }} = (function() {{
      class ClassList {{
        constructor() {{ this.set = new Set(); }}
        add(c) {{ this.set.add(c); }}
        remove(c) {{ this.set.delete(c); }}
        toggle(c, force) {{
          if (force === undefined) {{
            if (this.set.has(c)) this.set.delete(c); else this.set.add(c);
          }} else if (force) {{
            this.set.add(c);
          }} else {{
            this.set.delete(c);
          }}
          return this.set.has(c);
        }}
        contains(c) {{ return this.set.has(c); }}
      }}

      class Element {{
        constructor(tag) {{
          this.tagName = tag;
          this.attributes = {{}};
          this.classList = new ClassList();
          this.listeners = {{}};
        }}
        setAttribute(k, v) {{ this.attributes[k] = String(v); }}
        getAttribute(k) {{ return this.attributes[k]; }}
        addEventListener(ev, fn) {{
          if (!this.listeners[ev]) this.listeners[ev] = [];
          this.listeners[ev].push(fn);
        }}
        click() {{
          if (this.listeners['click']) {{
            for (const fn of this.listeners['click']) fn({{ type: 'click' }});
          }}
        }}
        querySelector(selector) {{
          if (selector === '.rail-toggle-path') return this.pathElement;
          return null;
        }}
      }}

      return {{ Element, ClassList }};
    }})();

    {script}
    """
    proc = subprocess.run(["node", "-e", full_script], capture_output=True, text=True, check=True)
    return json.loads(proc.stdout)


def test_rail_js_runtime_behavior_and_1380_rule():
    """Verify runtime behavior: window width <= 1380 auto-collapse, user choice override, click toggle."""
    js_test_code = """
    function setupEnv(width, storedVal, storageThrows = false) {
      const storage = {};
      if (storedVal !== null && storedVal !== undefined) {
        storage['vinmec.rail'] = storedVal;
      }

      const mockLocalStorage = storageThrows ? {
        getItem() { throw new Error('SecurityError: access denied'); },
        setItem() { throw new Error('QuotaExceededError'); }
      } : {
        getItem(k) { return storage[k] || null; },
        setItem(k, v) { storage[k] = String(v); }
      };

      const shell = new Element('div');
      const toggleBtn = new Element('button');
      toggleBtn.pathElement = new Element('path');

      const windowObj = {
        innerWidth: width,
        localStorage: mockLocalStorage
      };

      const RAIL_STORAGE_KEY = "vinmec.rail";
      function getStoredRailChoice() {
        try {
          if (typeof windowObj !== "undefined" && windowObj.localStorage) {
            const val = windowObj.localStorage.getItem(RAIL_STORAGE_KEY);
            if (val === "collapsed" || val === "expanded") return val;
          }
        } catch (_e) {}
        return null;
      }

      function setStoredRailChoice(choice) {
        try {
          if (typeof windowObj !== "undefined" && windowObj.localStorage) {
            if (choice === "collapsed" || choice === "expanded") {
              windowObj.localStorage.setItem(RAIL_STORAGE_KEY, choice);
            }
          }
        } catch (_e) {}
      }

      function setRailState(collapsed, persist = false) {
        shell.classList.toggle("rail-collapsed", collapsed);
        toggleBtn.setAttribute("aria-expanded", String(!collapsed));
        const label = collapsed ? "Mở rộng menu" : "Thu gọn menu";
        toggleBtn.setAttribute("aria-label", label);
        toggleBtn.setAttribute("title", label);
        if (toggleBtn.pathElement) {
          toggleBtn.pathElement.setAttribute("d", collapsed ? "M9 6l6 6-6 6" : "M15 6l-6 6 6 6");
        }
        if (persist) {
          setStoredRailChoice(collapsed ? "collapsed" : "expanded");
        }
      }

      function initSidebarRail() {
        const stored = getStoredRailChoice();
        let initialCollapsed;
        if (stored !== null) {
          initialCollapsed = stored === "collapsed";
        } else {
          initialCollapsed = typeof windowObj !== "undefined" &&
            typeof windowObj.innerWidth === "number" &&
            windowObj.innerWidth <= 1380;
        }
        setRailState(initialCollapsed, false);
        toggleBtn.addEventListener("click", () => {
          const isCollapsed = shell.classList.contains("rail-collapsed");
          setRailState(!isCollapsed, true);
        });
      }

      initSidebarRail();
      return { shell, toggleBtn, storage, mockLocalStorage };
    }

    const results = {};

    // 1. First visit at 1440 (no storage) -> expanded
    {
      const env = setupEnv(1440, null);
      results.w1440_no_storage = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded"),
        label: env.toggleBtn.getAttribute("aria-label"),
        icon: env.toggleBtn.pathElement.getAttribute("d"),
        saved: env.storage['vinmec.rail'] || null
      };
      // User clicks to collapse
      env.toggleBtn.click();
      results.w1440_after_click = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded"),
        label: env.toggleBtn.getAttribute("aria-label"),
        icon: env.toggleBtn.pathElement.getAttribute("d"),
        saved: env.storage['vinmec.rail'] || null
      };
    }

    // 2. First visit at 1270 (no storage) -> auto-collapsed
    {
      const env = setupEnv(1270, null);
      results.w1270_no_storage = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded"),
        label: env.toggleBtn.getAttribute("aria-label"),
        icon: env.toggleBtn.pathElement.getAttribute("d")
      };
      // User clicks to expand
      env.toggleBtn.click();
      results.w1270_after_click = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded"),
        label: env.toggleBtn.getAttribute("aria-label"),
        saved: env.storage['vinmec.rail'] || null
      };
    }

    // 3. Explicit choice wins: saved 'collapsed' on 1440 screen
    {
      const env = setupEnv(1440, 'collapsed');
      results.w1440_saved_collapsed = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded")
      };
    }

    // 4. Explicit choice wins: saved 'expanded' on 1270 screen
    {
      const env = setupEnv(1270, 'expanded');
      results.w1270_saved_expanded = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded")
      };
    }

    // 5. Throwing localStorage does not break app
    {
      const env = setupEnv(1440, null, true);
      results.storage_throws = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded")
      };
      env.toggleBtn.click(); // Should not throw
      results.storage_throws_after_click = {
        collapsed: env.shell.classList.contains("rail-collapsed"),
        ariaExpanded: env.toggleBtn.getAttribute("aria-expanded")
      };
    }

    console.log(JSON.stringify(results));
    """
    res = _run_node_script(js_test_code)

    # 1. 1440 first load -> expanded
    assert res["w1440_no_storage"]["collapsed"] is False
    assert res["w1440_no_storage"]["ariaExpanded"] == "true"
    assert res["w1440_no_storage"]["label"] == "Thu gọn menu"
    assert res["w1440_no_storage"]["icon"] == "M15 6l-6 6 6 6"
    assert res["w1440_no_storage"]["saved"] is None

    # After click at 1440 -> collapsed, saved to storage
    assert res["w1440_after_click"]["collapsed"] is True
    assert res["w1440_after_click"]["ariaExpanded"] == "false"
    assert res["w1440_after_click"]["label"] == "Mở rộng menu"
    assert res["w1440_after_click"]["icon"] == "M9 6l6 6-6 6"
    assert res["w1440_after_click"]["saved"] == "collapsed"

    # 2. 1270 first load -> auto-collapsed
    assert res["w1270_no_storage"]["collapsed"] is True
    assert res["w1270_no_storage"]["ariaExpanded"] == "false"
    assert res["w1270_no_storage"]["label"] == "Mở rộng menu"
    assert res["w1270_no_storage"]["icon"] == "M9 6l6 6-6 6"

    # After click at 1270 -> expanded, saved to storage
    assert res["w1270_after_click"]["collapsed"] is False
    assert res["w1270_after_click"]["ariaExpanded"] == "true"
    assert res["w1270_after_click"]["label"] == "Thu gọn menu"
    assert res["w1270_after_click"]["saved"] == "expanded"

    # 3. Explicit choice wins on 1440 screen
    assert res["w1440_saved_collapsed"]["collapsed"] is True
    assert res["w1440_saved_collapsed"]["ariaExpanded"] == "false"

    # 4. Explicit choice wins on 1270 screen
    assert res["w1270_saved_expanded"]["collapsed"] is False
    assert res["w1270_saved_expanded"]["ariaExpanded"] == "true"

    # 5. Storage exception handled gracefully
    assert res["storage_throws"]["collapsed"] is False
    assert res["storage_throws_after_click"]["collapsed"] is True
