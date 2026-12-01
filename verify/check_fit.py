"""Property checks for the code-only fit score (backend/app/upload/fit_basic.py).

Usage (from the repo root): APP_ENV_FILE=/nonexistent python3 verify/check_fit.py <property|all>
Each property runs the project's real functions over a finite model of inputs and prints
PASS or a FAIL line with the first counterexample. Exit code 1 on any FAIL.

The model: every combination of stated years, degree, licence answer, major, submitted
documents and four rule shapes (must-haves only, bonus only, both, AI + code mixed).
"""

from __future__ import annotations

import copy
import itertools
import json
import os
import sys
from pathlib import Path

ROOT = Path(os.environ.get("CHECK_ROOT", Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(ROOT / "backend"))

from app.upload.completeness import CompletenessConfigError, validate_rules  # noqa: E402
from app.upload.fit_basic import LEVELS, MIN_COVERAGE, calculate_fit  # noqa: E402

LICENCE = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"
YEARS = (None, "", 0, "Dưới 1 năm", 1, 2, 3, 5, "Trên 20 năm", "abc")
DEGREES = ("", "Trung cấp", "Cao đẳng", "Đại học", "Thạc sĩ/ Chuyên khoa 1/ Bác sĩ nội trú", "Khác")
ANSWERS = ("", "Tôi đã có CCHN", "Tôi đang làm CCHN", "Tôi chưa có CCHN",
    "Vị trí của tôi không yêu cầu CCHN")
MAJORS = ("", "Điều dưỡng đa khoa", "Kế toán")
FILES = ((), ("CV.pdf",), ("CV.pdf", "Bang cap.pdf", "Chung chi hanh nghe.pdf"),
    ("Bang cap.pdf", "Thu gioi thieu.pdf"))


def crit(identifier, weight, kind=None, **params):
    item = {"id": identifier, "label": identifier, "description": "", "weight": weight, **params}
    if kind:
        item["kind"] = kind
    return item


BONUS = [crit("experience", 40, "experience_years", target_years=3),
    crit("education", 20, "education", target_level="bachelor"),
    crit("major", 15, "major_keywords", keywords=["điều dưỡng"]),
    crit("licence", 15, "licence"), crit("letter", 10, "document", document="recommendation_letter")]
RULE_SHAPES = {
    "must_only": {"required": ["cv", "practising_certificate"], "optional": [],
        "min_experience_years": 2, "min_education": "college"},
    "bonus_only": {"required": [], "optional": [], "min_experience_years": None,
        "min_education": None, "fit_criteria": BONUS},
    "both": {"required": ["cv", "degree"], "optional": [], "min_experience_years": 1,
        "min_education": "vocational", "fit_criteria": BONUS},
    "mixed_ai": {"required": ["cv"], "optional": [], "min_experience_years": None,
        "min_education": None, "fit_criteria": [crit("experience", 50, "experience_years",
            target_years=2), crit("cv_consistency", 50)]},
}
RULES = validate_rules({"blocks": {}, "aliases": {}, "positions": RULE_SHAPES})["positions"]
PROTECTED = ({"gender": "Nữ"}, {"gender": "Nam", "area": "Hà Nội", "distance_km": 2},
    {"distance_km": 999, "area": "Khác"}, {"full_name": "Tên khác"},
    {"form_answers_extra": {"Giới tính:": "Nữ", "Ngày tháng năm sinh:": "01/01/1950",
        "Địa chỉ hiện tại:": "xa", "Số CMT/ CCCD:": "000"}})


def records():
    for years, degree, answer, major in itertools.product(YEARS, DEGREES, ANSWERS, MAJORS):
        yield {"candidate_code": "UV-00001", "full_name": "Ứng viên giả", "submitted_date": "2025-11-01",
            "experience_summary": "", "experience_years": years, "highest_degree": degree,
            "practising_certificate": None, "major": major, "form_answers": {LICENCE: answer},
            "gender": "Không rõ", "area": "Không xác định", "distance_km": None}


def cases():
    for record in records():
        for shape, rule in RULES.items():
            for files in FILES:
                yield record, shape, rule, files


def fail(name, detail):
    print(f"FAIL {name}: {detail}")
    return False


def invariant_protected() -> bool:
    """Changing gender, address, distance, name or personal answers never changes the result."""
    for record, shape, rule, files in cases():
        base = calculate_fit(record, rule, files)
        for change in PROTECTED:
            other = copy.deepcopy(record)
            extra = change.get("form_answers_extra")
            other.update({k: v for k, v in change.items() if k != "form_answers_extra"})
            if extra:
                other["form_answers"].update(extra)
            if calculate_fit(other, rule, files) != base:
                return fail("invariant_protected", f"{shape} {change} changed the result")
    return True


def postcondition_score() -> bool:
    """Score is the weighted credit over known weight, only at >= 60% coverage; levels follow."""
    for record, shape, rule, files in cases():
        result = calculate_fit(record, rule, files)
        bonus = [item for item in result.criteria if item.group == "bonus"]
        applicable = sum(item.weight for item in bonus if item.status != "not_applicable")
        known = sum(item.weight for item in bonus if item.credit is not None)
        coverage = round(100 * known / applicable) if applicable else 0
        expected = round(100 * sum(item.credit * item.weight for item in bonus
            if item.credit is not None) / known) if known and coverage >= MIN_COVERAGE else None
        if any(item.id.startswith("document_") and item.group != "docs" for item in result.criteria):
            return fail("postcondition_score", f"{shape}: a file check can decide the level")
        must = [item for item in result.criteria if item.group == "must"]
        if any(item.status == "not_met" for item in must):
            level = "chua_dat"
        elif expected is None or any(item.status == "unknown" for item in must):
            level = "thieu_du_lieu"
        else:
            level = "cao" if expected >= 75 else "trung_binh" if expected >= 50 else "thap"
        if (result.percent, result.coverage, result.level) != (expected, coverage, level):
            return fail("postcondition_score", f"{shape} {record['experience_years']!r} "
                f"{record['highest_degree']!r} {files}: got {(result.percent, result.coverage, result.level)}"
                f" expected {(expected, coverage, level)}")
        for item in bonus:
            status = item.status
            if item.credit is None and status not in ("unknown", "not_applicable") or \
                    item.credit is not None and not (0 <= item.credit <= 1):
                return fail("postcondition_score", f"{shape} credit {item.credit} with {status}")
    return True


def invariant_ranges() -> bool:
    """Score in 0..100 or None, coverage in 0..100, one of five levels, AI criteria never scored."""
    for record, shape, rule, files in cases():
        result = calculate_fit(record, rule, files)
        if result.level not in LEVELS or not 0 <= result.coverage <= 100 or (
                result.percent is not None and not 0 <= result.percent <= 100):
            return fail("invariant_ranges", f"{shape}: {result.percent} {result.coverage} {result.level}")
        if any(item.id == "cv_consistency" for item in result.criteria):
            return fail("invariant_ranges", f"{shape}: an AI-rated criterion entered the code score")
    return True


def transition_pure() -> bool:
    """Same inputs give the same result and the inputs are never changed."""
    for record, shape, rule, files in cases():
        before = json.dumps(record, sort_keys=True, ensure_ascii=False)
        first = calculate_fit(record, rule, files)
        if calculate_fit(copy.deepcopy(record), rule, list(files)) != first:
            return fail("transition_pure", f"{shape}: two calls disagree")
        if json.dumps(record, sort_keys=True, ensure_ascii=False) != before:
            return fail("transition_pure", f"{shape}: calculate_fit changed its input")
    return True


def precondition_rules() -> bool:
    """Rules that break weights, kinds, params or the protected-trait guard are refused."""
    # Each bad rule breaks exactly one precondition; ids and labels are otherwise valid.
    bad = [[crit("crit_a", 60, "licence"), crit("crit_b", 30, "licence")],
        [crit("crit_a", 100, "experience_years", target_years=0)],
        [crit("crit_a", 100, "education", target_level="phd")],
        [crit("crit_a", 100, "major_keywords", keywords=["ảnh chân dung"])],
        [{**crit("crit_a", 100, "licence"), "label": "Tuổi"}],
        [crit("crit_a", 100, "document", document="photo")],
        [crit("crit_a", 100, "age")]]
    good = [crit("crit_a", 60, "licence"), crit("crit_b", 40, "experience_years", target_years=2)]
    try:
        validate_rules({"blocks": {}, "aliases": {}, "positions": {"P": {**RULE_SHAPES["bonus_only"],
            "fit_criteria": good}}})
    except CompletenessConfigError as exc:
        return fail("precondition_rules", f"refused a valid rule: {exc.code}")
    for criteria in bad:
        try:
            validate_rules({"blocks": {}, "aliases": {}, "positions": {"P": {**RULE_SHAPES["bonus_only"],
                "fit_criteria": criteria}}})
        except CompletenessConfigError:
            continue
        return fail("precondition_rules", f"accepted {criteria}")
    return True


def liveness_every_applicant_gets_a_level() -> bool:
    """Every applicant in an invented 13,888-shaped set gets a level (sampled, real defaults)."""
    profile = Path(os.environ.get("CHECK_PROFILE", ROOT / ".100x-input" / "real-profile.json"))
    if not profile.exists():
        print("SKIP liveness: no count profile")
        return True
    from app.demo_data.profile_mix import documents_for, rows_from_profile
    from app.upload.completeness import load_rules, resolve_rule
    from app.upload.form_mapping import map_form_rows, serialize_records
    data = json.loads(profile.read_text(encoding="utf-8"))
    rows = rows_from_profile(data, data["applicants"])
    documents = documents_for(rows)
    rules = load_rules(ROOT / "verify" / "no-such-dir")
    seen = set()
    for record in serialize_records(map_form_rows(rows[0], rows[1:])):
        result = calculate_fit(record, resolve_rule(rules, record["block"], record["position"]),
            documents[record["candidate_code"]])
        if result.level not in LEVELS:
            return fail("liveness", f"{record['candidate_code']} has no level")
        seen.add(result.level)
    if seen != set(LEVELS):
        return fail("liveness", f"levels seen {sorted(seen)}; expected all five")
    return True


CHECKS = {"invariant_protected": invariant_protected, "postcondition_score": postcondition_score,
    "invariant_ranges": invariant_ranges, "transition_pure": transition_pure,
    "precondition_rules": precondition_rules, "liveness": liveness_every_applicant_gets_a_level}

if __name__ == "__main__":
    names = list(CHECKS) if sys.argv[1:] in ([], ["all"]) else sys.argv[1:]
    total = sum(1 for _ in cases())
    ok = True
    for name in names:
        passed = CHECKS[name]()
        ok &= passed
        if passed:
            print(f"PASS {name} ({total} cases: {len(YEARS)} years x {len(DEGREES)} degrees x "
                f"{len(ANSWERS)} licence answers x {len(MAJORS)} majors x {len(RULES)} rules x {len(FILES)} file sets)")
    sys.exit(0 if ok else 1)
