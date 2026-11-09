"""Atomic JSON manifest persistence."""

from __future__ import annotations

from pathlib import Path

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
