"""List filters on fit level, score, criteria, education, licence and documents; counts agree."""

import itertools
import json

import pytest

from tests.test_candidate_domain_api import _client, _get, _record

LICENCE = "Anh/Chị đã có Chứng chỉ hành nghề chưa?"
RULES = {"blocks": {}, "aliases": {}, "positions": {"Điều dưỡng": {
    "required": ["cv"], "optional": [], "min_experience_years": None, "min_education": None,
    "fit_criteria": [
        {"id": "experience", "label": "Kinh nghiệm", "description": "", "weight": 60,
            "kind": "experience_years", "target_years": 4},
        {"id": "licence", "label": "CCHN", "description": "", "weight": 40, "kind": "licence"}]}}}


def _file(number, code, name):
    return {f"{number:032x}": {"file_id": f"{number:032x}", "kind": "attachment",
        "state": "ready", "display_name": name, "extension": ".pdf", "candidate_folder": code,
        "size": 9}}


@pytest.fixture
def api(tmp_path):
    answers = ["Tôi đã có CCHN", "Tôi đang làm CCHN", "Tôi chưa có CCHN",
        "Vị trí của tôi không yêu cầu CCHN", "", "Tôi đã có CCHN"]
    degrees = ["Đại học", "Cao đẳng", "Thạc sĩ/ Chuyên khoa 1/ Bác sĩ nội trú", "", "Khác", "Trung cấp"]
    records = [_record(n, position="Điều dưỡng", block="Khối Chuyên môn (Bác sỹ, ...)",
        experience_years=n - 1, highest_degree=degrees[n - 1], cv_evaluation="Đạt" if n % 2 else "",
        form_answers={LICENCE: answers[n - 1]}) for n in range(1, 7)]
    files = {}
    for number, code in enumerate(("UV-00001", "UV-00002", "UV-00003", "UV-00005", "UV-00006"), 1):
        files.update(_file(number, code, "CV.pdf"))
    files.update(_file(9, "UV-00001", "Chung chi hanh nghe.pdf"))
    client, session, data = _client(tmp_path, records, files)
    (data / "completeness_rules.json").write_text(json.dumps(RULES), encoding="utf-8")
    return client, session


def codes(body):
    return [item["code"] for item in body["items"]]


def test_scores_levels_and_hand_worked_values(api):
    client, session = api
    body = _get(client, session, sort="fit_desc").json()
    fits = {item["code"]: (item["fit"]["percent"], item["fit"]["level"]) for item in body["items"]}
    # UV-1: 0/4 years → 0×60, licence 1×40 → 40 (Thấp). UV-2: 1/4×60=15 + 0.5×40=20 → 35.
    # UV-3: 2/4×60=30 + 0 → 30. UV-4: licence N/A → 3/4×60/60 = 75, Cao; its missing CV is
    # "Cần bổ sung hồ sơ", never "Chưa đạt". UV-5: licence unknown → 60% → 100. UV-6: 100.
    assert fits == {"UV-00001": (40, "thap"), "UV-00002": (35, "thap"), "UV-00003": (30, "thap"),
        "UV-00004": (75, "cao"), "UV-00005": (100, "cao"), "UV-00006": (100, "cao")}
    assert codes(body) == ["UV-00005", "UV-00006", "UV-00004", "UV-00001", "UV-00002", "UV-00003"]
    assert body["level_counts"] == {"cao": 3, "trung_binh": 0, "thap": 3, "thieu_du_lieu": 0,
        "chua_dat": 0}
    missing = {item["code"]: item["fit"]["docs_missing"] for item in body["items"]}
    assert missing == {"UV-00001": False, "UV-00002": False, "UV-00003": False, "UV-00004": True,
        "UV-00005": False, "UV-00006": False}


@pytest.mark.parametrize(("params", "expected"), [
    ({"fit_level": ["cao"]}, ["UV-00004", "UV-00005", "UV-00006"]),
    ({"fit_level": ["thap", "chua_dat"]}, ["UV-00001", "UV-00002", "UV-00003"]),
    ({"min_fit": 35, "max_fit": 75}, ["UV-00001", "UV-00002", "UV-00004"]),
    ({"criterion": ["licence:met"]}, ["UV-00001", "UV-00006"]),
    ({"criterion": ["licence:partly", "licence:not_applicable"]}, ["UV-00002", "UV-00004"]),
    ({"criterion": ["licence:unknown", "document_cv:met"]}, ["UV-00005"]),
    ({"education": ["bachelor", "master"]}, ["UV-00001", "UV-00003"]),
    ({"education": ["khong_ro"]}, ["UV-00004", "UV-00005"]),
    ({"licence": ["khong_yeu_cau"]}, ["UV-00004"]),
    ({"licence": ["khong_ro"]}, ["UV-00005"]),
    ({"document": ["practising_certificate:present"]}, ["UV-00001"]),
    ({"document": ["cv:missing"]}, ["UV-00004"]),
])
def test_each_new_filter(api, params, expected):
    client, session = api
    body = _get(client, session, **params).json()
    assert codes(body) == expected and body["total"] == len(expected)


@pytest.mark.parametrize("params", [
    {"fit_level": ["best"]}, {"max_fit": "101"}, {"criterion": ["licence"]},
    {"criterion": ["Licence:met"]}, {"criterion": ["licence:great"]}, {"education": ["phd"]},
    {"licence": ["yes"]}, {"document": ["photo:present"]}, {"document": ["cv:maybe"]},
])
def test_invalid_filter_values_are_refused(api, params):
    client, session = api
    assert _get(client, session, **params).status_code == 422


def test_counts_match_the_list_for_every_level_and_tab_combination(api):
    client, session = api
    for tab, evaluation in itertools.product((None, "du_ho_so", "can_bo_sung"),
            (None, "da_danh_gia", "chua_danh_gia")):
        base = {key: value for key, value in (("doc_status", tab), ("cv_evaluation", evaluation)) if value}
        body = _get(client, session, **base).json()
        for level, count in body["level_counts"].items():
            filtered = _get(client, session, fit_level=[level], **base).json()
            assert filtered["total"] == count, (base, level)
        assert sum(body["level_counts"].values()) == body["total"]


def test_criterion_facets_count_every_applicant_once(api):
    client, session = api
    body = _get(client, session).json()
    facets = {facet["id"]: facet for facet in body["criteria_facets"]}
    assert facets["bonus.licence"]["counts"] == {"met": 2, "partly": 1, "not_met": 1, "unknown": 1,
        "not_applicable": 1}
    assert all(sum(facet["counts"].values()) == body["total"] for facet in facets.values())


def test_must_and_bonus_criteria_with_one_id_stay_apart(tmp_path):
    rules = {"blocks": {}, "aliases": {}, "positions": {"P": {"required": [], "optional": [],
        "min_experience_years": 2, "min_education": None, "fit_criteria": [{"id": "experience",
            "label": "Kinh nghiệm", "description": "", "weight": 100, "kind": "experience_years",
            "target_years": 4}]}}}
    client, session, data = _client(tmp_path, [_record(1, position="P", experience_years=1),
        _record(2, position="P", experience_years=3)])
    (data / "completeness_rules.json").write_text(json.dumps(rules), encoding="utf-8")
    body = _get(client, session).json()
    facets = {facet["id"]: facet["counts"] for facet in body["criteria_facets"]}
    assert facets["must.experience"]["met"] == 1 and facets["must.experience"]["not_met"] == 1
    assert facets["bonus.experience"]["partly"] == 2
    assert sum(facets["bonus.experience"].values()) == body["total"] == 2
    assert codes(_get(client, session, criterion=["must.experience:met"]).json()) == ["UV-00002"]
    assert codes(_get(client, session, criterion=["bonus.experience:met"]).json()) == []


def test_rules_from_a_saved_position_are_not_marked_pending(api):
    client, session = api
    assert _get(client, session).json()["rules_pending"] is False


def test_shipped_defaults_are_marked_pending(tmp_path):
    client, session, _data = _client(tmp_path, [_record(1, block="Khối Hỗ trợ (Các vị trí còn lại)")])
    body = _get(client, session).json()
    assert body["rules_pending"] is True
    assert body["items"][0]["fit"]["criteria"][0]["id"] == "document_cv"


def test_protected_answers_never_change_the_order(api, tmp_path):
    client, session = api
    before = codes(_get(client, session, sort="fit_desc").json())
    from app.upload.store import UploadStore
    store = UploadStore(tmp_path / "data")
    path, meta = store.get_session(session, touch=False)
    for index, record in enumerate(meta["candidate_records"]):
        record.update(gender="Nữ" if index % 2 else "Nam", distance_km=index * 100,
            area="Khác", full_name=f"Đổi tên {index}")
        record["form_answers"]["Ngày tháng năm sinh:"] = f"01/01/{1950 + index * 10}"
    store._write_meta(path, meta)
    assert codes(_get(client, session, sort="fit_desc").json()) == before


def test_excel_only_session_still_ranks_and_marks_no_file_as_missing(tmp_path):
    rules = {"blocks": {}, "aliases": {}, "positions": {"P": {"required": ["cv", "degree"],
        "optional": [], "min_experience_years": None, "min_education": None, "fit_criteria": [
            {"id": "experience", "label": "Kinh nghiệm", "description": "", "weight": 80,
                "kind": "experience_years", "target_years": 4},
            {"id": "letter", "label": "Thư", "description": "", "weight": 20, "kind": "document",
                "document": "recommendation_letter"}]}}}
    client, session, data = _client(tmp_path, [_record(n, position="P", experience_years=n)
        for n in (1, 4, 2)])
    (data / "completeness_rules.json").write_text(json.dumps(rules), encoding="utf-8")
    body = _get(client, session, sort="fit_desc").json()
    # No files uploaded at all: file checks are unknown, the score rests on the 80% that is known.
    assert codes(body) == ["UV-00004", "UV-00002", "UV-00001"]
    assert [item["fit"]["level"] for item in body["items"]] == ["cao", "trung_binh", "thap"]
    assert [item["fit"]["percent"] for item in body["items"]] == [100, 50, 25]
    assert not any(item["fit"]["docs_missing"] for item in body["items"])
    assert body["level_counts"]["chua_dat"] == 0
