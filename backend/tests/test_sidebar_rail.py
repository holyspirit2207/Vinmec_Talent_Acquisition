"""Regression checks for replacing the sidebar rail with the issue #190 header."""

from pathlib import Path


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def header():
    start = HTML.index('<header class="app-header">')
    return HTML[start:HTML.index("</header>", start)]


def test_sidebar_element_removed():
    assert 'class="side"' not in HTML and 'class="side-head"' not in HTML


def test_sidebar_toggle_removed():
    assert "rail-toggle" not in JS and "vinmec.rail" not in JS


def test_header_contains_brand():
    assert "Vinmec Talent Acquisition" in header()


def test_brand_mark_is_v():
    assert '<span class="mark" aria-hidden="true">V</span>' in header()


def test_header_contains_two_navigation_tabs():
    nav = header()[header().index('<nav id="primary-nav"'):header().index("</nav>")]
    assert nav.count("<a ") == 2


def test_candidate_tab_keeps_hash_route():
    assert 'id="candidate-nav" href="#main"' in header()


def test_positions_tab_keeps_hash_route():
    assert 'id="rules-nav" href="#positions"' in header()


def test_disabled_placeholder_tabs_removed():
    assert "Sắp có" not in header() and 'aria-disabled="true"' not in header()


def test_header_actions_target_preserved():
    assert 'id="header-actions"' in header()


def test_header_wraps_for_narrow_widths():
    assert ".app-header" in CSS and "flex-wrap: wrap" in CSS


def test_navigation_current_state_still_updates():
    assert 'byId("candidate-nav").toggleAttribute("aria-current", !rulesRoute)' in JS
    assert 'byId("rules-nav").toggleAttribute("aria-current", rulesRoute)' in JS
