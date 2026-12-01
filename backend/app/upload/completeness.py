"""Pure document typing and configurable candidate completeness rules."""
from __future__ import annotations
import json
from functools import lru_cache
import os
from pathlib import Path
import re
from types import MappingProxyType
from typing import Mapping
import unicodedata

DOCUMENT_TYPES = frozenset({"cv", "degree", "practising_certificate", "health_certificate", "recommendation_letter"})
EDUCATION_LEVELS = ("high_school", "vocational", "college", "bachelor", "master", "doctorate")
RULE_KEYS = frozenset({"required", "optional", "min_experience_years", "min_education"})
FIT_ID = re.compile(r"[a-z][a-z0-9_]{1,31}\Z")
PROTECTED_TRAITS = (
    "tuoi", "age", "gioi tinh", "gender", "hon nhan", "ket hon", "marital", "ton giao",
    "religion", "dan toc", "ethnicity", "quoc tich", "nationality", "mang thai",
    "pregnancy", "khuyet tat", "disability", "benh ly", "tien su benh", "medical history",
    "medical condition", "ngoai hinh", "appearance", "photo", "portrait",
)
PHOTO_TRAITS = (
    "anh chan dung", "anh the", "anh ca nhan", "anh ung vien", "hinh anh ca nhan",
    "hinh anh ung vien",
)
HEALTH_EXCEPTIONS = (
    "cham soc suc khoe", "bao ve suc khoe", "giao duc suc khoe", "health care", "healthcare",
    "health service", "health services", "health education", "public health", "occupational health",
)

class CompletenessConfigError(ValueError):
    code = "completeness_config_invalid"
    def __init__(self, code: str | None = None):
        self.code = code or self.code
        super().__init__(self.code)

def fold(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", value).casefold() if unicodedata.category(c) != "Mn")

def _fold_fit(value: str) -> str:
    return fold(value).replace("đ", "d")

def _has_term(text: str, term: str) -> bool:
    return re.search(rf"(?<![a-z]){re.escape(term)}(?![a-z])", text) is not None

def _has_protected_trait(value: str) -> bool:
    text = _fold_fit(value)
    if any(_has_term(text, trait) for trait in PROTECTED_TRAITS):
        return True
    if text.strip() in {"anh", "hinh anh"} or any(_has_term(text, trait) for trait in PHOTO_TRAITS):
        return True
    for phrase in HEALTH_EXCEPTIONS:
        text = re.sub(rf"(?<![a-z]){re.escape(phrase)}(?![a-z])", " ", text)
    return _has_term(text, "suc khoe") or _has_term(text, "health")

@lru_cache(maxsize=65536)
def document_kind(filename: str) -> str:
    """Document type from a file name; cached because the same names repeat on every request."""
    name = fold(filename)
    if "cv" in name or "curriculum vitae" in name: return "cv"
    if any(x in name for x in ("bang cap", "bang tot nghiep", "degree")): return "degree"
    if any(x in name for x in ("chung chi hanh nghe", "giay phep hanh nghe", "cchn")): return "practising_certificate"
    if any(x in name for x in ("suc khoe", "health certificate")): return "health_certificate"
    if any(x in name for x in ("thu gioi thieu", "thu tien cu", "recommendation letter")): return "recommendation_letter"
    return "unmatched"

def type_documents(filenames: list[str]) -> dict[str, list[str]]:
    # Keep the legacy empty-bucket shape; new buckets appear when matched.
    typed = {name: [] for name in ("cv", "degree", "practising_certificate", "unmatched")}
    for filename in filenames:
        typed.setdefault(document_kind(filename), []).append(filename)
    return typed

# Criteria with a kind are computed in code for the list score; without one they stay AI-rated.
FIT_KINDS = {"ai": (), "experience_years": ("target_years",), "education": ("target_level",),
    "licence": (), "major_keywords": ("keywords",), "document": ("document",)}

def _valid_kind_params(item: dict) -> bool:
    kind = item.get("kind", "ai")
    if kind == "experience_years":
        return type(item["target_years"]) is int and 1 <= item["target_years"] <= 40
    if kind == "education":
        return item["target_level"] in EDUCATION_LEVELS
    if kind == "major_keywords":
        words = item["keywords"]
        return (isinstance(words, list) and 1 <= len(words) <= 12 and all(isinstance(word, str)
            and 1 <= len(word.strip()) <= 40 and not _has_protected_trait(word) for word in words))
    if kind == "document":
        return item["document"] in DOCUMENT_TYPES
    return kind in FIT_KINDS

def _fit_criteria(value: object) -> tuple[Mapping, ...]:
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise CompletenessConfigError("fit_invalid")
    criteria, identifiers, total = [], set(), 0
    for item in value:
        if isinstance(item, dict) and not isinstance(item.get("kind", "ai"), str):
            raise CompletenessConfigError("fit_invalid")
        if not isinstance(item, dict) or set(item) != {"id", "label", "description", "weight",
                *(("kind", *FIT_KINDS.get(item.get("kind"), ("?",))) if "kind" in item else ())}:
            raise CompletenessConfigError("fit_invalid")
        if not _valid_kind_params(item):
            raise CompletenessConfigError("fit_invalid")
        identifier, label = item["id"], item["label"]
        description, weight = item["description"], item["weight"]
        if (not isinstance(identifier, str) or not FIT_ID.fullmatch(identifier)
                or not isinstance(label, str) or not 1 <= len(label) <= 80
                or not isinstance(description, str) or len(description) > 300
                or type(weight) is not int or not 1 <= weight <= 100):
            raise CompletenessConfigError("fit_invalid")
        if identifier in identifiers:
            raise CompletenessConfigError("fit_duplicate_id")
        if _has_protected_trait(label) or _has_protected_trait(description):
            raise CompletenessConfigError("fit_protected_trait")
        identifiers.add(identifier); total += weight
        criteria.append(MappingProxyType({key: tuple(v) if isinstance(v, list) else v
            for key, v in item.items()}))
    if total != 100:
        raise CompletenessConfigError("fit_weights_not_100")
    return tuple(criteria)

def _rule(value: object) -> Mapping:
    if isinstance(value, list):
        value = {"required": value, "optional": [], "min_experience_years": None, "min_education": None}
    if not isinstance(value, dict) or not RULE_KEYS <= set(value) or set(value) - RULE_KEYS - {"fit_criteria"}:
        raise CompletenessConfigError()
    required, optional = value["required"], value["optional"]
    if (not isinstance(required, list) or not isinstance(optional, list)
            or any(not isinstance(x, str) or x not in DOCUMENT_TYPES for x in required + optional)
            or len(required) != len(set(required)) or len(optional) != len(set(optional))
            or set(required) & set(optional)): raise CompletenessConfigError()
    years, education = value["min_experience_years"], value["min_education"]
    if (years is not None and (type(years) is not int or not 0 <= years <= 60)) or (education is not None and education not in EDUCATION_LEVELS):
        raise CompletenessConfigError()
    rule = {"required": tuple(required), "optional": tuple(optional), "min_experience_years": years, "min_education": education}
    if "fit_criteria" in value:
        rule["fit_criteria"] = _fit_criteria(value["fit_criteria"])
    return MappingProxyType(rule)

def validate_rules(value: object, *, defaults: bool = False) -> Mapping:
    expected = {"status", "blocks"} if defaults else {"blocks", "positions", "aliases"}
    if not isinstance(value, dict): raise CompletenessConfigError()
    if not defaults and set(value) == {"blocks", "positions"}: value = {**value, "aliases": {}}
    if set(value) != expected or (defaults and value["status"] != "pending_hr_confirmation"): raise CompletenessConfigError()
    sections = {}
    for section in ("blocks",) if defaults else ("blocks", "positions"):
        source = value[section]
        if not isinstance(source, dict) or any(not isinstance(k, str) or not k for k in source): raise CompletenessConfigError()
        sections[section] = MappingProxyType({k: _rule(v) for k, v in source.items()})
    if defaults: return MappingProxyType({"status": value["status"], **sections})
    aliases, positions = value["aliases"], sections["positions"]
    if not isinstance(aliases, dict) or any(not isinstance(k, str) or not k or not isinstance(v, str) or not v for k, v in aliases.items()): raise CompletenessConfigError()
    folded_positions = {fold(k): k for k in positions}
    if len(folded_positions) != len(positions): raise CompletenessConfigError()
    folded_aliases = {}
    for alias, target in aliases.items():
        a, t = fold(alias), fold(target)
        if not a or a == t or a in folded_positions or a in folded_aliases or t not in folded_positions: raise CompletenessConfigError()
        folded_aliases[a] = folded_positions[t]
    return MappingProxyType({**sections, "aliases": MappingProxyType(folded_aliases)})

def load_rules(data_dir: Path | str, stored: bytes | None = None) -> Mapping:
    try:
        defaults = validate_rules(json.loads(Path(__file__).with_name("completeness_defaults.json").read_text(encoding="utf-8")), defaults=True)
        if stored is None:
            path = Path(data_dir) / "completeness_rules.json"
            try:
                descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
            except FileNotFoundError:
                overrides = validate_rules({"blocks": {}, "positions": {}, "aliases": {}})
            else:
                with os.fdopen(descriptor, "r", encoding="utf-8") as handle:
                    overrides = validate_rules(json.load(handle))
        else:
            overrides = validate_rules(json.loads(stored.decode("utf-8")))
        return MappingProxyType({"blocks": MappingProxyType({**defaults["blocks"], **overrides["blocks"]}), "positions": overrides["positions"], "aliases": overrides["aliases"],
            "pending_blocks": frozenset(defaults["blocks"]) - frozenset(overrides["blocks"])})
    except CompletenessConfigError: raise
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError): raise CompletenessConfigError()

def serializable_rules(rules: Mapping) -> dict:
    def unpack(rule):
        value = {"required": list(rule["required"]), "optional": list(rule["optional"]), "min_experience_years": rule["min_experience_years"], "min_education": rule["min_education"]}
        if "fit_criteria" in rule: value["fit_criteria"] = [{key: list(v) if isinstance(v, tuple) else v for key, v in item.items()} for item in rule["fit_criteria"]]
        return value
    return {"blocks": {k: unpack(v) for k, v in rules["blocks"].items()}, "positions": {k: unpack(v) for k, v in rules["positions"].items()}, "aliases": dict(rules["aliases"])}

CLINICAL_BLOCK, SUPPORT_BLOCK = "Chuyên môn", "Hỗ trợ"

def block_kind(block: str) -> str | None:
    """Canonical block for the real form ("Khối Chuyên môn (...)"), the demo ("Khối Y tế (...)") and short names."""
    text = " ".join(fold(block).replace("đ", "d").split())
    if text.startswith(("khoi chuyen mon", "chuyen mon", "khoi y te")):
        return CLINICAL_BLOCK
    if text.startswith(("khoi ho tro", "ho tro", "khoi phi y te")):
        return SUPPORT_BLOCK
    return None

def resolve_rule(rules: Mapping, block: str, position: str) -> Mapping | None:
    """Position rule, then block rule by exact name, by position name, then by canonical block."""
    canonical = rules["aliases"].get(fold(position), position)
    blocks = rules["blocks"]
    rule = rules["positions"].get(canonical) or blocks.get(block) or (blocks.get(canonical) if canonical else None)
    kind = block_kind(block) if rule is None else None
    return rule if rule is not None else (blocks.get(kind) if kind else None)

def rule_is_default(rules: Mapping, rule: Mapping | None) -> bool:
    """True when the rule is a shipped default still waiting for HR confirmation."""
    return rule is not None and any(rules["blocks"].get(key) is rule for key in rules.get("pending_blocks", ()))

def completeness(block: str, position: str, filenames: list[str], rules: Mapping) -> dict:
    rule = resolve_rule(rules, block, position)
    if rule is None: return {"doc_status": "can_bo_sung", "missing": [], "reason": "rule_missing"}
    typed = type_documents(filenames)
    missing = [name for name in rule["required"] if not typed.get(name)]
    documents = {name: {"status": "present" if typed.get(name) else "missing", "matched_files": list(typed.get(name, ())) } for name in rule["required"]}
    documents.update({name: {"status": "present" if typed.get(name) else "optional_missing", "matched_files": list(typed.get(name, ())) } for name in rule["optional"]})
    return {"doc_status": "can_bo_sung" if missing else "du_ho_so", "missing": missing, "reason": None, "documents": documents}
