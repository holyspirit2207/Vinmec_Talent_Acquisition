"""Pure weighted AI fit estimate from validated per-criterion ratings."""

from __future__ import annotations

from collections.abc import Mapping, Sequence


VALUES = {"met": 1.0, "partly": 0.5, "not_met": 0.0}


def calculate_fit_estimate(criteria: Sequence[Mapping[str, object]],
        ratings: Sequence[Mapping[str, object]]) -> dict[str, object]:
    by_id = {item.get("id"): item for item in ratings}
    known_weight = 0
    weighted = 0.0
    rows = []
    for criterion in criteria:
        identifier = criterion["id"]
        rating_item = by_id.get(identifier, {})
        rating = rating_item.get("rating", "unknown")
        weight = criterion["weight"]
        if rating in VALUES:
            known_weight += weight
            weighted += weight * VALUES[rating]
        else:
            rating = "unknown"
        evidence = rating_item.get("evidence", {})
        rows.append({"id": identifier, "label": criterion["label"], "weight": weight,
            "rating": rating, "quote": evidence.get("text", "") if rating != "unknown" else ""})
    total = sum(criterion["weight"] for criterion in criteria) or 100
    coverage = known_weight / total
    percent = round(100 * weighted / known_weight) if coverage >= 0.6 else None
    return {"percent": percent, "coverage": coverage,
        "reason": None if percent is not None else "Chưa đủ dữ liệu", "criteria": rows}
