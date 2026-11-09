"""Windows-safe export names and containment checks."""

from __future__ import annotations

from pathlib import Path
import re
import unicodedata

_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_RESERVED = re.compile(r"^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?$", re.I)


def sanitize_name(value: str | None, *, fallback: str = "unnamed", max_length: int = 120) -> str:
    """Return an NFC, single-component, Windows-safe name."""
    name = unicodedata.normalize("NFC", str(value or ""))
    name = _ILLEGAL.sub("_", name).strip().rstrip(". ")
    if name in {"", ".", ".."}:
        name = fallback
    if _RESERVED.match(name):
        name = "_" + name
    if len(name) > max_length:
        suffix = Path(name).suffix
        if len(suffix) >= max_length - 1:
            suffix = suffix[: max_length // 3]
        name = name[: max_length - len(suffix)].rstrip(". ") + suffix
    return name or fallback


def attachment_name(attachment_id: str, original_name: str, *, max_length: int = 180) -> str:
    prefix = sanitize_name(attachment_id, max_length=60) + "__"
    return prefix + sanitize_name(original_name, max_length=max(1, max_length - len(prefix)))


def candidate_folder(candidate_code: str | None, row_id: str) -> str:
    return f"{sanitize_name(candidate_code, fallback='NO-CODE', max_length=80)}__{sanitize_name(row_id, max_length=60)}"


def contained(root: Path, *parts: str) -> Path:
    root = root.resolve()
    path = root.joinpath(*parts).resolve()
    try:
        path.relative_to(root)
    except ValueError as exc:
        raise ValueError("export path escapes its root") from exc
    return path
