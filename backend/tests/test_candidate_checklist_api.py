import json

from pydantic import ValidationError
import pytest

from app.contracts import (CandidateChecklistFile, CandidateChecklistItem, CandidateListItem,
    CandidateRequirements)
from tests.test_candidate_domain_api import _client, _get, _record


def _rules(data, positions=None, blocks=None, aliases=None):
    (data / "completeness_rules.json").write_text(json.dumps({
        "blocks": blocks or {}, "positions": positions or {}, "aliases": aliases or {},
    }))


def _rule(required=(), optional=(), years=None, education=None):
    return {"required": list(required), "optional": list(optional),
        "min_experience_years": years, "min_education": education}


def _file(number, name, folder="UV-00001"):
    file_id = f"{number:032x}"
    return file_id, {"file_id": file_id, "kind": "attachment", "state": "ready",
        "display_name": name, "extension": ".pdf", "candidate_folder": folder}


def _detail(api, session, code="UV-00001"):
    response = api.get(f"/api/candidates/{code}", params={"session_id": session})
    assert response.status_code == 200
    return response.json()


def test_detail_checklist_has_fixed_order_codes_and_file_shape(tmp_path):
    files = dict([_file(1, "Thu gioi thieu.pdf"), _file(2, "CV.pdf"),
        _file(3, "Bang cap.pdf")])
    api, session, data = _client(tmp_path, [_record()], files)
    _rules(data, {"Điều phối": _rule(
        ("recommendation_letter", "cv"), ("health_certificate", "degree"))})
    checklist = _detail(api, session)["checklist"]
    assert [item["type"] for item in checklist] == [
        "cv", "degree", "health_certificate", "recommendation_letter"]
    assert [item["level"] for item in checklist] == [
        "required", "optional", "optional", "required"]
    assert [item["status"] for item in checklist] == [
        "present", "present", "optional_missing", "present"]
    assert set(checklist[0]["files"][0]) == {"file_id", "display_name"}


@pytest.mark.parametrize(("name", "kind"), [
    ("CV.pdf", "cv"), ("Bang cap.pdf", "degree"),
    ("CCHN.pdf", "practising_certificate"),
    ("Giay suc khoe.pdf", "health_certificate"),
    ("Thu gioi thieu.pdf", "recommendation_letter"),
])
def test_each_fixed_document_code_can_be_present(tmp_path, name, kind):
    files = dict([_file(1, name)])
    api, session, data = _client(tmp_path, [_record()], files)
    _rules(data, {"Điều phối": _rule((kind,))})
    assert _detail(api, session)["checklist"] == [{"type": kind, "level": "required",
        "status": "present", "files": [{"file_id": f"{1:032x}", "display_name": name}]}]


@pytest.mark.parametrize(("level", "status"), [
    ("required", "missing"), ("optional", "optional_missing"),
])
def test_missing_status_depends_on_level(tmp_path, level, status):
    api, session, data = _client(tmp_path, [_record()])
    _rules(data, {"Điều phối": _rule(("cv",) if level == "required" else (),
        ("cv",) if level == "optional" else ())})
    assert _detail(api, session)["checklist"][0]["status"] == status


def test_requirements_are_from_position_rule_and_experience_is_unchanged(tmp_path):
    api, session, data = _client(tmp_path, [_record(experience_years=7)])
    _rules(data, {"Điều phối": _rule(years=3, education="bachelor")})
    body = _detail(api, session)
    assert body["requirements"] == {"min_experience_years": 3, "min_education": "bachelor"}
    assert body["years_experience"] == 7


def test_missing_rule_returns_empty_detail_and_list_values(tmp_path):
    api, session, data = _client(tmp_path, [_record(block="Không rõ", position="Không rõ")])
    _rules(data)
    detail = _detail(api, session)
    item = _get(api, session).json()["items"][0]
    assert detail["checklist"] == []
    assert detail["requirements"] == {"min_experience_years": None, "min_education": None}
    assert (item["doc_done"], item["doc_total"], item["needs"]) == (0, 0, [])


def test_list_document_totals_and_needs_use_required_only(tmp_path):
    files = dict([_file(1, "CV.pdf")])
    api, session, data = _client(tmp_path, [_record()], files)
    _rules(data, {"Điều phối": _rule(("cv", "degree"), ("health_certificate",))})
    item = _get(api, session).json()["items"][0]
    assert (item["doc_done"], item["doc_total"], item["needs"]) == (1, 2, ["degree"])


def test_counts_follow_position_filter_except_doc_status(tmp_path):
    records = [_record(1, position="Điều phối"), _record(2, position="Bác sĩ")]
    files = dict([_file(1, "CV.pdf", "UV-00001")])
    api, session, data = _client(tmp_path, records, files)
    _rules(data, {"Điều phối": _rule(("cv",)), "Bác sĩ": _rule(("cv",))})
    body = _get(api, session, position="Điều phối").json()
    assert body["total"] == 1
    assert body["counts"]["all"] == 1
    assert body["counts"]["du_ho_so"] + body["counts"]["can_bo_sung"] == body["counts"]["all"]


def test_list_pagination_does_not_change_unfiltered_counts(tmp_path):
    api, session, data = _client(tmp_path, [_record(1), _record(2)])
    _rules(data, {"Điều phối": _rule()})
    body = _get(api, session, page=2, page_size=1).json()
    assert len(body["items"]) == 1
    assert body["counts"] == {"all": 2, "du_ho_so": 2, "can_bo_sung": 0}


def test_candidate_folder_isolation_for_detail_and_list(tmp_path):
    own_id, own = _file(1, "CV-own.pdf", "UV-00001")
    other_id, other = _file(2, "Bang cap PRIVATE-OTHER.pdf", "UV-00002")
    api, session, data = _client(tmp_path, [_record(1), _record(2)],
        {own_id: own, other_id: other})
    _rules(data, {"Điều phối": _rule(("cv", "degree"))})
    detail = _detail(api, session)
    first = _get(api, session, q="UV-00001").json()["items"][0]
    assert "PRIVATE-OTHER" not in json.dumps(detail)
    assert (first["doc_done"], first["needs"]) == (1, ["degree"])


def test_alias_uses_position_rule(tmp_path):
    api, session, data = _client(tmp_path, [_record(position="dieu phoi")])
    _rules(data, {"Điều phối": _rule(("degree",), years=2)}, aliases={"Điều Phối Viên": "Điều phối", "dieu phoi": "Điều phối"})
    body = _detail(api, session)
    assert body["checklist"][0]["type"] == "degree"
    assert body["requirements"]["min_experience_years"] == 2


@pytest.mark.parametrize("model,value", [
    (CandidateChecklistFile, {"file_id": "1", "display_name": "CV.pdf", "extra": "x"}),
    (CandidateChecklistItem, {"type": "cv", "level": "required", "status": "missing",
        "files": (), "extra": "x"}),
    (CandidateRequirements, {"min_experience_years": None, "min_education": None, "extra": "x"}),
])
def test_new_models_forbid_extras(model, value):
    with pytest.raises(ValidationError):
        model(**value)


@pytest.mark.parametrize("field", ["type", "level", "status"])
def test_checklist_fixed_code_vocabularies_reject_display_text(field):
    value = {"type": "cv", "level": "required", "status": "missing", "files": ()}
    value[field] = "Nhãn hiển thị"
    with pytest.raises(ValidationError):
        CandidateChecklistItem(**value)


def test_needs_rejects_display_text():
    with pytest.raises(ValidationError):
        CandidateListItem(code="UV-1", name="Synthetic", khoi="Hỗ trợ", position="Điều phối",
            department="Phòng", years_experience=None, file_count=0, doc_status="can_bo_sung",
            cv_evaluation="", doc_done=0, doc_total=1, needs=("Nhãn hiển thị",))


def test_new_models_are_immutable():
    value = CandidateRequirements(min_experience_years=None, min_education=None)
    with pytest.raises(ValidationError):
        value.min_education = "bachelor"


def test_invalid_rules_error_contains_only_fixed_code(tmp_path):
    api, session, data = _client(tmp_path, [_record()])
    (data / "completeness_rules.json").write_text("PRIVATE SERVER TEXT")
    response = _get(api, session)
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "completeness_config_invalid"}}
    assert b"PRIVATE" not in response.content
