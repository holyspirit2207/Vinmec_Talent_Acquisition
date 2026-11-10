import re
from html.parser import HTMLParser
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app/web/static"


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.labels = []

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        self.tags.append((tag, values))
        if tag == "label":
            self.labels.append(values)


def test_m3_ui_upload_labelled_inputs():
    parser = Tags()
    parser.feed((STATIC / "index.html").read_text())
    inputs = {attrs.get("id"): attrs for tag, attrs in parser.tags if tag == "input"}
    labelled = {attrs.get("for") for attrs in parser.labels}
    assert inputs["sheet-file"].get("accept") == ".xlsx"
    assert inputs["attachment-files"].get("accept") == ".pdf,.docx"
    assert "multiple" in inputs["attachment-files"]
    assert {"sheet-file", "attachment-files"} <= labelled
    html = (STATIC / "index.html").read_text()
    assert "Bảng tính ứng viên" in html and "Hồ sơ đính kèm" in html


def test_m3_ui_upload_banner_and_loopback_notice_kept():
    html = (STATIC / "index.html").read_text()
    expected = '<div class="no-auth" role="note"><strong>Không có xác thực.</strong> Chỉ sử dụng trên máy này (loopback 127.0.0.1). Không chia sẻ dịch vụ lên mạng.</div>'
    assert expected in html


def test_m3_ui_upload_no_external_resources():
    for name in ("index.html", "app.css", "app.js"):
        text = (STATIC / name).read_text()
        assert not re.search(r'(?:src|href)=["\']https?://|url\(["\']?https?://', text, re.I)


def test_m3_ui_upload_no_unsafe_dom_sinks():
    javascript = (STATIC / "app.js").read_text()
    for sink in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write"):
        assert sink not in javascript
    assert "file.display_name" in javascript and "textContent = file.display_name" in javascript
