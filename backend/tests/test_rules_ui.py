import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


def test_position_navigation_and_distinct_screen_exist():
    assert 'id="rules-nav" href="#positions"' in HTML
    assert 'id="rules-view" hidden' in HTML
    assert 'location.hash === "#positions"' in JS
    assert "Vị trí tuyển dụng" in HTML
    assert 'byId("position-head").append(positionHeadRow)' in JS


def test_loaded_positions_have_candidate_counts_and_keyboard_selection():
    assert 'id="position-rows"' in HTML
    assert 'json(`/api/candidates/position-counts?${params}`)' in JS
    assert "new Map(Object.entries(ruleCandidateCounts))" in JS
    assert "page_size" not in JS[JS.index("async function loadRuleCandidateCounts"):
        JS.index("async function loadRulesScreen")]
    assert 'row.tabIndex = 0' in JS
    assert 'event.key === "Enter"' in JS
    assert '`${position}, ${counts.get(position) || 0} ứng viên`' in JS


def test_all_document_types_offer_the_three_vietnamese_levels():
    for kind in ("cv", "degree", "practising_certificate", "health_certificate",
                 "recommendation_letter"):
        assert f'["{kind}",' in JS
    for value, label in (("required", "Bắt buộc"), ("optional", "Tùy chọn")):
        assert f'["{value}", "{label}"]' in JS
    assert 'chip.setAttribute("aria-label", `${label}: ${text}`)' in JS
    assert 'chip.getAttribute("aria-pressed") === "true" ? "none" : value' in JS


def test_experience_and_education_controls_match_api_contract():
    assert 'id="min-experience" type="number" min="0" max="60"' in HTML
    for level in ("high_school", "vocational", "college", "bachelor", "master", "doctorate"):
        assert f'value="{level}"' in HTML
    assert 'rule.min_experience_years = years === "" ? null : Number(years)' in JS


def test_copy_rule_updates_form_without_saving_implicitly():
    assert 'id="copy-position"' in HTML
    assert 'byId("copy-position").addEventListener("change"' in JS
    assert "setDocumentLevels(rule)" in JS
    assert "Hãy chọn Lưu để xác nhận." in JS


def test_alias_preview_uses_only_counts_already_loaded_by_screen():
    assert 'id="alias-preview"' in HTML
    assert 'ruleCandidateCounts[alias] || 0' in JS
    preview = JS[JS.index("function updateAliasPreview"):
        JS.index("async function loadRuleCandidateCounts")]
    assert "fetch(" not in preview and "json(" not in preview
    assert "ứng viên sẽ được gộp" in preview


def test_save_uses_only_existing_rules_api_and_preserves_form_on_error():
    save = JS[JS.index("async function saveRules"):JS.index('window.addEventListener("hashchange"')]
    assert 'json("/api/rules"' in save and 'method: "PUT"' in save
    assert "reset" not in save and "showRule(" not in save
    assert 'status.textContent = ruleMessages[error.message]' in save
    assert 'button("Lưu", "save-rules", saveRules, "primary")' in JS


def test_fixed_error_codes_map_to_fixed_vietnamese_copy_without_server_text():
    for code in ("rules_invalid", "rules_too_large", "rules_target_unsafe",
                 "rules_write_failed", "completeness_config_invalid", "forbidden_client",
                 "forbidden_host", "forbidden_origin", "unsupported_media_type"):
        assert re.search(rf"\b{code}: \"[^\"]+\"", JS)
    assert "response.text" not in JS
    assert "body.error.code" in JS


def test_dynamic_content_uses_safe_dom_apis_only():
    assert "innerHTML" not in JS
    assert "insertAdjacentHTML" not in JS
    assert "textContent" in JS and "setAttribute" in JS and "replaceChildren" in JS


def test_accessibility_keeps_banners_labels_focus_and_keyboard_path():
    assert 'class="no-auth" role="note"' in HTML
    assert 'class="real-data" role="note"' in HTML
    assert 'id="safety-notice-toggle"' in HTML
    for target in ("copy-position", "min-experience", "min-education", "alias-name"):
        assert f'for="{target}"' in HTML
    assert ":focus-visible" in CSS and "outline: 3px solid var(--focus)" in CSS
    assert 'lang="vi"' in HTML


def test_no_framework_cdn_external_font_or_new_route():
    combined = HTML + CSS + JS
    assert not re.search(r"https?://|@import|React|Vue|Angular|bootstrap", combined, re.IGNORECASE)
    api_paths = set(re.findall(r'["`](/api/[^"`?$]+)', JS))
    assert "/api/rules" in api_paths
    assert not any(path.startswith("/api/rules/") for path in api_paths)


def test_empty_success_and_error_states_have_distinct_visible_copy():
    assert "Chưa có vị trí trong dữ liệu đã tải." in HTML
    assert "Đã lưu quy định." in JS
    assert "Không thể lưu quy định. Vui lòng thử lại." in JS
    assert '`${position} — yêu cầu`' in JS


def test_static_sources_remain_conventionally_formatted():
    for name in ("index.html", "app.css", "app.js"):
        lines = (STATIC / name).read_text(encoding="utf-8").splitlines()
        allowed = [line for line in lines if name == "index.html"
                   and 'class="no-auth" role="note"' in line]
        assert [line for line in lines if len(line) > 120] == allowed, name
