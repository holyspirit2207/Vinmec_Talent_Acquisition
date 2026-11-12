import re
from pathlib import Path


ROOT = Path(__file__).parents[2]
DEMO = ROOT / "docs" / "DEMO.md"


def test_demo_walkthrough_documents_required_safety_and_flow():
    text = DEMO.read_text(encoding="utf-8")
    required = (
        "bash scripts/start.sh",
        "scripts/start.ps1",
        "py -3",
        "127.0.0.1:8765",
        "http://127.0.0.1:8765/ui",
        "NO AUTHENTICATION",
        "SYNTHETIC",
        "--form-demo",
        "/tmp/vinmec-form-demo",
        "quick filters",
        "checklist",
        "prev/next",
        "Smartsheet",
        "partial",
        "failed",
        "retry",
        "Tải ZIP",
        "UI_REAL_DATA_ENABLED",
        "APP_PORT=8765",
        "DATA_DIR=/tmp/vinmec-demo-data",
        "Tải thư mục",
        "nguồn demo tích hợp riêng",
        "Panel tóm tắt upload cũ",
        "SOURCE_XLSX_PATH",
        "ATTACHMENTS_DIR",
        "upload box",
        "attachment viewer",
        "CV reading",
        "AI",
        "Login/auth",
        "Hosting",
    )
    assert all(phrase in text for phrase in required)
    assert "0.0.0.0" in text and "chia sẻ màn hình" in text
    assert "UV-00001" in text and "completeness_rules.json" in text


def test_every_repository_path_in_demo_exists():
    text = DEMO.read_text(encoding="utf-8")
    paths = set(re.findall(r"(?:scripts|backend|docs)/[A-Za-z0-9_.\-/]+", text))
    assert paths
    assert not [path for path in paths if not (ROOT / path).exists()]
