"""Private, bounded upload storage using server-chosen paths only."""

from __future__ import annotations

from collections import OrderedDict
from copy import deepcopy
from datetime import datetime, timezone
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import stat
import threading
import unicodedata
from uuid import uuid4
import zipfile
import xml.etree.ElementTree as ET

from app.filesource.xlsx import XlsxError, read_xlsx
from app.ai.synthetic_gate import MARKER_LENGTH, MARKER_PREFIX
from app.upload.form_mapping import looks_like_form, map_form_rows, serialize_records


ID_RE = re.compile(r"[0-9a-f]{32}")
SHEET_MAX_BYTES = 10 * 1024 * 1024
ATTACHMENT_MAX_BYTES = 10 * 1024 * 1024
SESSION_MAX_BYTES = 1024 * 1024 * 1024
ATTACHMENT_MAX_COUNT = 500
MAX_LIVE_SESSIONS = 3
SESSION_IDLE_TTL_SECONDS = 60 * 60
READ_TOUCH_INTERVAL_SECONDS = 60
ZIP_MAX_ENTRIES = 1000
ZIP_MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_RECORD_CACHE: OrderedDict[tuple, list] = OrderedDict()
_RECORD_CACHE_LOCK = threading.RLock()
_RECORD_CACHE_LIMIT = 4
_BLOCKED_INNER_SUFFIXES = {".xls", ".xlsx", ".xlsm", ".csv", ".doc", ".docx",
    ".pdf", ".html", ".svg", ".zip", ".exe"}
AI_RESULT_KEYS = ("summary", "evidence", "confidence", "uncertainty", "criteria", "notes", "fit")


class _FrozenDict(dict):
    def _immutable(self, *_args, **_kwargs):
        raise TypeError("cached applicant records are immutable")

    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _immutable

    def __deepcopy__(self, memo):
        return {deepcopy(key, memo): deepcopy(value, memo) for key, value in self.items()}


class _FrozenList(list):
    def _immutable(self, *_args, **_kwargs):
        raise TypeError("cached applicant records are immutable")

    __setitem__ = __delitem__ = append = clear = extend = insert = pop = remove = reverse = sort = __iadd__ = __imul__ = _immutable

    def __deepcopy__(self, memo):
        return [deepcopy(value, memo) for value in self]


def _freeze_records(value):
    if isinstance(value, dict):
        return _FrozenDict({key: _freeze_records(item) for key, item in value.items()})
    if isinstance(value, list):
        return _FrozenList(_freeze_records(item) for item in value)
    return value


def valid_id(value: str) -> bool:
    """Validate an opaque ID without constructing or inspecting any path."""
    return ID_RE.fullmatch(value) is not None


def _lock(key: str) -> threading.RLock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(key, threading.RLock())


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
        self.root_lock = _lock(str(self.root))

    def ensure_available(self) -> None:
        if self.root == self.repo_root or self.root.is_relative_to(self.repo_root):
            raise UploadError(503, "unsafe_data_dir", "Hãy đặt DATA_DIR bên ngoài repository")

    @staticmethod
    def _lstat(path: Path) -> os.stat_result:
        try:
            return path.lstat()
        except OSError:
            raise UploadError(404, "upload_not_found", "Không tìm thấy dữ liệu tải lên")

    @classmethod
    def _regular(cls, path: Path) -> None:
        mode = cls._lstat(path).st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISREG(mode):
            raise UploadError(404, "upload_not_found", "Không tìm thấy dữ liệu tải lên")

    @classmethod
    def _directory(cls, path: Path) -> None:
        mode = cls._lstat(path).st_mode
        if stat.S_ISLNK(mode) or not stat.S_ISDIR(mode):
            raise UploadError(404, "upload_not_found", "Không tìm thấy dữ liệu tải lên")

    @staticmethod
    def _open(path: Path, flags: int, mode: int = 0o600):
        flags |= getattr(os, "O_NOFOLLOW", 0)
        writing = bool(flags & (os.O_WRONLY | os.O_RDWR))
        return os.fdopen(os.open(path, flags, mode), "wb" if writing else "rb")

    def _session_fd(self, session: Path) -> int:
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        directory = getattr(os, "O_DIRECTORY", 0)
        root_fd = os.open(self.root, os.O_RDONLY | directory | nofollow)
        try:
            return os.open(session.name, os.O_RDONLY | directory | nofollow, dir_fd=root_fd)
        finally:
            os.close(root_fd)

    def _open_session_file(self, session: Path, parts: tuple[str, ...], flags: int,
            mode: int = 0o600):
        if os.name != "posix":
            return self._open(session.joinpath(*parts), flags, mode)
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        directory = getattr(os, "O_DIRECTORY", 0)
        current = self._session_fd(session)
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, os.O_RDONLY | directory | nofollow, dir_fd=current)
                os.close(current)
                current = next_fd
            fd = os.open(parts[-1], flags | nofollow, mode, dir_fd=current)
        finally:
            os.close(current)
        writing = bool(flags & (os.O_WRONLY | os.O_RDWR))
        return os.fdopen(fd, "wb" if writing else "rb")

    def _unlink_session_file(self, session: Path, folder: str, filename: str) -> None:
        if os.name != "posix":
            (session / folder / filename).unlink(missing_ok=True)
            return
        nofollow = getattr(os, "O_NOFOLLOW", 0)
        directory = getattr(os, "O_DIRECTORY", 0)
        session_fd = self._session_fd(session)
        try:
            folder_fd = os.open(folder, os.O_RDONLY | directory | nofollow, dir_fd=session_fd)
            try:
                try: os.unlink(filename, dir_fd=folder_fd)
                except FileNotFoundError: pass
            finally:
                os.close(folder_fd)
        finally:
            os.close(session_fd)

    def _drop_record_file(self, session: Path, filename: str | None) -> None:
        if not filename:
            return
        with _RECORD_CACHE_LOCK:
            for key in tuple(_RECORD_CACHE):
                if key[0] == str(session / filename):
                    _RECORD_CACHE.pop(key, None)
        try:
            self._unlink_session_file(session, ".", filename)
        except (OSError, UploadError):
            pass

    def _fsync_session(self, session: Path) -> None:
        if os.name == "posix":
            descriptor = self._session_fd(session)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def _unlink_root_name(self, name: str) -> None:
        if os.name != "posix":
            (self.root / name).unlink()
            return
        root_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
            | getattr(os, "O_NOFOLLOW", 0))
        try:
            os.unlink(name, dir_fd=root_fd)
        finally:
            os.close(root_fd)

    def _validate_tree(self, session: Path) -> None:
        self._directory(session)
        for folder in (session / "sheet", session / "attachments"):
            self._directory(folder)
        self._regular(session / "meta.json")
        for child in session.rglob("*"):
            mode = self._lstat(child).st_mode
            if stat.S_ISLNK(mode) or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode)):
                raise UploadError(404, "upload_not_found", "Không tìm thấy dữ liệu tải lên")

    def _session(self, session_id: str, *, existing: bool = True) -> Path:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        path = self.root / session_id
        if existing:
            self._validate_tree(path)
        return path

    @staticmethod
    def _chmod(path: Path, mode: int) -> None:
        if os.name == "posix":
            path.chmod(mode)

    def _read_meta(self, session: Path) -> dict:
        try:
            self._regular(session / "meta.json")
            with self._open_session_file(session, ("meta.json",), os.O_RDONLY) as handle:
                meta = json.loads(handle.read().decode("utf-8"))
            if not isinstance(meta, dict):
                raise ValueError
            records_name = meta.get("records_file")
            if records_name is not None:
                if (not isinstance(records_name, str)
                        or not re.fullmatch(r"records-[0-9a-f]{32}\.json", records_name)):
                    raise ValueError
                records_path = session / records_name
                self._regular(records_path)
                info = records_path.stat(follow_symlinks=False)
                key = (str(records_path), info.st_dev, info.st_ino,
                    info.st_size, info.st_mtime_ns)
                with _RECORD_CACHE_LOCK:
                    records = _RECORD_CACHE.get(key)
                    if records is None:
                        with self._open_session_file(session, (records_name,), os.O_RDONLY) as handle:
                            records = json.loads(handle.read().decode("utf-8"))
                        if not isinstance(records, list):
                            raise ValueError
                        records = _freeze_records(records)
                        _RECORD_CACHE[key] = records
                        while len(_RECORD_CACHE) > _RECORD_CACHE_LIMIT:
                            _RECORD_CACHE.popitem(last=False)
                    else:
                        _RECORD_CACHE.move_to_end(key)
                    meta["candidate_records"] = records
            if meta.get("database_saved"):
                raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
            return meta
        except UploadError:
            raise
        except (OSError, ValueError, TypeError):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")

    def _write_meta(self, session: Path, meta: dict) -> None:
        self._directory(session)
        path = session / "meta.json"
        temporary_name = f".meta-{uuid4().hex}.tmp"
        temporary = session / temporary_name
        meta = dict(meta)
        records = meta.pop("candidate_records", None)
        old_records_name = meta.get("records_file")
        new_records_name = None
        if records is not None:
            same_records = False
            if old_records_name:
                try:
                    old_path = session / old_records_name
                    info = old_path.stat(follow_symlinks=False)
                    cache_key = (str(old_path), info.st_dev, info.st_ino,
                        info.st_size, info.st_mtime_ns)
                    with _RECORD_CACHE_LOCK:
                        cached = _RECORD_CACHE.get(cache_key)
                        same_records = cached is records or (cached is not None and cached == records)
                except OSError:
                    same_records = False
            if same_records:
                records_size = meta.get("records_size", 0)
                raw_records = None
            else:
                raw_records = json.dumps(records, ensure_ascii=False,
                    separators=(",", ":")).encode("utf-8")
                records_size = len(raw_records)
            other_bytes = sum(item.get("reserved_size", item.get("size", 0))
                for item in meta.get("files", {}).values())
            if other_bytes + records_size > SESSION_MAX_BYTES:
                raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
            meta["records_size"] = records_size
            if not same_records:
                records_name = f"records-{uuid4().hex}.json"
                new_records_name = records_name
                with self._open_session_file(session, (records_name,),
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL) as handle:
                    handle.write(raw_records)
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    self._fsync_session(session)
                except OSError:
                    self._drop_record_file(session, records_name)
                    raise
                meta["records_file"] = records_name
        metadata_replaced = False
        try:
            with self._open_session_file(session, (temporary_name,),
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL) as handle:
                handle.write(json.dumps(meta, ensure_ascii=False, sort_keys=True).encode("utf-8"))
                handle.flush()
                os.fsync(handle.fileno())
            if os.name == "posix":
                session_fd = self._session_fd(session)
                try:
                    os.replace(temporary_name, "meta.json", src_dir_fd=session_fd, dst_dir_fd=session_fd)
                    metadata_replaced = True
                    if new_records_name:
                        os.fsync(session_fd)
                finally:
                    os.close(session_fd)
            else:
                self._regular(temporary)
                os.replace(temporary, path)
        except BaseException:
            if new_records_name and not metadata_replaced:
                try:
                    self._unlink_session_file(session, ".", new_records_name)
                except (OSError, UploadError):
                    pass
            raise
        finally:
            if os.name == "posix":
                session_fd = self._session_fd(session)
                try:
                    try: os.unlink(temporary_name, dir_fd=session_fd)
                    except FileNotFoundError: pass
                finally:
                    os.close(session_fd)
            else:
                temporary.unlink(missing_ok=True)
        if records is not None and not same_records:
            if old_records_name and old_records_name != meta.get("records_file"):
                self._drop_record_file(session, old_records_name)
            with _RECORD_CACHE_LOCK:
                records_path = session / meta["records_file"]
                info = records_path.stat(follow_symlinks=False)
                cache_key = (str(records_path), info.st_dev, info.st_ino,
                    info.st_size, info.st_mtime_ns)
                _RECORD_CACHE[cache_key] = _freeze_records(records)
                _RECORD_CACHE.move_to_end(cache_key)
                while len(_RECORD_CACHE) > _RECORD_CACHE_LIMIT:
                    _RECORD_CACHE.popitem(last=False)
        elif records is None and old_records_name and "records_file" not in meta:
            self._drop_record_file(session, old_records_name)

    def _lifecycle_meta(self, session: Path) -> dict:
        return self._read_meta(session)

    def _touch(self, session: Path, meta: dict) -> None:
        meta["accessed_at"] = datetime.now(timezone.utc).timestamp()
        self._write_meta(session, meta)

    def _touch_read(self, session: Path, meta: dict) -> None:
        now = datetime.now(timezone.utc).timestamp()
        interval = min(READ_TOUCH_INTERVAL_SECONDS, SESSION_IDLE_TTL_SECONDS / 10)
        if now - float(meta["accessed_at"]) >= interval:
            meta["accessed_at"] = now
            self._write_meta(session, meta)

    def create_session(self, *, session_id: str | None = None,
            persistent: bool = False) -> dict[str, str]:
        self.ensure_available()
        with self.root_lock:
            self.sweep_expired()
            self.root.mkdir(parents=True, exist_ok=True)
            self._chmod(self.root, stat.S_IRWXU)
            live = []
            for path in self.root.iterdir():
                if not valid_id(path.name) or path.is_symlink() or not path.is_dir():
                    continue
                try:
                    if not self._lifecycle_meta(path).get("persistent"):
                        live.append(path)
                except UploadError:
                    continue
            if len(live) >= MAX_LIVE_SESSIONS:
                raise UploadError(409, "too_many_sessions", "Đã đạt giới hạn phiên tải lên")
            session_id = session_id or uuid4().hex
            if not valid_id(session_id):
                raise UploadError(400, "invalid_session_id", "Mã phiên không hợp lệ")
            session = self._session(session_id, existing=False)
            try:
                session.mkdir(mode=0o700)
                for name in ("sheet", "attachments"):
                    (session / name).mkdir(mode=0o700)
                now = datetime.now(timezone.utc).timestamp()
                self._write_meta(session, {"session_id": session_id, "created_at": now,
                    "accessed_at": now, "files": {}, "persistent": persistent})
            except BaseException:
                if session.exists() and not session.is_symlink():
                    try:
                        self._delete(session)
                    except UploadError as cleanup_error:
                        raise cleanup_error
                raise
        return {"session_id": session_id}

    def get_session(self, session_id: str, *, touch: bool = True) -> tuple[Path, dict]:
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            if "candidate_records" in meta:
                meta["candidate_records"] = deepcopy(meta["candidate_records"])
            if touch:
                self._touch_read(session, meta)
        return session, meta

    @staticmethod
    def _extension(name: str, allowed: set[str]) -> str:
        lower = name.casefold()
        suffixes = Path(lower).suffixes
        extension = suffixes[-1] if suffixes else ""
        if extension not in allowed or any(value in _BLOCKED_INNER_SUFFIXES for value in suffixes[:-1]):
            raise UploadError(415, "unsupported_file_type", "Loại tệp không được hỗ trợ")
        return extension

    @staticmethod
    def _validate_content(source, extension: str) -> None:
        try:
            with source as handle:
                if extension == ".pdf":
                    if handle.read(5) != b"%PDF-":
                        raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
                    return
                if handle.read(4) != b"PK\x03\x04":
                    raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
                handle.seek(0)
                with zipfile.ZipFile(handle) as archive:
                    entries = archive.infolist()
                    if len(entries) > ZIP_MAX_ENTRIES or sum(item.file_size for item in entries) > ZIP_MAX_UNCOMPRESSED_BYTES:
                        raise UploadError(415, "unsafe_archive", "Tệp nén vượt giới hạn an toàn")
                    names = set(archive.namelist())
                    required = "xl/workbook.xml" if extension == ".xlsx" else "word/document.xml"
                    if "[Content_Types].xml" not in names or required not in names:
                        raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")
                    ET.fromstring(archive.read("[Content_Types].xml"))
                    ET.fromstring(archive.read(required))
        except (OSError, KeyError, zipfile.BadZipFile, ET.ParseError):
            raise UploadError(415, "invalid_file_content", "Nội dung tệp không hợp lệ")

    async def store_stream(self, session_id: str, kind: str, name: str, stream,
            content_length: str | None) -> dict:
        display_name = sanitize_display_name(name)
        type_name = unicodedata.normalize("NFC", name.replace("\x00", ""))
        type_name = re.split(r"[/\\]", type_name)[-1]
        type_name = "".join(char for char in type_name
            if not unicodedata.category(char).startswith("C"))
        type_name = " ".join(type_name.split())
        allowed = {".xlsx"} if kind == "sheet" else {".pdf", ".docx"}
        extension = self._extension(type_name, allowed)
        file_limit = SHEET_MAX_BYTES if kind == "sheet" else ATTACHMENT_MAX_BYTES
        try:
            declared = int(content_length) if content_length is not None else None
        except ValueError:
            raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
        if declared is not None and (declared < 0 or declared > file_limit):
            raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
        file_id = uuid4().hex
        folder = "sheet" if kind == "sheet" else "attachments"
        lock = _lock(f"{self.root}/{session_id}")
        reservation = declared if declared is not None else file_limit
        with lock:
            session = self._session(session_id)
            meta = self._read_meta(session)
            files = meta["files"]
            relevant = [item for item in files.values() if item["kind"] == kind]
            if kind == "sheet" and relevant:
                raise UploadError(409, "sheet_exists", "Phiên đã có tệp bảng tính")
            if kind == "attachment" and len(relevant) >= ATTACHMENT_MAX_COUNT:
                raise UploadError(409, "attachment_limit", "Đã đạt giới hạn tệp đính kèm")
            reserved_total = meta.get("records_size", 0) + sum(
                item.get("reserved_size", item.get("size", 0)) for item in files.values())
            if reserved_total + reservation > SESSION_MAX_BYTES:
                raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
            parent = re.split(r"[/\\]", unicodedata.normalize("NFC", name.replace("\x00", "")))
            parent_name = parent[-2] if len(parent) > 1 else ""
            item = {"file_id": file_id, "kind": kind, "extension": extension,
                "display_name": display_name, "candidate_folder": sanitize_display_name(parent_name),
                "size": 0, "reserved_size": reservation, "state": "uploading"}
            files[file_id] = item
            self._touch(session, meta)
            self._directory(session / folder)
            filename = f"{file_id}{extension}"
        size = 0
        try:
            records = None
            if kind == "sheet":
                payload = bytearray()
                async for chunk in stream:
                    size += len(chunk)
                    if size > file_limit or size > reservation:
                        raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
                    payload.extend(chunk)
                self._validate_content(BytesIO(payload), extension)
                try:
                    headers, rows = read_xlsx(BytesIO(payload))
                    if looks_like_form(headers):
                        records = serialize_records(map_form_rows(headers, rows))
                except XlsxError as exc:
                    if "size limit" in str(exc):
                        raise UploadError(415, "xlsx_too_large", "Bảng tính vượt giới hạn an toàn")
                    raise UploadError(415, "unsafe_archive", "Tệp nén vượt giới hạn an toàn")
                signed_form = records is not None and len(payload) >= MARKER_LENGTH \
                    and payload[-MARKER_LENGTH:].startswith(MARKER_PREFIX)
                if records is None or signed_form:
                    with self._open_session_file(session, (folder, filename),
                            os.O_WRONLY | os.O_CREAT | os.O_EXCL) as handle:
                        handle.write(payload)
            else:
                with self._open_session_file(session, (folder, filename),
                        os.O_WRONLY | os.O_CREAT | os.O_EXCL) as handle:
                    async for chunk in stream:
                        size += len(chunk)
                        if size > file_limit or size > reservation:
                            raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
                        handle.write(chunk)
                self._validate_content(self._open_session_file(
                    session, (folder, filename), os.O_RDONLY), extension)
        except BaseException as original:
            cleanup_failed = False
            try: self._unlink_session_file(session, folder, filename)
            except OSError: cleanup_failed = True
            with lock:
                try:
                    session = self._session(session_id)
                    meta = self._read_meta(session)
                    meta["files"].pop(file_id, None)
                    self._touch(session, meta)
                except UploadError:
                    cleanup_failed = True
            if cleanup_failed:
                raise UploadError(409, "cleanup_incomplete", "Không thể hoàn tất dọn dẹp tệp") from original
            raise
        with lock:
            session = self._session(session_id)
            meta = self._read_meta(session)
            item = meta["files"].get(file_id)
            if item is None:
                self._unlink_session_file(session, folder, filename)
                raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
            if records is not None:
                meta["candidate_records"] = records
                if not signed_form:
                    meta["files"].pop(file_id)
            item.update({"size": size, "state": "ready"})
            item.pop("reserved_size", None)
            self._touch(session, meta)
        return {"kind": "form", "record_count": len(records)} if records is not None else item

    def find_file(self, session_id: str, file_id: str) -> tuple[object, dict]:
        if not valid_id(file_id):
            raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
        with _lock(f"{self.root}/{session_id}"):
            session, meta = self.get_session(session_id)
            item = meta["files"].get(file_id)
            if item is None or item.get("state", "ready") != "ready":
                raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
            folder = "sheet" if item["kind"] == "sheet" else "attachments"
            path = session / folder / f"{file_id}{item['extension']}"
            self._regular(path)
            try:
                handle = self._open_session_file(session,
                    (folder, f"{file_id}{item['extension']}"), os.O_RDONLY)
            except OSError:
                raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
            return handle, item

    def assign_attachment(self, session_id: str, file_id: str,
            candidate_code: str | None) -> dict:
        if not valid_id(file_id):
            raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            item = meta["files"].get(file_id)
            if item is None or item["kind"] != "attachment" \
                    or item.get("state", "ready") != "ready":
                raise UploadError(404, "file_not_found", "Không tìm thấy tệp")
            codes = {record["candidate_code"] for record in meta.get("candidate_records", [])}
            if not codes:
                sheet = next((value for value in meta["files"].values()
                    if value["kind"] == "sheet" and value.get("state", "ready") == "ready"), None)
                if sheet is not None:
                    try:
                        with self._open_session_file(session,
                                ("sheet", f"{sheet['file_id']}{sheet['extension']}"), os.O_RDONLY) as handle:
                            codes = {row[0].strip() for row in read_xlsx(handle)[1] if row and row[0].strip()}
                    except XlsxError:
                        codes = set()
            if candidate_code is not None and candidate_code not in codes:
                raise UploadError(422, "unknown_candidate", "Không tìm thấy ứng viên")
            if candidate_code is None:
                item.pop("candidate_code", None)
            else:
                item["candidate_code"] = candidate_code
            self._touch(session, meta)
            return item

    def open_sheet(self, session_id: str) -> tuple[object | None, dict]:
        with _lock(f"{self.root}/{session_id}"):
            session, meta = self.get_session(session_id)
            sheet = next((item for item in meta["files"].values()
                if item["kind"] == "sheet" and item.get("state", "ready") == "ready"), None)
            if sheet is None:
                return None, meta
            path = session / "sheet" / f"{sheet['file_id']}{sheet['extension']}"
            self._regular(path)
            try:
                return self._open_session_file(session,
                    ("sheet", f"{sheet['file_id']}{sheet['extension']}"), os.O_RDONLY), meta
            except OSError:
                raise UploadError(404, "file_not_found", "Không tìm thấy tệp")

    def synthetic_sheet(self, session_id: str) -> bool:
        from app.ai.synthetic_gate import verify_synthetic_file
        session, meta = self.get_session(session_id, touch=False)
        sheet = next((item for item in meta["files"].values()
            if item["kind"] == "sheet" and item.get("state", "ready") == "ready"), None)
        if sheet is None:
            return False
        path = session / "sheet" / f"{sheet['file_id']}{sheet['extension']}"
        self._regular(path)
        return verify_synthetic_file(path, self.root.parent).allowed

    def ai_sources(self, session_id: str, candidate_id: str) -> tuple[Path | None, Path | None, dict]:
        """Resolve one candidate's sheet and first CV using server-owned metadata only."""
        from app.upload.completeness import type_documents
        from app.upload.candidates import attachment_owner, candidate_code_lookup

        session, meta = self.get_session(session_id, touch=False)
        record = next((item for item in meta.get("candidate_records", [])
            if item.get("candidate_code") == candidate_id), None)
        if record is None:
            raise UploadError(404, "candidate_not_found", "Không tìm thấy ứng viên")
        sheet = next((item for item in meta["files"].values()
            if item["kind"] == "sheet" and item.get("state", "ready") == "ready"), None)
        if sheet is None:
            return None, None, record
        sheet_path = session / "sheet" / f"{sheet['file_id']}{sheet['extension']}"
        self._regular(sheet_path)
        lookup = candidate_code_lookup(item["candidate_code"]
            for item in meta.get("candidate_records", []))
        attachments = [item for item in meta["files"].values()
            if item["kind"] == "attachment" and item.get("state", "ready") == "ready"
            and attachment_owner(item, lookup) == candidate_id]
        cv_names = set(type_documents([item["display_name"] for item in attachments])["cv"])
        cv = next((item for item in attachments if item["display_name"] in cv_names), None)
        cv_path = None
        if cv is not None:
            cv_path = session / "attachments" / f"{cv['file_id']}{cv['extension']}"
            self._regular(cv_path)
        return sheet_path, cv_path, record

    def ai_candidate_codes(self, session_id: str) -> tuple[str, ...]:
        """Return the upload's candidates in source order without extending its lifetime."""
        _session, meta = self.get_session(session_id, touch=False)
        return tuple(item["candidate_code"] for item in meta.get("candidate_records", [])
            if item.get("candidate_code"))

    def ai_batch_sources(self, session_id: str) -> tuple[Path | None,
            dict[str, tuple[Path | None, dict]], tuple[str, ...]]:
        """Resolve one request's batch inputs from one upload-record read."""
        from app.upload.completeness import type_documents
        from app.upload.candidates import attachment_owner, candidate_code_lookup

        session, meta = self.get_session(session_id, touch=False)
        records = [item for item in meta.get("candidate_records", [])
            if item.get("candidate_code")]
        lookup = candidate_code_lookup(item["candidate_code"] for item in records)
        attachments = [item for item in meta["files"].values()
            if item["kind"] == "attachment" and item.get("state", "ready") == "ready"]
        by_code = {item["candidate_code"]: [] for item in records}
        for item in attachments:
            owner = attachment_owner(item, lookup)
            if owner is not None:
                by_code[owner].append(item)
        sources = {}
        for record in records:
            code = record["candidate_code"]
            owned = by_code[code]
            cv_names = set(type_documents([item["display_name"] for item in owned])["cv"])
            cv = next((item for item in owned if item["display_name"] in cv_names), None)
            cv_path = None if cv is None else session / "attachments" / f"{cv['file_id']}{cv['extension']}"
            sources[code] = (cv_path, record)
        sheet = next((item for item in meta["files"].values()
            if item["kind"] == "sheet" and item.get("state", "ready") == "ready"), None)
        sheet_path = None if sheet is None else session / "sheet" / f"{sheet['file_id']}{sheet['extension']}"
        if sheet_path is not None:
            self._regular(sheet_path)
        saved = meta.get("ai_results", {})
        pending = tuple(item["candidate_code"] for item in records
            if item["candidate_code"] not in saved)
        return sheet_path, sources, pending

    def validate_ai_source(self, path: Path) -> None:
        """Require a snapshotted AI source to still be a regular file before use."""
        self._regular(path)

    def ai_pending_codes(self, session_id: str) -> tuple[str, ...]:
        """Return candidates without a saved AI result, preserving source order."""
        _session, meta = self.get_session(session_id, touch=False)
        saved = meta.get("ai_results", {})
        return tuple(item["candidate_code"] for item in meta.get("candidate_records", [])
            if item.get("candidate_code") and item["candidate_code"] not in saved)

    def list_positions(self) -> list[str]:
        """Return positions from valid sessions without exposing the storage root."""
        found = set()
        try:
            self.ensure_available()
            if not self.root.is_dir() or self.root.is_symlink():
                return []
            for path in self.root.iterdir():
                if not valid_id(path.name):
                    continue
                try:
                    _, meta = self.get_session(path.name, touch=False)
                    found.update(item["position"] for item in meta.get("candidate_records", [])
                        if isinstance(item, dict) and isinstance(item.get("position"), str)
                        and item["position"])
                except UploadError:
                    continue
        except (OSError, UploadError):
            return []
        return sorted(found)

    def save_ai_fit(self, session_id: str, candidate_id: str, fit: dict) -> None:
        """Keep the latest accepted estimate only inside its upload session."""
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            if not any(item.get("candidate_code") == candidate_id
                    for item in meta.get("candidate_records", [])):
                raise UploadError(404, "candidate_not_found", "Không tìm thấy ứng viên")
            meta.setdefault("ai_fits", {})[candidate_id] = fit
            self._touch(session, meta)

    def save_ai_result(self, session_id: str, candidate_id: str, result: dict) -> dict:
        """Replace one candidate's accepted publication payload inside its upload session."""
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            if not any(item.get("candidate_code") == candidate_id
                    for item in meta.get("candidate_records", [])):
                raise UploadError(404, "candidate_not_found", "Không tìm thấy ứng viên")
            kept = {key: result[key] for key in AI_RESULT_KEYS if key in result}
            kept["created_at"] = datetime.now(timezone.utc).isoformat()
            meta.setdefault("ai_results", {})[candidate_id] = kept
            self._touch(session, meta)
            return kept

    def save_ai_notes(self, session_id: str, candidate_id: str, notes: list[dict]) -> None:
        """Replace one candidate's validated notes inside its upload session."""
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            if not any(item.get("candidate_code") == candidate_id
                    for item in meta.get("candidate_records", [])):
                raise UploadError(404, "candidate_not_found", "Không tìm thấy ứng viên")
            meta.setdefault("ai_notes", {})[candidate_id] = {
                "notes": notes,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
            self._touch(session, meta)

    def ai_notes(self, session_id: str) -> dict[str, list[dict]]:
        """Read validated notes without extending the upload session lifetime."""
        with _lock(f"{self.root}/{session_id}"):
            _session, meta = self.get_session(session_id, touch=False)
            return {candidate_id: [dict(note) for note in item.get("notes", [])]
                for candidate_id, item in meta.get("ai_notes", {}).items()}

    def claim_ai_question(self, session_id: str, limit: int) -> bool:
        """Atomically consume one upload-scoped AI question allowance."""
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._read_meta(session)
            count = int(meta.get("ai_chat_questions", 0))
            if count >= limit:
                return False
            meta["ai_chat_questions"] = count + 1
            self._touch(session, meta)
            return True

    def delete_session(self, session_id: str) -> None:
        with self.root_lock, _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            self._delete(session)

    def _delete(self, session: Path) -> None:
        if session.parent != self.root or not valid_id(session.name):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        mode = self._lstat(session).st_mode
        if stat.S_ISLNK(mode):
            self._unlink_root_name(session.name)
            return
        if not stat.S_ISDIR(mode):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        with _RECORD_CACHE_LOCK:
            for key in tuple(_RECORD_CACHE):
                if key[0].startswith(str(session) + os.sep):
                    _RECORD_CACHE.pop(key, None)
        if os.name == "posix":
            root_fd = os.open(self.root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_NOFOLLOW", 0))
            try:
                current = os.stat(session.name, dir_fd=root_fd, follow_symlinks=False)
                if not stat.S_ISDIR(current.st_mode):
                    raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
                try:
                    shutil.rmtree(session.name, dir_fd=root_fd)
                except OSError:
                    raise UploadError(409, "cleanup_conflict", "Không thể xóa phiên an toàn")
            finally:
                os.close(root_fd)
        else:
            self._directory(session)
            shutil.rmtree(session)

    def sweep_expired(self, *, now: float | None = None) -> None:
        self.ensure_available()
        if not self.root.is_dir():
            return
        current = datetime.now(timezone.utc).timestamp() if now is None else now
        failed = False
        with self.root_lock:
            for path in self.root.iterdir():
                if not valid_id(path.name):
                    continue
                with _lock(f"{self.root}/{path.name}"):
                    try:
                        if path.is_symlink():
                            self._unlink_root_name(path.name)
                            continue
                        session = self._session(path.name)
                        meta = self._lifecycle_meta(session)
                    except (KeyError, TypeError, ValueError, UploadError):
                        continue
                    if not meta.get("persistent") and current - float(meta["accessed_at"]) > SESSION_IDLE_TTL_SECONDS:
                        try:
                            self._delete(session)
                        except UploadError:
                            failed = True
        if failed:
            raise UploadError(409, "cleanup_incomplete", "Không thể hoàn tất dọn dẹp phiên")

    def purge_all(self) -> None:
        self.ensure_available()
        if not self.root.is_dir():
            return
        failed = False
        with self.root_lock:
            for path in self.root.iterdir():
                if not valid_id(path.name):
                    continue
                with _lock(f"{self.root}/{path.name}"):
                    try:
                        if path.is_symlink():
                            self._unlink_root_name(path.name)
                        else:
                            try:
                                meta = self._lifecycle_meta(self._session(path.name))
                            except UploadError:
                                try:
                                    with self._open_session_file(path, ("meta.json",),
                                            os.O_RDONLY) as handle:
                                        marker = json.loads(handle.read().decode("utf-8"))
                                except (OSError, ValueError, TypeError, UploadError):
                                    marker = {}
                                if isinstance(marker, dict) and marker.get("database_saved"):
                                    # DATABASE_URL may have been removed; keep its local files.
                                    continue
                                meta = {}
                            if not isinstance(meta, dict) or not meta.get("persistent"):
                                self._delete(path)
                    except UploadError:
                        failed = True
        if failed:
            raise UploadError(409, "cleanup_incomplete", "Không thể hoàn tất dọn dẹp phiên")
