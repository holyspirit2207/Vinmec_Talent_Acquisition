import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
DETAIL = HTML[HTML.index('<div id="detail-view"'):HTML.index("</main>")]


def test_header_retains_identity_status_back_and_candidate_navigation():
    for value in (
        'id="detail-crumb"', 'id="detail-crumb-name"', 'id="detail-name"',
        'id="detail-status"', 'id="detail-meta"', "← Quay lại danh sách",
        'id="candidate-step-actions"', '"previous-candidate"', '"next-candidate"',
    ):
        assert value in DETAIL + JS
    assert "item.code" in JS and "item.position" in JS and "item.department" in JS


def test_criteria_precedes_document_and_right_column_stacks_below_desktop():
    layout = DETAIL[DETAIL.index('<div class="detail-layout">'):]
    assert layout.index('class="card detail-card detail-criteria"') < layout.index('class="card detail-card document-card"')
    assert layout.index('class="card detail-card document-card"') < layout.index('class="detail-right detail-summary"')
    assert "grid-template-columns: minmax(280px, 300px) minmax(600px, 1fr) minmax(360px, 420px)" in CSS
    responsive = CSS.split("@media (max-width: 1100px)", 1)[1].split("@media (max-width: 860px)", 1)[0]
    assert "grid-template-columns: minmax(0, 1fr)" in responsive
    assert ".document-card { position: static; }" in responsive


def test_summary_tabs_use_aria_pattern_and_default_to_answers():
    assert 'id="detail-summary-tabs" class="tabs detail-summary-tabs" role="tablist"' in DETAIL
    for tab, panel in (
        ("detail-answers-tab", "detail-answers-panel"),
        ("detail-ai-tab", "detail-ai-panel"),
    ):
        assert re.search(rf'id="{tab}"[^>]*role="tab"[^>]*aria-controls="{panel}"', DETAIL)
        assert re.search(rf'id="{panel}"[^>]*role="tabpanel"[^>]*aria-labelledby="{tab}"', DETAIL)
    assert re.search(r'id="detail-answers-tab"[^>]*aria-selected="true"', DETAIL)
    assert DETAIL.count('aria-selected="false"') == 1 and DETAIL.count('tabindex="-1"') >= 1
    assert 'selectDetailSummaryTab(byId("detail-answers-tab"))' in JS


def test_summary_tab_keyboard_wiring_and_switching_preserve_panel_dom():
    handler = JS[JS.index("function selectDetailSummaryTab"):JS.index("function updateCandidateNavigation")]
    for key in ("ArrowLeft", "ArrowRight", "Home", "End"):
        assert f'"{key}"' in handler
    assert 'tab.tabIndex = selected ? 0 : -1' in handler
    assert 'tab.setAttribute("aria-selected", String(selected))' in handler
    assert 'byId(tab.getAttribute("aria-controls")).hidden = !selected' in handler
    assert "replaceChildren" not in handler


def test_tab_contents_and_form_count_are_wired():
    overview = DETAIL[DETAIL.index('id="detail-overview-panel"'):DETAIL.index('id="detail-form-panel"')]
    for value in ('id="detail-fit-percent"', 'id="detail-fit-progress"',
                  'id="detail-ai-estimate"', 'id="detail-fit"', 'id="detail-checklist"'):
        assert value in overview
    assert '<h2 id="facts-heading">So với yêu cầu vị trí</h2>' in DETAIL
    assert 'id="detail-form-tab-count"' in DETAIL
    assert 'id="detail-facts"' in DETAIL
    assert 'byId("detail-form-tab-count").textContent' in JS
    assert 'estimate.hidden = !fit' in JS
    assert 'byId("detail-ai-estimate").hidden = true' in JS


def test_evaluation_is_after_and_outside_all_tabpanels():
    evaluation = DETAIL.index('class="card detail-card evaluation-panel"')
    tabs_card_end = DETAIL.index('</section>', DETAIL.index('id="detail-ai-panel"'))
    assert evaluation > tabs_card_end
    before_evaluation = DETAIL[:evaluation]
    assert before_evaluation.rfind('id="detail-ai-panel"') > before_evaluation.rfind('id="detail-form-panel"')
    assert 'id="detail-evaluation-editor"' in DETAIL[evaluation:]
    assert 'id="detail-evaluation"' in DETAIL[evaluation:]
    assert "position: sticky" in CSS[CSS.index(".evaluation-panel"):]


def test_existing_detail_ids_and_behavior_handlers_are_preserved():
    ids = (
        "detail-crumb", "detail-crumb-name", "detail-name", "detail-status", "detail-meta",
        "detail-fit-summary", "detail-fit", "detail-checklist", "detail-facts",
        "detail-evaluation-editor", "detail-evaluation", "document-tabs", "document-empty",
        "document-viewer", "document-name", "manual-assignment-actions", "pdf-toolbar", "pdf-frame",
        "ai-preview-control", "ai-redaction-preview", "ai-redaction-sample", "ai-redaction-counts",
        "ai-redaction-text", "ai-opt-in", "ai-confirm", "ai-send-control", "ai-state-message",
        "ai-result", "ai-result-time", "ai-summary", "ai-fit-card", "ai-fit-percent",
        "ai-fit-coverage", "ai-fit-criteria", "ai-notes", "candidate-step-actions",
    )
    for element_id in ids:
        assert f'id="{element_id}"' in DETAIL
    for handler in ("renderDocumentTabs(item.files)", "initializeAiConsent(item)",
                    'renderEvaluationEditor("detail-evaluation-editor", item)',
                    "updateCandidateNavigation(item.code)"):
        assert handler in JS


def test_api_detail_text_uses_safe_dom_apis_and_targets_are_focusable():
    detail_js = JS[JS.index("function selectDocument("):JS.index("async function routeDetail(")]
    assert ".innerHTML" not in detail_js and "insertAdjacentHTML" not in detail_js
    assert ".textContent" in detail_js
    assert ".detail-summary-tabs .tab" in CSS and "min-height: 44px" in CSS
    assert ":focus-visible" in CSS
