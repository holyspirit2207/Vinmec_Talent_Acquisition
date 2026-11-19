"""Regression coverage for the stacked candidate list and empty-fit rows."""

import re
from pathlib import Path


STATIC = Path(__file__).parents[1] / "app" / "web" / "static"


def test_stacked_columns_and_no_rules_presentation():
    css = (STATIC / "app.css").read_text(encoding="utf-8")
    js = (STATIC / "app.js").read_text(encoding="utf-8")
    stacked = css.split("@media (min-width: 861px) and (max-width: 1180px) {", 1)[1]
    stacked = stacked.split("\n}\n", 1)[0]

    assert ".candidate-list-layout table { table-layout: fixed; }" in stacked
    hidden = re.search(r"([^{}]+)\{ display: none; \}", stacked)[1]
    assert re.findall(r"(th|td):nth-child\((\d+)\)", hidden) == [
        ("th", "4"), ("td", "4"), ("th", "6"), ("td", "6"),
    ]

    badge = css.split(".table-scroll .document-summary .chip {", 1)[1].split("}", 1)[0]
    assert "max-width: 100%;" in badge
    assert "white-space: normal;" in badge
    desktop = css.split("@media (max-width: 860px)", 1)[0]
    assert 'td[data-label="% đáp ứng"]' not in desktop
    assert re.search(r"\.list-fit-strip \{[^}]*flex-wrap: wrap;", css)
    assert "if (fitCell && fitStrip.children.length) fitCell.append(fitStrip);" in js
