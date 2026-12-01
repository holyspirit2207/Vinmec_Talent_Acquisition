from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text()
SCRIPT = (STATIC / "app.js").read_text()
STYLE = (STATIC / "app.css").read_text()


def test_header_keeps_breadcrumb_back_and_identity_fields():
    for value in ('id="detail-crumb"', "← Quay lại danh sách", 'id="detail-name"',
            'id="detail-status"', "item.code", "item.position", "item.department",
            "item.submitted_date"):
        assert value in HTML + SCRIPT


def test_header_has_vietnamese_dossier_chip():
    assert '"Hồ sơ · Đủ hồ sơ"' in SCRIPT
    assert '"Hồ sơ · Cần bổ sung"' in SCRIPT


def test_checklist_uses_every_api_item_and_fixed_document_labels():
    assert "for (const item of items)" in SCRIPT
    for label in ("CV", "Bằng tốt nghiệp", "Chứng chỉ hành nghề",
            "Giấy khám sức khỏe", "Thư giới thiệu"):
        assert label in SCRIPT


def test_checklist_has_fixed_present_missing_optional_states():
    for value in ('item.status === "present"', 'item.status === "missing"',
            '"Có"', '"Thiếu"', '"Tùy chọn"'):
        assert value in SCRIPT


def test_checklist_shows_filenames_and_switches_to_file():
    assert "file.display_name" in SCRIPT
    assert "selectDocument(item.files[0].file_id)" in SCRIPT
    assert "showDocument(file)" in SCRIPT


def test_checklist_activation_supports_enter_and_space():
    assert 'event.key === "Enter" || event.key === " "' in SCRIPT
    assert 'row.setAttribute("role", "button")' in SCRIPT


def test_basic_fit_detail_lists_status_symbols_and_reasons():
    assert 'id="fit-heading">Tiêu chí của vị trí' in HTML
    assert "renderFit(item.fit)" in SCRIPT
    assert 'met: ["Đạt", "✓"]' in SCRIPT and 'not_met: ["Chưa đạt", "✕"]' in SCRIPT
    assert 'unknown: ["Chưa rõ", "?"]' in SCRIPT
    assert "item.reason" in SCRIPT
    assert '[["must", "Điều kiện bắt buộc"], ["docs", "Hồ sơ đính kèm (không ảnh hưởng mức)"]' in SCRIPT


def test_facts_show_experience_education_and_position():
    for label in ('addFact("Kinh nghiệm"', 'addFact("Trình độ"', 'addFact("Vị trí"'):
        assert label in SCRIPT


def test_experience_shows_computed_stated_and_differs_flag():
    assert "Tổng thời gian trong phần tóm tắt" in SCRIPT
    assert "số năm đã khai" in SCRIPT
    assert 'statuses.has("differs_over") || statuses.has("differs_under")' in SCRIPT


def test_unparseable_and_unknown_experience_are_neutral():
    for status in ("unparsed_segments", "input_truncated", "end_before_start"):
        assert status in SCRIPT
    assert 'unknown ? "neutral"' in SCRIPT
    assert SCRIPT.count("Cần xem thủ công") >= 5


def test_education_uses_contract_vocabulary_only():
    for value in ("high_school", "vocational", "college", "bachelor", "master", "doctorate"):
        assert value in SCRIPT
    assert 'educationLabels[item.requirements.min_education]' in SCRIPT


def test_previous_next_follow_current_filtered_list_and_disable_ends():
    assert "currentCandidateItems = data.items" in SCRIPT
    assert "currentCandidateItems.findIndex" in SCRIPT
    assert "previous.disabled = index <= 0" in SCRIPT
    assert "next.disabled = index < 0 || index >= currentCandidateItems.length - 1" in SCRIPT


def test_navigation_is_labelled_keyboard_native_and_visibly_focused():
    assert 'setAttribute("aria-label", "Ứng viên trước")' in SCRIPT
    assert 'setAttribute("aria-label", "Ứng viên sau")' in SCRIPT
    assert "button:focus-visible" in STYLE


def test_wide_layout_and_narrow_stack_are_explicit():
    assert "grid-template-columns: minmax(300px, 340px) minmax(420px, 1fr) minmax(0, 400px)" in STYLE
    narrow = STYLE[STYLE.index("@media (max-width: 1100px)"):]
    assert ".detail-layout" in narrow and "grid-template-columns: minmax(0, 1fr)" in narrow
    assert ".document-card { position: static; }" in narrow


def test_evaluation_ai_and_security_banner_contracts_remain():
    assert "Chưa đồng bộ lên Smartsheet" in HTML
    assert 'byId("hr-evaluation-storage-note").hidden = demoMode' in SCRIPT
    assert 'aiTab.setAttribute("aria-disabled", "true")' in SCRIPT and "aiTab.disabled = true" in SCRIPT
    assert 'class="no-auth"' in HTML


def test_saved_ai_result_reuses_existing_view_and_shows_local_timestamp():
    assert "renderAiResult(item.ai_result)" in SCRIPT
    assert "Kết quả AI lúc ${hour}:${minute}" in SCRIPT
    assert 'id="ai-result-time"' in HTML


def test_dynamic_detail_data_uses_safe_dom_apis():
    detail = SCRIPT[SCRIPT.index("function selectDocument("):SCRIPT.index("async function routeDetail(")]
    assert ".innerHTML" not in detail
    assert ".textContent" in detail and ".setAttribute(" in detail


def test_no_external_ui_dependency_or_new_route():
    assert "http://" not in HTML and "https://" not in HTML
    assert "@import" not in STYLE
    assert "`/api/candidates/${code}?session_id=" in SCRIPT
    assert "`/api/candidates?${params}`" in SCRIPT
