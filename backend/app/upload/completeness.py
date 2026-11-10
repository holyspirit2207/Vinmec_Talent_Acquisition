"""Pure document typing and configurable candidate completeness rules."""

from __future__ import annotations

import json
from pathlib import Path
import unicodedata


DOCUMENT_TYPES = frozenset({"cv", "degree", "practising_certificate"})


class CompletenessConfigError(ValueError):
    code = "completeness_config_invalid"

    def __init__(self):
        super().__init__(self.code)


def _fold(value: str) -> str:
    return "".join(char for char in unicodedata.normalize("NFD", value).casefold()
        if unicodedata.category(char) != "Mn")


def type_documents(filenames: list[str]) -> dict[str, list[str]]:
    typed = {name: [] for name in (*sorted(DOCUMENT_TYPES), "unmatched")}
    for filename in filenames:
        name = _fold(filename)
        if "cv" in name or "curriculum vitae" in name:
            kind = "cv"
        elif any(token in name for token in ("bang cap", "bang tot nghiep", "degree")):
            kind = "degree"
        elif any(token in name for token in ("chung chi hanh nghe", "giay phep hanh nghe", "cchn")):
            kind = "practising_certificate"
        else:
            kind = "unmatched"
        typed[kind].append(filename)
    return typed


def _validate_rules(value: object, *, defaults: bool = False) -> dict:
    if not isinstance(value, dict) or set(value) != ({"status", "blocks"} if defaults
            else {"blocks", "positions"}):
        raise CompletenessConfigError()
    if defaults and value["status"] != "pending_hr_confirmation":
        raise CompletenessConfigError()
    for section in ("blocks",) if defaults else ("blocks", "positions"):
        rules = value[section]
        if not isinstance(rules, dict) or any(not isinstance(key, str) or not key
                or not isinstance(required, list) or len(required) != len(set(required))
                or any(item not in DOCUMENT_TYPES for item in required)
                for key, required in rules.items()):
            raise CompletenessConfigError()
    return value


def load_rules(data_dir: Path | str) -> dict:
    try:
        defaults = json.loads(Path(__file__).with_name("completeness_defaults.json")
            .read_text(encoding="utf-8"))
        _validate_rules(defaults, defaults=True)
        path = Path(data_dir) / "completeness_rules.json"
        if not path.exists():
            return {"blocks": defaults["blocks"], "positions": {}}
        overrides = _validate_rules(json.loads(path.read_text(encoding="utf-8")))
        return {"blocks": {**defaults["blocks"], **overrides["blocks"]},
            "positions": overrides["positions"]}
    except CompletenessConfigError:
        raise
    except (OSError, UnicodeError, json.JSONDecodeError, TypeError):
        raise CompletenessConfigError()


def completeness(block: str, position: str, filenames: list[str], rules: dict) -> dict:
    required = rules["positions"].get(position, rules["blocks"].get(block))
    if required is None:
        return {"doc_status": "can_bo_sung", "missing": [], "reason": "rule_missing"}
    typed = type_documents(filenames)
    missing = [name for name in required if not typed[name]]
    return {"doc_status": "can_bo_sung" if missing else "du_ho_so", "missing": missing,
        "reason": None}
