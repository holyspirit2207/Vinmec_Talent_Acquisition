import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


def test_vietnamese_advisory_human_bias_and_gateway_copy_exists():
    for text in ("Kết quả AI chỉ mang tính tham khảo", "Con người phải kiểm tra bằng chứng",
                 "Cảnh báo thiên lệch", "bên thứ ba chưa được Vinmec xác minh",
                 "Quyết định cuối cùng thuộc về người phụ trách tuyển dụng"):
        assert text in HTML


def test_redaction_preview_contains_only_synthetic_placeholders():
    assert 'id="ai-redaction-preview"' in HTML
    assert "[[EMAIL_0001]]" in HTML and "[[PHONE_0001]]" in HTML
    assert not re.search(r"[\w.+-]+@(?!example\.(?:invalid|test))[\w.-]+\.[A-Za-z]{2,}", HTML)


def test_per_candidate_opt_in_and_confirmation_gate_send_control():
    assert 'button("Gửi bản đã che để nhận tư vấn", "ai-send"' in JS
    assert "aiSend.disabled = true" in JS
    assert 'byId("ai-opt-in").checked && byId("ai-confirm").checked' in JS
    assert 'state !== "preview" || !consented' in JS
    assert "initializeAiConsent();" in JS


def test_off_budget_blocked_and_schema_states_have_fixed_copy():
    for value in ("off", "budget", "blocked", "schema"):
        assert f'<option value="{value}">' in HTML
        assert re.search(rf"\b{value}: \"[^\"]+\"", JS)


def test_summary_rendering_uses_text_content_only():
    summary = JS[JS.index('aiSend.addEventListener("click"'):JS.index("updateAiControls();", JS.index(
        'aiSend.addEventListener("click"'))]
    assert 'byId("ai-summary").textContent' in summary
    assert "innerHTML" not in HTML + CSS + JS and "insertAdjacentHTML" not in JS


def test_ai_ui_has_no_external_resource_or_sensitive_configuration_rendering():
    combined = HTML + CSS + JS
    assert not re.search(r"https?://|@import", combined, re.IGNORECASE)
    assert not re.search(r"api[_ -]?key|authorization|bearer|system[_ -]?prompt", combined,
                         re.IGNORECASE)
    assert "fetch(" not in JS[JS.index("const aiStateMessages"):]
