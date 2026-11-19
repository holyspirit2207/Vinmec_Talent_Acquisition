from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_list_chat_panel_has_fixed_controls_and_copy():
    parser = Tags()
    parser.feed(HTML)
    ids = {attrs.get("id"): (tag, attrs) for tag, attrs in parser.tags if attrs.get("id")}
    for item in ("ai-list-chat", "ai-chat-question", "ai-chat-ask", "ai-chat-consent",
            "ai-chat-scope", "ai-chat-reset", "ai-chat-answer", "ai-chat-filter"):
        assert item in ids
    assert ids["ai-chat-question"][1]["maxlength"] == "300"
    assert ids["ai-chat-answer"][1]["aria-live"] == "polite"
    for text in ("Hỏi AI về danh sách", "Hỏi", "Hỏi lại toàn danh sách",
            "Lọc danh sách theo kết quả"):
        assert text in HTML


def test_answers_use_text_content_only_and_followup_scope():
    assert "innerHTML" not in JS
    assert "textContent" in JS
    assert "scope: retryCodes || aiChatScope" in JS
    assert "aiChatScope = matches.length ? [...aiChatMatches] : null" in JS
    assert "aiChatHistory = aiChatHistory.slice(-3)" in JS


def test_thread_resets_on_reset_and_new_upload():
    assert JS.count("clearAiChatThread();") >= 1
    reset = JS[JS.index('const aiChatResetControl'):]
    assert "aiChatHistory = []" in reset and "aiChatScope = null" in reset
    assert JS.count("clearAiChatThread(true);") == 2
    assert "aiChatConsented = false" in JS


def test_invalid_scope_resets_thread():
    handler = JS[JS.index('if (error.message === "invalid_scope")'):]
    assert "clearAiChatThread();" in handler


def test_counts_retry_filter_advisory_and_quick_view_are_present():
    for marker in ("Khớp:", "Không khớp", "Không xác định", "Chưa có ghi chú",
            "provider_error", "AI bận, thử lại", "Kết quả AI chỉ mang tính tham khảo",
            "openQuickView", "Xoá lọc kết quả AI"):
        assert marker in JS
    assert "items.filter((item) => aiChatFilterCodes.has(item.code))" in JS
    assert 'page_size: String(aiChatFilterCodes ? 100 : pageSize)' in JS


def test_panel_is_hidden_until_ai_config_allows_it_and_is_responsive():
    assert 'id="ai-list-chat"' in HTML and 'hidden' in HTML.split('id="ai-list-chat"', 1)[1].split(">", 1)[0]
    assert 'byId("ai-list-chat").hidden = !aiBatchEnabled || demoMode' in JS
    assert "@media (max-width: 600px)" in CSS
    assert ".ai-list-chat" in CSS and "min-width: 0" in CSS


def test_full_scan_controls_progress_confirmation_and_merge_are_present():
    parser = Tags()
    parser.feed(HTML)
    ids = {attrs.get("id"): (tag, attrs) for tag, attrs in parser.tags if attrs.get("id")}
    assert ids["ai-chat-scan"][0] in {"button", "input"}
    assert ids["ai-chat-scan-progress"][1]["role"] == "status"
    assert "Quét toàn bộ hồ sơ" in HTML and "Hủy" in HTML
    for marker in ("confirm(", "lượt gọi AI", "/api/ui/ai/list-chat/scan",
            "mergeAiScanResults", "aiChatScanCodes", "unknown", "no_notes"):
        assert marker in JS
    assert "aiChatScanCodes.length" in JS
