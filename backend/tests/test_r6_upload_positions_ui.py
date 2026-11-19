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
    assert "Tiêu chí đánh giá mức phù hợp (cho AI)" in HTML
    assert "Không cho phép tiêu chí về tuổi" in HTML
    assert 'if (!rulesData.rules.positions[position] && !rulesData.rules.blocks[position])' in JS
    assert '"chưa có quy định", "position-unconfigured"' in JS
    assert 'button("×", undefined,' in JS and 'aria-label", "Xóa tiêu chí"' in JS
    assert 'button("+ Thêm tiêu chí", "add-fit-criterion"' in JS
    assert 'totalElement.textContent = `Tổng: ${total}% / 100%`' in JS
    assert 'button("Lưu", "save-rules", saveRules, "primary")' in JS
    assert "@media (min-width: 1100px)" in CSS
