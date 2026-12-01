from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")


def test_upload_steps_leave_picker_and_dialog_contract_intact():
    assert HTML.index("1 · Bảng tính (.xlsx)") < HTML.index("2 · Thư mục hồ sơ")
    for field in ("sheet-file", "attachment-folder", "attachment-files"):
        assert f'for="{field}"' in HTML
        assert f'id="{field}" type="file"' in HTML
    assert "multiple webkitdirectory" in HTML
    assert 'id="upload-selection-summary" role="status" aria-live="polite"' in HTML
    assert "Tối đa 500 tệp đính kèm · 10 MB/tệp" in HTML
    assert 'button("Hủy", "cancel-import", closeDialog)' in JS
    assert 'button("Tải lên", "start-upload", startUpload, "primary")' in JS
    assert 'byId("attachment-folder").addEventListener("change", addSelectedFolder)' in JS
    assert 'byId("sheet-file").addEventListener("change", updateUploadSelection)' in JS
    assert 'sheetSelection.textContent = sheet ? `✓ ${sheet.name}`' in JS
    assert 'document.addEventListener("keydown", trapDialogFocus)' in JS


def test_positions_keep_editor_controls_and_show_configured_state():
    for target in ("positions-heading", "position-rows", "rule-editor", "document-rules",
                   "min-experience", "min-education", "fit-criteria", "fit-error", "rules-actions"):
        assert f'id="{target}"' in HTML
    assert "Giấy tờ bắt buộc" in HTML
    assert "Tiêu chí cộng điểm (tổng trọng số 100%)" in HTML
    assert "Không cho phép tiêu chí về tuổi" in HTML
    assert "} else if (!rulesData.rules.positions[position]) {" in JS
    assert '"mặc định · chờ HR"' in JS
    assert '"chưa có quy định", "position-unconfigured"' in JS
    assert 'button("×", undefined,' in JS and 'aria-label", "Xóa tiêu chí"' in JS
    assert 'button("+ Thêm tiêu chí", "add-fit-criterion"' in JS
    assert 'totalElement.textContent = `Tổng: ${total}% / 100%`' in JS
    assert 'button("Lưu", "save-rules", saveRules, "primary")' in JS
    assert "@media (min-width: 1100px)" in CSS


def test_upload_footer_precedes_smartsheet_and_follows_limits():
    assert HTML.index("10 MB/tệp") < HTML.index('class="actions upload-footer"')
    assert HTML.index('id="upload-actions"') < HTML.index("<summary>Kết nối Smartsheet</summary>")
    assert '<details class="way">' in HTML


def test_upload_pickers_have_visible_vietnamese_buttons_and_no_native_tab_stop():
    assert 'id="sheet-file" type="file" accept=".xlsx" hidden' in HTML
    assert 'id="attachment-files" type="file" accept=".pdf,.docx" multiple hidden' in HTML
    assert 'id="attachment-folder" type="file" accept=".pdf,.docx" multiple webkitdirectory hidden' in HTML
    for control, picker, field, label in (
        ("sheetPicker", "pick-sheet", "sheet-file", "Chọn tệp"),
        ("attachmentPicker", "pick-attachments", "attachment-files", "Chọn tệp hồ sơ"),
    ):
        assert f'const {control} = byId("{field}")' in JS
        assert f'{control}.after(button("{label}", "{picker}", () => {control}.click()))' in JS
    assert 'button("Chọn thư mục", "add-folder", () => byId("attachment-folder").click())' in JS
    assert 'requestAnimationFrame(() => byId("pick-sheet").focus())' in JS
    assert '!element.disabled && !element.hidden' in JS
    assert 'element.closest("details:not([open])")' in JS


def test_selection_status_updates_only_while_idle_and_clears_when_ready():
    selection = JS.split("function updateUploadSelection() {")[1].split("function addSelectedFolder()")[0]
    assert 'const uploading = byId("start-upload").disabled' in selection
    assert "if (!uploading) clearUploadError()" in selection
    assert 'if (!uploading) {\n    const status = byId("upload-status")' in selection
    assert 'if (!sheet && !files.length) status.textContent = "Chưa chọn tệp để tải lên."' in selection
    assert "else if (!validSheet || !queued)" in selection
    assert 'else status.textContent = ""' in selection


def test_criteria_labels_align_above_wider_name_fields():
    assert "grid-template-columns: minmax(0, 1.6fr) minmax(0, 1fr) 108px 44px" in CSS
    assert ".fit-criterion label {\n  display: grid;" in CSS


def test_individual_selection_feedback_bounds_names_and_clears_only_its_picker():
    selection = JS.split("if (individualFiles.length) {")[1].split("for (const [folder, paths]")[0]
    assert 'individualFiles.slice(0, 3).map(file => file.name)' in selection
    assert 'const remaining = individualFiles.length - 3' in selection
    assert 'make("span", `✓ ${individualFiles.length} tệp:' in selection
    assert 'attachmentPicker.value = "";\n      updateUploadSelection();\n      byId("pick-attachments").focus();' in selection
    assert "selectedFolderFiles" not in selection
    assert 'aria-label="Tệp và thư mục đã chọn"' in HTML


def test_document_chips_have_exclusive_pressed_state_and_preserve_rule_arrays():
    assert 'row.setAttribute("role", "group")' in JS
    assert 'querySelectorAll("input, select, textarea, .document-rule button")' in JS
    assert 'chip.setAttribute("aria-pressed", String(chip.value === level))' in JS
    assert 'chip.getAttribute("aria-pressed") === "true" ? "none" : value' in JS
    assert 'setDocumentLevel(byId(`rule-${kind}`), level)' in JS
    assert 'querySelector(\'[aria-pressed="true"]\')?.value' in JS
    assert 'if (level === "required") rule.required.push(kind)' in JS
    assert 'if (level === "optional") rule.optional.push(kind)' in JS
    assert '.document-rule button {\n  min-width: 44px;\n  min-height: 44px;' in CSS
