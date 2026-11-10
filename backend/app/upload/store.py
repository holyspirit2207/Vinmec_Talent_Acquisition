"""Private, bounded upload storage using server-chosen paths only."""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import stat
import unicodedata
from uuid import uuid4
import zipfile


ID_RE = re.compile(r"[0-9a-f]{32}")
SHEET_MAX_BYTES = 10 * 1024 * 1024
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
SESSION_MAX_BYTES = 100 * 1024 * 1024
ATTACHMENT_MAX_COUNT = 50
MAX_LIVE_SESSIONS = 3
SESSION_IDLE_TTL_SECONDS = 60 * 60
ZIP_MAX_ENTRIES = 1000
ZIP_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024


class UploadError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message
        super().__init__(code)


def sanitize_display_name(value: str) -> str:
    value = unicodedata.normalize("NFC", value.replace("\x00", ""))
    value = re.split(r"[/\\]", value)[-1]
    value = re.sub(r"^[A-Za-z]:", "", value)
    value = "".join(char for char in value if not unicodedata.category(char).startswith("C"))
    value = " ".join(value.split())[:120].strip()
    return value or "tep-khong-ten"


class UploadStore:
    def __init__(self, data_dir: Path | str):
        self.root = (Path(data_dir).resolve() / "uploads").resolve()
        self.repo_root = Path(__file__).resolve().parents[3]

    def ensure_available(self) -> None:
        if self.root == self.repo_root or self.root.is_relative_to(self.repo_root):
            raise UploadError(503, "unsafe_data_dir", "Hãy đặt DATA_DIR bên ngoài repository")

    def _inside(self, path: Path) -> Path:
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root):
            raise UploadError(404, "upload_not_found", "Không tìm thấy dữ liệu tải lên")
        return resolved

    def _session(self, session_id: str, *, existing: bool = True) -> Path:
        if ID_RE.fullmatch(session_id) is None:
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        path = self._inside(self.root / session_id)
        if existing and not path.is_dir():
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        return path

    @staticmethod
    def _chmod(path: Path, mode: int) -> None:
        if os.name == "posix":
            path.chmod(mode)

    def _read_meta(self, session: Path) -> dict:
        try:
            return json.loads((session / "meta.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")

    def _write_meta(self, session: Path, meta: dict) -> None:
        path = self._inside(session / "meta.json")
        temporary = self._inside(session / ".meta.tmp")
        temporary.write_text(json.dumps(meta, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        self._chmod(temporary, stat.S_IRUSR | stat.S_IWUSR)
        temporary.replace(path)
        self._chmod(path, stat.S_IRUSR | stat.S_IWUSR)

    def _touch(self, session: Path, meta: dict) -> None:
        meta["accessed_at"] = datetime.now(timezone.utc).timestamp()
        self._write_meta(session, meta)

    def create_session(self) -> dict[str, str]:
        self.ensure_available()
        self.sweep_expired()
        self.root.mkdir(parents=True, exist_ok=True)
        self._chmod(self.root, stat.S_IRWXU)
        live = [path for path in self.root.iterdir() if path.is_dir() and ID_RE.fullmatch(path.name)]
        if len(live) >= MAX_LIVE_SESSIONS:
            raise UploadError(409, "too_many_sessions", "Đã đạt giới hạn phiên tải lên")
        session_id = uuid4().hex
        session = self._session(session_id, existing=False)
        session.mkdir(mode=0o700)
        for name in ("sheet", "attachments"):
            (session / name).mkdir(mode=0o700)
        now = datetime.now(timezone.utc).timestamp()
        self._write_meta(session, {"session_id": session_id, "created_at": now,
            "accessed_at": now, "files": {}})
        return {"session_id": session_id}

    def get_session(self, session_id: str, *, touch: bool = True) -> tuple[Path, dict]:
        session = self._session(session_id)
        meta = self._read_meta(session)
        if touch:
            self._touch(session, meta)
        return session, meta

    @staticmethod
    def _extension(name: str, allowed: set[str]) -> str:
        lower = name.casefold()
        extension = Path(lower).suffix
        if extension not in allowed or any(lower.endswith(ext + bad) for ext in allowed
                for bad in (".exe", ".html", ".svg", ".zip")):
            raise UploadError(415, "unsupported_file_type", "Loại tệp không được hỗ trợ")
        return extension

    @staticmethod
    def _validate_content(path: Path, extension: str) -> None:
        if extension == ".pdf":
            with path.open("rb") as handle:
                if handle.read(5) != b"%PDF-":
                    raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
            return
        required = "xl/workbook.xml" if extension == ".xlsx" else "word/document.xml"
        try:
            with path.open("rb") as handle:
                if handle.read(4) != b"PK\x03\x04":
                    raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
            with zipfile.ZipFile(path) as archive:
                entries = archive.infolist()
                if len(entries) > ZIP_MAX_ENTRIES or sum(item.file_size for item in entries) > ZIP_MAX_UNCOMPRESSED_BYTES:
                    raise UploadError(415, "unsafe_archive", "Tệp nén vượt giới hạn an toàn")
                names = set(archive.namelist())
                if "[Content_Types].xml" not in names or required not in names:
                    raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
        except (OSError, zipfile.BadZipFile):
            raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")

    async def store_stream(self, session_id: str, kind: str, name: str, stream,
            content_length: str | None) -> dict:
        session, meta = self.get_session(session_id, touch=False)
        display_name = sanitize_display_name(name)
        allowed = {".xlsx"} if kind == "sheet" else {".pdf", ".docx"}
        extension = self._extension(display_name, allowed)
        files = meta["files"]
        relevant = [item for item in files.values() if item["kind"] == kind]
        if kind == "sheet" and relevant:
            raise UploadError(409, "sheet_exists", "Phiên đã có tệp bảng tính")
        if kind == "attachment" and len(relevant) >= ATTACHMENT_MAX_COUNT:
            raise UploadError(409, "attachment_limit", "Đã đạt giới hạn tệp đính kèm")
        file_limit = SHEET_MAX_BYTES if kind == "sheet" else ATTACHMENT_MAX_BYTES
        try:
            declared = int(content_length) if content_length is not None else None
        except ValueError:
            raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
        current_total = sum(item["size"] for item in files.values())
        if declared is not None and (declared < 0 or declared > file_limit
                or current_total + declared > SESSION_MAX_BYTES):
            raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
        file_id = uuid4().hex
        folder = "sheet" if kind == "sheet" else "attachments"
        path = self._inside(session / folder / f"{file_id}{extension}")
        size = 0
        try:
            with path.open("xb") as handle:
                self._chmod(path, stat.S_IRUSR | stat.S_IWUSR)
                async for chunk in stream:
                    size += len(chunk)
                    if size > file_limit or current_total + size > SESSION_MAX_BYTES:
                        raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
                    handle.write(chunk)
            self._validate_content(path, extension)
        except BaseException:
            path.unlink(missing_ok=True)
            raise
        parent = re.split(r"[/\\]", unicodedata.normalize("NFC", name.replace("\x00", "")))
        parent_name = parent[-2] if len(parent) > 1 else ""
        item = {"file_id": file_id, "kind": kind, "extension": extension,
            "display_name": display_name, "candidate_folder": sanitize_display_name(parent_name),
            "size": size}
        files[file_id] = item
        self._touch(session, meta)
        return item

    def find_file(self, session_id: str, file_id: str) -> tuple[Path, dict]:
        if ID_RE.fullmatch(file_id) is None:
            raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
        session, meta = self.get_session(session_id)
        item = meta["files"].get(file_id)
        if item is None:
            raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
        folder = "sheet" if item["kind"] == "sheet" else "attachments"
        path = self._inside(session / folder / f"{file_id}{item['extension']}")
        if not path.is_file():
            raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
        return path, item

    def delete_session(self, session_id: str) -> None:
        session = self._session(session_id)
        shutil.rmtree(self._inside(session))

    def sweep_expired(self, *, now: float | None = None) -> None:
        self.ensure_available()
        if not self.root.is_dir():
            return
        current = datetime.now(timezone.utc).timestamp() if now is None else now
        for path in self.root.iterdir():
            if not path.is_dir() or ID_RE.fullmatch(path.name) is None:
                continue
            try:
                meta = self._read_meta(self._inside(path))
                if current - float(meta["accessed_at"]) > SESSION_IDLE_TTL_SECONDS:
                    shutil.rmtree(self._inside(path))
            except (KeyError, TypeError, ValueError, UploadError):
                continue

    def purge_all(self) -> None:
        self.ensure_available()
        if not self.root.is_dir():
            return
        for path in self.root.iterdir():
            if path.is_dir() and ID_RE.fullmatch(path.name):
                shutil.rmtree(self._inside(path))
