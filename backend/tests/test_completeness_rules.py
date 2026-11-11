import json
from types import MappingProxyType

import pytest

from app.upload.completeness import (
    CompletenessConfigError, DOCUMENT_TYPES, EDUCATION_LEVELS, completeness,
    load_rules, type_documents, validate_rules,
)


def rule(required=None, optional=None, years=None, education=None):
    return {"required": required or [], "optional": optional or [],
        "min_experience_years": years, "min_education": education}


def config(**overrides):
    value = {"blocks": {}, "positions": {"Điều dưỡng": rule(["cv"])}, "aliases": {}}
    value.update(overrides)
    return value


def test_document_types_include_new_types():
    assert {"health_certificate", "recommendation_letter"} <= DOCUMENT_TYPES


@pytest.mark.parametrize(("filename", "kind"), [
    ("Giấy khám sức khỏe tổng quát.pdf", "health_certificate"),
    ("CHỨNG NHẬN SỨC KHỎE.docx", "health_certificate"),
    ("Hồ sơ sức khỏe định kỳ.pdf", "health_certificate"),
    ("Thư giới thiệu nhân sự.pdf", "recommendation_letter"),
    ("Thư tiến cử chuyên môn.docx", "recommendation_letter"),
])
def test_new_document_typing_is_accent_folded(filename, kind):
    assert type_documents([filename])[kind] == [filename]


def test_old_format_loads_and_normalizes(tmp_path):
    (tmp_path / "completeness_rules.json").write_text(json.dumps(
        {"blocks": {"Hỗ trợ": ["cv"]}, "positions": {"Điều phối": ["degree"]}}))
    rules = load_rules(tmp_path)
    assert rules["positions"]["Điều phối"]["required"] == ("degree",)
    assert rules["positions"]["Điều phối"]["optional"] == ()


def test_extended_rule_and_ordered_education_levels_load(tmp_path):
    value = config(positions={"Điều dưỡng": rule(["cv"], ["health_certificate"], 3, "bachelor")})
    (tmp_path / "completeness_rules.json").write_text(json.dumps(value))
    loaded = load_rules(tmp_path)
    assert loaded["positions"]["Điều dưỡng"]["min_experience_years"] == 3
    assert EDUCATION_LEVELS.index("bachelor") < EDUCATION_LEVELS.index("master")


@pytest.mark.parametrize("bad", [
    {**rule(), "extra": True},
    rule(["cv", "cv"]),
    rule(optional=["degree", "degree"]),
    rule(["cv"], ["cv"]),
    rule(years=-1),
    rule(years=61),
    rule(years=True),
    rule(education="unknown"),
])
def test_invalid_position_rule_is_rejected(bad):
    with pytest.raises(CompletenessConfigError):
        validate_rules(config(positions={"X": bad}))


@pytest.mark.parametrize("aliases", [
    {"Điều dưỡng": "Điều dưỡng"},
    {"Y tá": "Y tá"},
    {"Y tá": "Unknown"},
    {"Phụ tá": "Y tá", "Y tá": "Điều dưỡng"},
    {"Y tá": "Điều dưỡng", "Y TA": "Điều dưỡng"},
])
def test_invalid_aliases_are_rejected(aliases):
    with pytest.raises(CompletenessConfigError):
        validate_rules(config(aliases=aliases))


def test_alias_is_folded_and_resolved():
    rules = validate_rules(config(aliases={"Y Tá": "Điều dưỡng"}))
    result = completeness("Không rõ", "y ta", ["CV tổng hợp.pdf"], rules)
    assert result["doc_status"] == "du_ho_so"


def test_unknown_position_retains_block_fallback():
    rules = validate_rules(config(blocks={"Hỗ trợ": ["degree"]}))
    result = completeness("Hỗ trợ", "Khác", [], rules)
    assert (result["missing"], result["reason"]) == (["degree"], None)


def test_document_status_and_matched_filenames_preserve_legacy_fields():
    rules = validate_rules(config(positions={"X": rule(["cv", "degree"], ["health_certificate"])}))
    result = completeness("Hỗ trợ", "X", ["CV A.pdf", "CV B.pdf"], rules)
    assert {key: result[key] for key in ("doc_status", "missing", "reason")} == {
        "doc_status": "can_bo_sung", "missing": ["degree"], "reason": None}
    assert result["documents"] == {
        "cv": {"status": "present", "matched_files": ["CV A.pdf", "CV B.pdf"]},
        "degree": {"status": "missing", "matched_files": []},
        "health_certificate": {"status": "optional_missing", "matched_files": []}}


def test_optional_present_does_not_change_legacy_completeness():
    rules = validate_rules(config(positions={"X": rule([], ["recommendation_letter"])}))
    result = completeness("Hỗ trợ", "X", ["Thư giới thiệu.pdf"], rules)
    assert result["doc_status"] == "du_ho_so" and result["documents"]["recommendation_letter"]["status"] == "present"


@pytest.mark.parametrize("content", ["not json", "{}", '{"blocks":[],"positions":{},"aliases":{}}'])
def test_corrupt_or_invalid_file_fails_closed(tmp_path, content):
    (tmp_path / "completeness_rules.json").write_text(content)
    with pytest.raises(CompletenessConfigError, match="completeness_config_invalid"):
        load_rules(tmp_path)


def test_rules_read_never_follows_symlink(tmp_path):
    referent = tmp_path / "other.json"
    referent.write_text(json.dumps(config()))
    (tmp_path / "completeness_rules.json").symlink_to(referent)
    with pytest.raises(CompletenessConfigError, match="completeness_config_invalid"):
        load_rules(tmp_path)


def test_loaded_state_is_recursively_immutable(tmp_path):
    rules = load_rules(tmp_path)
    assert isinstance(rules, MappingProxyType)
    assert isinstance(rules["blocks"], MappingProxyType)
    assert isinstance(next(iter(rules["blocks"].values())), MappingProxyType)
    assert isinstance(next(iter(rules["blocks"].values()))["required"], tuple)
