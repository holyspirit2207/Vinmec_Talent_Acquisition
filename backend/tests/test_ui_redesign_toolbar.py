from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def parsed_ids():
    parser = Tags()
    parser.feed(HTML)
    return {attrs.get("id"): (tag, attrs) for tag, attrs in parser.tags if attrs.get("id")}


def test_first_ai_question_requires_in_page_confirmation_before_request():
    ids = parsed_ids()
    assert "ai-chat-consent" not in ids
    assert ids["ai-chat-consent-confirm"][1]["role"] == "group"
    assert ids["ai-chat-consent-confirm"][1]["aria-live"] == "polite"
    assert ids["ai-chat-consent-go"][1]["value"] == "Gửi câu hỏi"
    assert ids["ai-chat-consent-cancel"][1]["value"] == "Hủy"
    assert ("Tôi đồng ý gửi câu hỏi và ghi chú đã che cho AI; không gửi toàn bộ hồ sơ. "
            "Kết quả chỉ mang tính tham khảo.") in " ".join(HTML.split())

    ask = JS[JS.index("async function askAiChat"):JS.index('byId("ai-chat-ask").addEventListener')]
    guard = ask.index("if (!aiChatConsented && !consentConfirmed)")
    request = ask.index('json("/api/ui/ai/list-chat"')
    assert guard < ask.index("showAiChatConsentConfirmation", guard) < ask.index("return;", guard) < request
    confirm = JS[JS.index('byId("ai-chat-consent-go").addEventListener'):JS.index("async function askAiChat")]
    assert "askAiChat(retryCodes, true)" in confirm


def test_ai_consent_cancel_and_escape_send_nothing_and_restore_question_focus():
    cancel = JS[JS.index('byId("ai-chat-consent-cancel").addEventListener'):
                JS.index('byId("ai-chat-consent-go").addEventListener')]
    assert "hideAiChatConsentConfirmation(true)" in cancel
    assert 'event.key === "Escape"' in cancel
    assert 'byId("ai-chat-question").focus()' in JS
    assert "json(" not in cancel


def test_ai_consent_is_reused_only_after_success_and_resets_for_new_session():
    ask = JS[JS.index("async function askAiChat"):JS.index('byId("ai-chat-ask").addEventListener')]
    assert ask.index('json("/api/ui/ai/list-chat"') < ask.index("aiChatConsented = true")
    assert "if (!aiChatConsented && !consentConfirmed)" in ask
    reset = JS[JS.index("function clearAiChatThread"):JS.index("function aiChatDetails")]
    assert "if (newSession)" in reset and "aiChatConsented = false" in reset
    assert JS.count("clearAiChatThread(true);") == 2


def test_status_tabs_and_filter_row_keep_existing_controls():
    ids = parsed_ids()
    assert ids["quick-filters"][1]["role"] == "tablist"
    for control in ("q", "position", "fit-sort", "advanced-filter-toggle"):
        assert control in ids
    panel = HTML[HTML.index('id="advanced-filter-panel"'):HTML.index("</section>", HTML.index('id="advanced-filter-panel"'))]
    for control in ('id="doc-status"', 'id="evaluation"', 'value="dat"', 'id="min-fit"'):
        assert control in panel
    assert 'value="Thêm bộ lọc (0)"' in HTML
    assert 'id="reset-filters" type="button" value="Xoá bộ lọc" hidden' in HTML
    for key in ('"ArrowRight"', '"ArrowLeft"', '"Home"', '"End"'):
        assert key in JS
    assert 'control.setAttribute("role", "tab")' in JS
    assert 'control.setAttribute("aria-selected"' in JS


def test_per_applicant_files_are_removed_but_unmatched_assignment_remains():
    assert 'id="candidate-attachments"' not in HTML
    assert "Hồ sơ theo ứng viên" not in HTML
    assert 'id="unmatched-section"' in HTML
    assert 'id="unmatched-attachments"' in HTML
    assert 'link.href = "#unmatched-section"' in JS
    assert "assignAttachment(file.file_id, select.value)" in JS
