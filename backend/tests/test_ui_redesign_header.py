"""Regression coverage for the issue #190 application header and local fonts."""

from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from fastapi import HTTPException
import pytest

from app.config import Settings
from app.main import create_app


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def local_client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def test_single_header_has_brand_tabs_notice_actions_and_demo_link():
    parser = Tags()
    parser.feed(HTML)
    tags = parser.tags
    assert "<title>Vinmec Talent Acquisition</title>" in HTML
    assert '<span class="mark" aria-hidden="true">V</span>' in HTML
    assert '<strong>Vinmec Talent Acquisition</strong>' in HTML
    assert not any(tag == "aside" and attrs.get("class") == "side" for tag, attrs in tags)
    assert 'class="head list-view"' not in HTML

    header_start = HTML.index('<header class="app-header">')
    header_end = HTML.index("</header>", header_start)
    header = HTML[header_start:header_end]
    nav_start = header.index('<nav id="primary-nav"')
    nav_end = header.index("</nav>", nav_start)
    nav = header[nav_start:nav_end]
    assert "Sắp có" not in nav
    assert 'id="candidate-nav" href="#main"' in nav
    assert 'id="rules-nav" href="#positions"' in nav
    assert 'id="header-actions"' in header
    assert 'id="safety-notice-toggle"' in header and 'aria-expanded="false"' in header
    assert 'href="/demo/logout"' in header

    assert "Không có xác thực.</strong> Chỉ sử dụng trên máy này (loopback 127.0.0.1). Không chia sẻ dịch vụ lên mạng." in HTML
    assert "Dữ liệu thật có thể chứa thông tin nhạy cảm. Không chia sẻ màn hình hoặc kết quả tải xuống." in HTML
    assert HTML.count('role="note"') >= 3


def test_font_allowlist_serves_all_assets_and_rejects_adjacent_paths(tmp_path):
    api = local_client(tmp_path)
    names = [
        f"be-vietnam-pro-{subset}-{weight}-normal.woff2"
        for subset in ("latin", "latin-ext", "vietnamese")
        for weight in (400, 600, 700)
    ]
    for name in names:
        response = api.get(f"/ui/fonts/{name}")
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("font/woff2")
        assert response.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
    assert api.get("/ui/fonts/OFL.txt").status_code == 200
    for path in ("/ui/fonts/other.woff2", "/ui/fonts/%2e%2e%2fapp.js", "/ui/whatever"):
        assert api.get(path, follow_redirects=False).status_code == 404
    from app.web.page import font
    with pytest.raises(HTTPException) as rejected:
        font("../app.js")
    assert rejected.value.status_code == 404


def test_notice_script_preserves_real_data_condition_and_keyboard_close():
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    assert 'byId("real-data-banner").hidden = true' in js
    assert 'textContent = "Chỉ trên máy này"' in js
    assert 'noticeToggle.closest(".notice-wrap")' in js
    assert 'noticeWrap.addEventListener("keydown"' in js
    assert 'event.key === "Escape"' in js
    assert "noticeToggle.focus()" in js
