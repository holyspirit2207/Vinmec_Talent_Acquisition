"""SHA256-verified attachment cache."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil

from app.contracts import SourceAttachment
from .sanitize import attachment_name, contained, sanitize_name


def hash_file(path: Path) -> tuple[int, str]:
    digest, size = hashlib.sha256(), 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            size += len(chunk)
            digest.update(chunk)
    return size, digest.hexdigest()


class AttachmentCache:
    def __init__(self, data_dir: Path):
        self.root = Path(data_dir).resolve() / "files"

    def directory(self, sheet_id: str, row_id: str, item: SourceAttachment) -> Path:
        version = item.version or "nov"
        return contained(self.root, sanitize_name(sheet_id), sanitize_name(row_id),
                         sanitize_name(item.attachment_id), sanitize_name(version))

    def lookup(self, sheet_id: str, row_id: str, item: SourceAttachment) -> tuple[Path, int, str] | None:
        folder = self.directory(sheet_id, row_id, item)
        sidecar = folder / "metadata.json"
        try:
            meta = json.loads(sidecar.read_text(encoding="utf-8"))
            filename = str(meta["filename"])
            if Path(filename).name != filename or "\\" in filename:
                raise ValueError("unsafe cache filename")
            file = contained(folder, filename)
            size, digest = hash_file(file)
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return None
        expected = {"attachment_id": item.attachment_id, "version": item.version,
                    "bytes": size, "sha256": digest}
        if any(meta.get(key) != value for key, value in expected.items()):
            return None
        if item.size_bytes is not None and size != item.size_bytes:
            return None
        return file, size, digest

    def store(self, sheet_id: str, row_id: str, item: SourceAttachment, source: Path,
              size: int, digest: str) -> Path:
        folder = self.directory(sheet_id, row_id, item)
        folder.mkdir(parents=True, exist_ok=True)
        destination = folder / attachment_name(item.attachment_id, item.name)
        part = destination.with_name(destination.name + ".part")
        shutil.copyfile(source, part)
        part.replace(destination)
        metadata = {"attachment_id": item.attachment_id, "version": item.version,
                    "bytes": size, "sha256": digest, "filename": destination.name}
        sidepart = folder / "metadata.json.part"
        sidepart.write_text(json.dumps(metadata, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        sidepart.replace(folder / "metadata.json")
        return destination
