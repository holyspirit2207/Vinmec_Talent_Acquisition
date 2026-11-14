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


def test_candidate_preview_posts_identity_and_renders_server_dossier():
    assert 'id="ai-redaction-preview"' in HTML
    assert 'json("/api/ui/ai/preview"' in JS
    assert 'body: JSON.stringify(context)' in JS
    assert 'artifact_path' not in JS and 'id="ai-redaction-text"' in HTML
    assert 'readonly tabindex="0"' in HTML
    assert 'make("li", value)' in JS and "[[EMAIL_0001]]" not in HTML


def test_per_candidate_opt_in_and_confirmation_gate_send_control():
    assert 'button("Gửi bản đã che để nhận tư vấn", "ai-send"' in JS
    assert "aiSend.disabled = true" in JS
    assert 'byId("ai-opt-in").checked && byId("ai-confirm").checked' in JS
    assert "!aiPreviewReady || !consented" in JS
    assert "initializeAiConsent(item);" in JS
    assert 'body: JSON.stringify({ ...context, confirmed: true })' in JS


def test_request_generation_rejects_stale_preview_and_analyze_but_accepts_current():
    guard = JS[JS.index("function currentAiRequest"):JS.index(
        'aiPreview.addEventListener("click"')]
    assert "generation === aiRequestGeneration" in guard
    assert "aiCandidate.code === candidateId" in guard
    assert "aiRequestGeneration += 1" in JS
    route = JS[JS.index("async function routeDetail"):JS.index("function blankRule")]
    assert "aiRequestGeneration += 1" in route and "aiCandidate = null" in route
    preview = JS[JS.index('aiPreview.addEventListener("click"'):JS.index(
        'aiSend.addEventListener("click"')]
    analyze = JS[JS.index('aiSend.addEventListener("click"'):JS.index(
        'byId("source-actions").append')]
    for handler in (preview, analyze):
        assert "const generation = ++aiRequestGeneration" in handler
        assert handler.count("currentAiRequest(generation, candidateId)") >= 3
    assert 'json("/api/ui/ai/analyze"' in JS
    for value in ("off", "budget_exhausted", "blocked_injection", "schema_failure",
                  "connection_failed", "config_invalid"):
        assert re.search(rf"\b{value}: \"[^\"]+\"", JS)
    assert "ai-demo-state" not in HTML + JS
    assert "aiPreviewReady = false" in analyze
    assert 'byId("ai-confirm").disabled = true' in analyze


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
    assert "response.text" not in JS
    assert 'catch (_error)' in JS[JS.index('aiPreview.addEventListener("click"'):]
