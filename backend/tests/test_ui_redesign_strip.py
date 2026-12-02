from html.parser import HTMLParser
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.config import Settings
from app.main import create_app


STATIC = Path(__file__).parents[1] / "app/web/static"
HTML = (STATIC / "index.html").read_text(encoding="utf-8")
CSS = (STATIC / "app.css").read_text(encoding="utf-8")
JS = (STATIC / "app.js").read_text(encoding="utf-8")


class Tags(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))


def test_every_demo_list_criterion_matches_detail_without_reason(tmp_path):
    settings = Settings(data_dir=tmp_path, demo_mode=True,
        demo_password=SecretStr("synthetic-demo-password"),
        demo_secret=SecretStr("synthetic-demo-secret-" * 2))
    api = TestClient(create_app(settings), base_url="https://demo.example")
    assert api.post("/demo/login", data={"password": "synthetic-demo-password"},
        follow_redirects=False).status_code == 303

    response = api.get("/api/candidates", params={"session_id": settings.demo_session_id})
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 21
    for item in items:
        detail = api.get(f"/api/candidates/{item['code']}",
            params={"session_id": settings.demo_session_id}).json()
        keys = ("id", "label", "status", "group", "weight")
        expected = [{key: criterion[key] for key in keys} for criterion in detail["fit"]["criteria"]]
        assert item["fit"]["criteria"] == expected
        assert all(set(criterion) == set(keys) for criterion in item["fit"]["criteria"])
        summary = ("percent", "met", "known", "unknown", "level", "coverage")
        assert {key: item["fit"][key] for key in summary} == {
            key: detail["fit"][key] for key in summary}
        assert all("reason" in criterion for criterion in detail["fit"]["criteria"])


def test_table_has_ordered_accessible_strip_legend_and_merged_dossier_column():
    table = HTML[HTML.index('class="table-scroll"'):HTML.index("</table>",
        HTML.index('class="table-scroll"'))]
    parser = Tags()
    parser.feed(table)
    assert [attrs.get("scope") for tag, attrs in parser.tags if tag == "th"] == ["col"] * 9
    headings = ["Ứng viên", "Vị trí", "Kinh nghiệm", "Kinh nghiệm thực tế", "Khoảng cách", "Mức phù hợp",
        "AI ước tính", "Hồ sơ", "Đánh giá"]
    assert [table.index(f'<th scope="col">{heading}</th>') for heading in headings] == sorted(
        table.index(f'<th scope="col">{heading}</th>') for heading in headings)
    assert '<th scope="col">% đáp ứng</th>' not in table
    assert '<th scope="col">Cần làm</th>' not in table
    assert "Ô tiêu chí: điều kiện bắt buộc, rồi tiêu chí cộng điểm" in HTML  # legend label
    assert 'class="criteria-legend" aria-label="Chú giải tiêu chí"' in HTML

    assert "for (const criterion of criteria)" in JS
    assert 'fitStrip.setAttribute("role", "img")' in JS
    assert 'fitStrip.setAttribute("aria-label", criteria.map((criterion)' in JS
    assert 'block.setAttribute("title", `${criterion.label}: ${stateName(criterion.status)}`)' in JS
    assert '"Chưa có tiêu chí cho vị trí này"' in JS and "fitValue.title = " in JS
    for token, value in (("--fit-met", "#0A5F6B"),
            ("--fit-not-met-bg", "#FCEBD3"),
            ("--fit-not-met-border", "#B86A00"), ("--fit-unknown", "#7C8A8C")):
        assert f"{token}: {value};" in CSS
    for state, token in (("met", "--fit-met"), ("not_met", "--fit-not-met-bg"),
            ("unknown", "--fit-unknown")):
        assert f".list-fit-strip i.{state}" in CSS and f"var({token})" in CSS
    for text in ('"Đủ hồ sơ"', '`Thiếu ${missing.join(", ")}`', '"Chưa có quy định"'):
        assert text in JS
    assert 'cell(row, "Cần làm"' not in JS
    assert 'td[data-label="Vị trí"]' in CSS and "word-break: normal" in CSS


def test_quick_view_is_sentence_case_complete_and_keeps_functional_ids():
    quick = HTML[HTML.index('<aside id="candidate-quick-view"'):HTML.index("</aside>",
        HTML.index('<aside id="candidate-quick-view"'))]
    assert quick.index('id="quick-view-fit-percent"') < quick.index('id="quick-view-fit"')
    assert quick.index('id="quick-view-fit"') < quick.index('id="quick-view-ai"')
    for heading in ("Tiêu chí của vị trí", "Tóm tắt AI", "AI ước tính phù hợp",
            "Đánh giá của nhân sự"):
        assert f">{heading}<" in quick
        assert f">{heading.upper()}<" not in quick
    for element_id in ("quick-view-heading", "quick-view-meta", "quick-view-fit-percent",
            "quick-view-fit-count", "quick-view-fit", "quick-view-ai-summary",
            "quick-view-verify", "quick-view-notes", "quick-view-strengths", "quick-view-gaps",
            "quick-view-ai-fit", "quick-view-ai-fit-chip", "quick-view-evaluation",
            "quick-view-profile", "quick-view-cv"):
        assert f'id="{element_id}"' in quick
        assert f'byId("{element_id}")' in JS
    assert 'id="quick-view-ai"' in quick
    assert 'id="quick-view-evaluation-editor"' in quick
    assert "quick-view-fit-strip" not in HTML + JS + CSS
    assert "Tham khảo, không phải quyết định tuyển dụng." in quick
    assert "criterion.reason" in JS
    assert 'renderEvaluationEditor("quick-view-evaluation-editor"' in JS
    assert "Mở hồ sơ đầy đủ" in quick and "Xem CV" in quick
    assert "function renderQuickView" in JS and "function openQuickView" in JS
