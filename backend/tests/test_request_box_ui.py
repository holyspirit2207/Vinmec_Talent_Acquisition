"""One request box (Lọc / Hỏi AI), tabs in the list card, phone header and positions layout."""

from pathlib import Path

STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


def test_ai_question_is_asked_from_the_single_request_box():
    box = HTML[HTML.index('id="intent-form"'):HTML.index('id="intent-status"')]
    assert 'data-mode="filter"' in box and 'data-mode="ask"' in box
    assert 'byId("ai-chat-question").value = byId("intent-question").value;' in JS
    # The mode exists only where the AI list chat does; its own input row is hidden.
    assert 'byId("intent-modes").hidden = byId("ai-list-chat").hidden;' in JS
    assert ".ai-list-chat .ai-chat-row { display: none; }" in CSS


def test_empty_ai_card_takes_no_space():
    assert '.ai-list-chat:not(:has(#ai-chat-answer:not(:empty), > [role="group"]:not([hidden]),' in CSS


def test_status_tabs_sit_in_the_list_card_and_toolbar_spans_the_list():
    card = HTML[HTML.index('<section class="card list-card"'):HTML.index('id="candidate-rows"')]
    assert 'id="quick-filters"' in card
    assert ".toolbar-filters { margin-left: 0; width: 100%; }" in CSS


def test_phone_header_wraps_actions_into_three_columns():
    assert "grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 6px; width: 100%;" in CSS


def test_document_rules_line_up_in_one_column_and_positions_page_has_a_help_card():
    assert ".document-rule { display: grid; grid-template-columns: 170px auto auto;" in CSS
    assert 'id="rules-help-heading">Cách hệ thống chấm' in HTML
    assert "Cần bổ sung hồ sơ" in HTML and "phòng ban" in HTML


def test_missing_files_note_sits_next_to_the_level():
    assert 'if (fit.docs_missing) head.append(chip("Cần bổ sung hồ sơ", "warn"));' in JS
