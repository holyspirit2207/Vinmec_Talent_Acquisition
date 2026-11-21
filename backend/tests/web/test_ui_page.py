import json
import re
from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

BACKEND = Path(__file__).parents[2]
STATIC = BACKEND / "app/web/static"
SCENARIO = BACKEND.parent / "docs/evidence/m2_ui_demo.scenario.json"


def client(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))

    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)

    return TestClient(loopback, base_url="http://127.0.0.1:8000")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_fixed_ui_routes_and_csp(tmp_path):
    api = client(tmp_path)
    expected = {"/ui": "text/html", "/ui/app.css": "text/css", "/ui/app.js": "text/javascript"}
    for path, media_type in expected.items():
        response = api.get(path)
        assert response.status_code == 200
        assert response.headers["content-type"].startswith(media_type)
        assert response.headers["content-security-policy"] == "default-src 'self'; frame-ancestors 'none'"
    for path in ("/ui/", "/ui/anything"):
        assert api.get(path, follow_redirects=False).status_code == 404


def test_page_has_no_external_resources_framework_or_inner_html():
    combined = "\n".join(path.read_text() for path in STATIC.iterdir() if path.is_file())
    assert not re.search(r"https?://|//cdn\.|innerHTML", combined)
    assert not re.search(r"react|vue|angular|bootstrap|jquery", combined, re.I)


def test_accessible_html_structure():
    parser = Tags()
    parser.feed((STATIC / "index.html").read_text())
    tags = parser.tags
    assert ("html", {"lang": "vi"}) in tags
    assert any(tag == "meta" and attrs.get("name") == "viewport" for tag, attrs in tags)
    assert any(tag == "a" and attrs.get("class") == "skip-link" for tag, attrs in tags)
    for required in ("main", "h1", "fieldset", "legend", "caption"):
        assert any(tag == required for tag, _ in tags)
    assert all(attrs.get("scope") == "col" for tag, attrs in tags if tag == "th")
    assert any(attrs.get("aria-live") == "polite" for _, attrs in tags)
    assert len([1 for tag, _ in tags if tag == "button"]) == 3
    assert any(tag == "input" and attrs.get("value") == "demo" and "autofocus" in attrs for tag, attrs in tags)


def test_focus_style_and_colour_contrast():
    css = (STATIC / "app.css").read_text()
    assert ":focus-visible" in css

    def luminance(hex_colour):
        channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        channels = [value / 12.92 if value <= .04045 else ((value + .055) / 1.055) ** 2.4 for value in channels]
        return .2126 * channels[0] + .7152 * channels[1] + .0722 * channels[2]

    def contrast(a, b):
        light, dark = sorted((luminance(a), luminance(b)), reverse=True)
        return (light + .05) / (dark + .05)

    for foreground, background in (("#17202a", "#f3f6f8"), ("#322400", "#ffdf7e"),
                                   ("#ffffff", "#a31221"), ("#ffffff", "#0a477e"),
                                   ("#123b63", "#ffffff"), ("#3d5368", "#ffffff")):
        assert contrast(foreground, background) >= 4.5


def test_permanent_banners_and_real_data_logic():
    html = (STATIC / "index.html").read_text()
    js = (STATIC / "app.js").read_text()
    assert 'class="no-auth"' in html and "Không có xác thực" in html and "127.0.0.1" in html
    assert 'id="real-data-banner"' in html and 'role="alert"' in html
    assert 'hidden = !job.real_data' in js
    assert "remove(" not in js


def test_ui_uses_polling_safe_fields_retry_and_download():
    js = (STATIC / "app.js").read_text()
    assert "setTimeout(poll, 1000)" in js
    assert "candidate_code" in js and "attachment_count" in js and "item.status" in js
    assert "/retry" in js and "/download" in js
    for forbidden in ("candidate_name", "filename", "cell_value", "item.url"):
        assert forbidden not in js


def test_scenario_lists_five_states_at_both_viewports():
    scenario = json.loads(SCENARIO.read_text())
    states = {"idle", "running", "partial_failed", "complete", "real_data_banner"}
    assert set(scenario["states"]) == states
    assert scenario["viewports"] == {"desktop": [1280, 800], "phone": [390, 844]}
    captures = {(item["state"], item["viewport"]) for item in scenario["captures"]}
    assert captures == {(state, viewport) for state in states for viewport in ("desktop", "phone")}


def test_scenario_has_ten_named_screenshots_and_runner_steps():
    scenario = json.loads(SCENARIO.read_text())
    expected = {f"{state}__{viewport}.png" for state in scenario["states"] for viewport in scenario["viewports"]}
    assert {item["shot"] for item in scenario["captures"]} == expected
    assert expected <= {step["shot"] for step in scenario["steps"] if "shot" in step}
    assert scenario["viewport"] == [1280, 800]
    assert scenario["url"] == "http://127.0.0.1:8765/ui"
    assert scenario["steps"][0] == {"key": "Tab", "times": 1}
    proof = scenario["steps"][1]
    assert proof["name"] == "run-focus-visible"
    assert "document.activeElement.id" in proof["eval"]
    assert "document.activeElement.matches(':focus-visible')" in proof["eval"]
    assert scenario["steps"][2] == {"shot": "idle__desktop.png"}
