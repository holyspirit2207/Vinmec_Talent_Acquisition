from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"
HTML = (STATIC / "index.html").read_text()
JS = (STATIC / "app.js").read_text()
EDITOR = JS[JS.index("function renderEvaluationEditor("):JS.index("function renderQuickView(")]


def test_both_views_use_the_labeled_keyboard_accessible_editor():
    for container in ("quick-view-evaluation-editor", "detail-evaluation-editor"):
        assert f'id="{container}"' in HTML
        assert f'renderEvaluationEditor("{container}", item' in JS
    assert '<datalist id="hr-evaluation-suggestions">' in HTML
    assert 'input.setAttribute("list", "hr-evaluation-suggestions")' in EDITOR
    assert 'make("label", "Đánh giá CV")' in EDITOR and "label.htmlFor = input.id" in EDITOR
    assert 'event.key === "Enter"' in EDITOR
    for label in ("Lưu", "Dùng giá trị trong bảng tính", "Đã lưu",
                  "Phù hợp, mời phỏng vấn", "Chưa có nhu cầu vị trí này", "Không phù hợp"):
        assert label in JS
    assert "data.facets.cv_evaluation" in JS


def test_editor_uses_text_nodes_and_disables_demo_writes():
    assert 'status.setAttribute("role", "status")' in EDITOR
    assert 'status.textContent = error.message === "invalid_evaluation"' in EDITOR
    assert "chọn Dùng giá trị trong bảng tính" in EDITOR
    assert 'quickViewValue.textContent = value || "Chưa đánh giá"' in EDITOR
    assert "innerHTML" not in JS
    demo_block = EDITOR[EDITOR.index("if (demoMode)"):EDITOR.index("const label")]
    assert "Bản demo chỉ đọc." in demo_block and "return;" in demo_block
    assert 'reset.hidden = source !== "saved"' in EDITOR
    assert "await loadCandidates(true)" in EDITOR


def test_hr_evaluation_note_matches_storage():
    assert "Nguồn: Smartsheet · chỉ đọc" not in HTML
    assert "Chưa đồng bộ lên Smartsheet" in HTML
    assert 'byId("hr-evaluation-storage-note").hidden = demoMode' in EDITOR


def test_evaluation_copy_does_not_claim_values_are_saved_on_this_machine():
    content = HTML + JS
    assert "Đã lưu trên máy này" not in content
    assert "Lưu trên máy này · chưa đồng bộ lên Smartsheet" not in content
