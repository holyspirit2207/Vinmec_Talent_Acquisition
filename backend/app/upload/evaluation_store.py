"""Local HR evaluation overrides, keyed by normalized applicant identity."""
from datetime import datetime, timezone
import hmac
import json
import os
from pathlib import Path
import re
import stat
from unicodedata import normalize
from uuid import uuid4

from .form_mapping import _approved_evaluation

try:
    import fcntl
except ImportError:  # Preserve application startup on Windows.
    fcntl = None


class EvaluationError(Exception):
    pass


def _identity(record):
    # Identity uses the position main stored (identity_position), so evaluations saved before
    # positions were regrouped keep matching. Records from older sessions lack the key.
    position = record["identity_position"] if "identity_position" in record else record.get("position")
    fields = [" ".join(normalize("NFC", (value or "")).casefold().split())
        for value in (record.get("full_name"), record.get("submitted_date"), position, record.get("hospital"))]
    if not fields[0] or not fields[1]:
        raise EvaluationError("identity_incomplete")
    # Encode field boundaries even when the applicant data contains delimiters.
    return json.dumps(fields, ensure_ascii=False).encode()


def _valid_stored_evaluation(value):
    if not isinstance(value, str) or not value:
        return False
    # Truncation can leave a space at the end of a 60-character value.
    return value in (_approved_evaluation(value), _approved_evaluation(value + "x"))


def _read(directory, name):
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    with os.fdopen(fd, "rb") as handle:
        if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
            raise ValueError
        return handle.read()


def _replace(directory, name, content):
    temporary = f".hr-evaluations-{uuid4().hex}.tmp"
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
        0o600, dir_fd=directory)
    try:
        with os.fdopen(fd, "wb") as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        try:
            os.fsync(directory)
        except OSError:
            pass  # The replacement has already committed.
    finally:
        try:
            os.unlink(temporary, dir_fd=directory)
        except FileNotFoundError:
            pass


class EvaluationStore:
    filename = "hr-evaluations.json"
    keyname = "hr-evaluations.key"

    def __init__(self, data_dir):
        self.data_dir = Path(data_dir)

    def _load(self, directory):
        try:
            entries = json.loads(_read(directory, self.filename))
        except FileNotFoundError:
            entries = None
        except RecursionError as exc:
            raise ValueError from exc
        else:
            if not isinstance(entries, dict):
                raise ValueError
            for digest, entry in entries.items():
                if (not re.fullmatch("[0-9a-f]{64}", digest) or not isinstance(entry, dict)
                        or entry.keys() != {"evaluation", "updated_at"}
                        or not _valid_stored_evaluation(entry["evaluation"])):
                    raise ValueError
                datetime.fromisoformat(entry["updated_at"])

        try:
            key = _read(directory, self.keyname)
        except FileNotFoundError:
            if entries is not None:
                raise ValueError from None
            key = None
        if key is not None and len(key) != 32:
            raise ValueError
        return key, entries or {}

    def _open(self):
        return os.open(self.data_dir, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)

    def snapshot(self):
        if fcntl is None:
            return None, {}
        try:
            directory = self._open()
            try:
                return self._load(directory)
            finally:
                os.close(directory)
        except (OSError, ValueError, TypeError):
            return None, {}

    @staticmethod
    def effective(record, snapshot):
        key, entries = snapshot
        if key is not None:
            try:
                entry = entries.get(hmac.digest(key, _identity(record), "sha256").hex())
                if entry is not None:
                    return entry["evaluation"], "saved"
            except EvaluationError:
                pass
        value = record.get("cv_evaluation")
        return (value if isinstance(value, str) and value else None), "sheet"

    def update(self, record, evaluation):
        if fcntl is None:
            raise EvaluationError("evaluation_store_unavailable")
        identity = _identity(record)
        if evaluation is not None:
            evaluation = _approved_evaluation(evaluation)
            normalized = " ".join(evaluation.casefold().replace("_", " ").split())
            if not evaluation or normalized in {"chua danh gia", "chưa đánh giá"}:
                raise EvaluationError("invalid_evaluation")
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            directory = self._open()
            try:
                fcntl.flock(directory, fcntl.LOCK_EX)
                key, entries = self._load(directory)
                if evaluation is None and key is None:
                    return self.effective(record, (None, {}))
                if key is None:
                    key = os.urandom(32)
                    _replace(directory, self.keyname, key)
                digest = hmac.digest(key, identity, "sha256").hex()
                if evaluation is None:
                    if entries.pop(digest, None) is not None:
                        _replace(directory, self.filename, json.dumps(entries).encode())
                    return self.effective(record, (None, {}))
                entries[digest] = {"evaluation": evaluation,
                    "updated_at": datetime.now(timezone.utc).isoformat()}
                _replace(directory, self.filename, json.dumps(entries).encode())
                return evaluation, "saved"
            finally:
                os.close(directory)
        except (OSError, ValueError, TypeError) as exc:
            raise EvaluationError("evaluation_store_corrupt") from exc
