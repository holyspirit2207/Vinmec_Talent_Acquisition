"""Static CSS regression tests for mobile shell layout (#130).

Verifies:
1. Mobile tracks: .shell, .detail-layout, .detail-summary use minmax(0, 1fr) column tracks
   only inside the mobile media query.
2. Children min-width: Direct grid children have min-width: 0 in mobile media query.
3. Forcing constraints: Descendants forcing min-content width (long unbroken strings,
   textareas, tables, pre/code, buttons, cards) are constrained with max-width: 100%,
   overflow-wrap: anywhere, and table-layout: fixed.
4. Desktop uses the wrapping app header and the R5 wider document column.
"""

from pathlib import Path
import re


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
STYLE = (STATIC / "app.css").read_text()


def _get_mobile_block() -> str:
    """Extract CSS inside @media (max-width: 860px)."""
    assert "@media (max-width: 860px)" in STYLE
    start = STYLE.index("@media (max-width: 860px)")
    next_media = STYLE.find("@media (max-width: 430px)", start)
    if next_media != -1:
        return STYLE[start:next_media]
    return STYLE[start:]


def _get_desktop_block() -> str:
    """Extract CSS outside/before the mobile media queries."""
    start = STYLE.index("@media (max-width: 860px)")
    return STYLE[:start]


def test_mobile_grid_tracks_use_minmax_zero():
    """Assert .shell, .detail-layout, .detail-summary column tracks use minmax(0, 1fr) in mobile query."""
    mobile = _get_mobile_block()

    assert ".shell" in mobile
    assert ".detail-layout" in mobile
    assert ".detail-summary" in mobile
    assert "grid-template-columns: minmax(0, 1fr)" in mobile

    pattern = re.compile(
        r"\.shell\s*,\s*\.detail-layout\s*,\s*\.detail-summary\s*\{[^}]*grid-template-columns:\s*minmax\(0,\s*1fr\)",
        re.MULTILINE | re.DOTALL,
    )
    assert pattern.search(mobile) is not None, (
        "Expected .shell, .detail-layout, .detail-summary to have grid-template-columns: minmax(0, 1fr)"
    )


def test_mobile_direct_grid_children_have_min_width_zero():
    """Assert direct grid children of .shell, .detail-layout, .detail-summary have min-width: 0."""
    mobile = _get_mobile_block()

    pattern = re.compile(
        r"\.shell\s*>\s*\*\s*,\s*\.detail-layout\s*>\s*\*\s*,\s*\.detail-summary\s*>\s*\*[^}]*\{[^}]*min-width:\s*0",
        re.MULTILINE | re.DOTALL,
    )
    assert pattern.search(mobile) is not None, (
        "Expected direct children of .shell, .detail-layout, .detail-summary to have min-width: 0"
    )


def test_mobile_forcing_descendants_constrained():
    """Assert min-content forcing descendants are constrained inside the mobile query."""
    mobile = _get_mobile_block()

    # Long unbroken strings in headers, breadcrumbs, titles, and text
    for selector in (".crumb", ".detail-head .crumb", ".meta", "h1", "h2", "h3", ".checklist-text"):
        assert selector in mobile, f"Selector {selector} missing in mobile constraints"
    assert "overflow-wrap: anywhere" in mobile

    # Containers and actions bounded to parent width
    for selector in (".card", ".detail-card", ".actions", ".detail-actions", "button", ".button-link"):
        assert selector in mobile, f"Selector {selector} missing in mobile constraints"
    assert "max-width: 100%" in mobile

    # Tables and textareas/pre/code constrained
    assert "table-layout: fixed" in mobile
    assert "textarea" in mobile
    assert "pre" in mobile
    assert "code" in mobile

    # Grid items inside detail facts and checklists
    assert ".detail-facts dd" in mobile
    assert ".detail-checklist li" in mobile


def test_desktop_layout_keeps_header_and_detail_constraints():
    """Assert the new desktop header and existing detail tracks retain their constraints."""
    desktop = _get_desktop_block()

    assert ".app-header" in STYLE
    assert "display: flex; flex-wrap: wrap" in STYLE
    assert ".shell { display: block; min-height: 100vh; }" in STYLE
    assert "grid-template-columns: minmax(280px, 300px) minmax(600px, 1fr) minmax(360px, 420px)" in desktop
    assert ".detail-summary" in desktop
    assert "display: grid; gap: 14px;" in desktop

    assert ".detail-layout > *" not in desktop
    assert ".detail-summary > *" not in desktop
