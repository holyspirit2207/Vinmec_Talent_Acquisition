"""Atomic JSON manifest persistence."""

from __future__ import annotations

from pathlib import Path
import json

from app.contracts import ExportManifest


def write_manifest(path: Path, manifest: ExportManifest) -> None:
    part = path.with_name(path.name + ".part")
    part.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
    part.replace(path)


def read_manifest(path: Path) -> ExportManifest | None:
    try:
        return ExportManifest.model_validate_json(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def write_resume_evidence(manifest_path: Path, evidence: dict[str, dict[str, dict]]) -> None:
    path = manifest_path.with_name("manifest.resume.json")
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps(evidence, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    part.replace(path)


def read_resume_evidence(manifest_path: Path) -> dict[str, dict[str, dict]]:
    try:
        value = json.loads(manifest_path.with_name("manifest.resume.json").read_text(encoding="utf-8"))
        if not isinstance(value, dict):
            return {}
        return value
    except (OSError, ValueError):
        return {}
