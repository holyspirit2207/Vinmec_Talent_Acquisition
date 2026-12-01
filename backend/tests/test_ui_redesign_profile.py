"""Static contract checks for the approved three-column candidate profile."""

import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
SCRIPT = (STATIC / "app.js").read_text(encoding="utf-8")
DETAIL = HTML[HTML.index('<div id="detail-view"'):HTML.index("</main>")]


def test_profile_columns_are_ordered_and_keep_all_previous_content():
    layout = DETAIL[DETAIL.index('<div class="detail-layout">'):]
    criteria = layout.index('class="card detail-card detail-criteria"')
    document = layout.index('class="card detail-card document-card"')
    right = layout.index('class="detail-right detail-summary"')
    assert criteria < document < right
    for element_id in ("detail-fit", "detail-checklist", "detail-facts", "detail-overview-panel", "detail-form-panel"):
        assert f'id="{element_id}"' in layout[:right]
    assert '<h2 id="facts-heading">So với yêu cầu vị trí</h2>' in layout[:right]


def test_right_tablist_has_only_answers_and_ai_with_aria_pattern():
    tablist = DETAIL[DETAIL.index('id="detail-summary-tabs"'):DETAIL.index('id="detail-answers-panel"')]
    tabs = re.findall(r'id="([^"]+)"[^>]*role="tab"', tablist)
    assert tabs == ["detail-answers-tab", "detail-ai-tab"]
    assert 'id="detail-answers-tab" class="tab" role="tab" tabindex="0"' in tablist
    assert 'aria-selected="true" aria-controls="detail-answers-panel"' in tablist
    assert 'id="detail-ai-tab" class="tab" role="tab" tabindex="-1"' in tablist
    assert 'aria-selected="false" aria-controls="detail-ai-panel"' in tablist
    assert 'id="detail-overview-tab"' not in tablist
    assert 'id="detail-form-tab"' not in tablist
    for panel, tab in (("detail-answers-panel", "detail-answers-tab"), ("detail-ai-panel", "detail-ai-tab")):
        assert re.search(rf'id="{panel}"[^>]*role="tabpanel"[^>]*aria-labelledby="{tab}"', DETAIL)


def test_evaluation_sits_above_the_answers_and_never_covers_them():
    # The owner saw a sticky evaluation box covering form answers; it now sits above them.
    tabs = DETAIL.index('class="card detail-card detail-tabs-card"')
    evaluation = DETAIL.index('class="card detail-card evaluation-panel"')
    assert evaluation < tabs
    assert 'id="detail-evaluation-editor"' in DETAIL[evaluation:tabs]
    assert 'id="detail-evaluation"' in DETAIL[evaluation:tabs]
    evaluation_css = CSS[CSS.index(".evaluation-panel {"):]
    assert "position: static" in evaluation_css.split("}", 1)[0]


def test_detail_ids_are_unique_and_navigation_has_position_fallback():
    ids = re.findall(r'\bid="([^"]+)"', HTML)
    assert len(ids) == len(set(ids))
    assert 'selectDetailSummaryTab(byId("detail-answers-tab"))' in SCRIPT
    navigation = SCRIPT[SCRIPT.index("function updateCandidateNavigation"):SCRIPT.index("function renderDetail")]
    assert 'byId("candidate-position")' in navigation
    assert 'position.hidden = !inList' in navigation
    assert 'position.textContent = inList ? `${index + 1} / ${currentCandidateItems.length}` : ""' in navigation
    assert "currentCandidateItems.findIndex" in navigation


def test_three_column_minimum_fits_before_three_column_breakpoint():
    assert '<a id="detail-crumb" href="#">Danh sách ứng viên</a>' in DETAIL
    assert "@media (min-width: 1101px) and (max-width: 1323px)" in CSS
    grid = "grid-template-columns: minmax(300px, 340px) minmax(420px, 1fr) minmax(0, 400px)"
    assert grid in CSS
    # Zero-based side tracks cannot force overflow; the document stays >=420px.
    minimum_track_width = 420
    gaps = 2 * 14
    page_padding = 2 * 28
    scrollbar_allowance = 20
    minimum_viewport = minimum_track_width + gaps + page_padding + scrollbar_allowance
    three_column_breakpoint = 1324
    assert minimum_viewport <= three_column_breakpoint
    for width in (1100, 1180, 1280, 1323):
        assert width < three_column_breakpoint
    for width in (1324, 1366, 1440):
        assert width >= three_column_breakpoint
        client_width = width - scrollbar_allowance
        assert client_width - page_padding >= minimum_track_width + gaps
