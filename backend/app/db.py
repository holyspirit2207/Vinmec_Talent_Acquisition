"""Small, fail-closed PostgreSQL stores for evaluations and rules."""

from __future__ import annotations

from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import asyncio
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qsl, urlsplit
from uuid import uuid4

from .config import Settings
from .storage import LocalStorage
from .ai.audit import audit_values_valid, keyed_identifier, safe_identifier
from .ai.budget import BudgetResult, REFUSAL, _policy
from .ai.synthetic_gate import verify_synthetic_file
from .upload.store import ATTACHMENT_MAX_BYTES, UploadError, UploadStore, _lock, valid_id
from .upload.completeness import CompletenessConfigError, load_rules
from .upload.evaluation_store import (EvaluationError, _identity, _read, _replace,
    _valid_stored_evaluation)
from .upload.form_mapping import _approved_evaluation
from .upload.rules_store import RulesStore, RulesStoreError

try:
    import fcntl
except ImportError:
    fcntl = None


class DatabaseConfigurationError(RuntimeError):
    pass


class _TransactionFailure(RuntimeError):
    def __init__(self, commit_attempted: bool):
        self.commit_attempted = commit_attempted
        super().__init__("database_transaction_failed")


def _transaction_error(error: Exception, commit_attempted: bool) -> Exception:
    try:
        error.commit_attempted = commit_attempted
        return error
    except Exception:
        return _TransactionFailure(commit_attempted)


def _checked_url(value: str, driver) -> str:
    try:
        if "PGHOSTADDR" in os.environ or "PGSERVICE" in os.environ:
            raise ValueError
        parsed = urlsplit(value)
        if parsed.scheme not in {"postgres", "postgresql"}:
            raise ValueError
        query = dict(parse_qsl(parsed.query, keep_blank_values=True))
        if {key.casefold() for key in query} & {"host", "hostaddr", "service"}:
            raise ValueError
        conninfo = driver.conninfo.conninfo_to_dict(value)
        if "hostaddr" in conninfo or "service" in conninfo:
            raise ValueError
        host = conninfo.get("host", "")
        if (not isinstance(host, str) or not host or host != host.strip()
                or "," in host or "@" in host or host.startswith("/")
                or any(character.isspace() for character in host)):
            raise ValueError
        host = host.casefold()
        local = host in {"localhost", "127.0.0.1", "::1"}
        if not local and conninfo.get("sslmode", "").casefold() not in {
                "require", "verify-ca", "verify-full"}:
            raise ValueError
    except Exception:
        raise DatabaseConfigurationError("database_configuration_invalid") from None
    return value


class _Database:
    def __init__(self, url: str):
        try:
            import psycopg
        except ImportError:
            raise DatabaseConfigurationError("database_driver_missing") from None
        self.driver = psycopg
        self.url = _checked_url(url, self.driver)
        self._connection = None
        self._lock = threading.RLock()
        try:
            with self.transaction() as connection:
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_evaluations (
                    digest char(64) PRIMARY KEY, evaluation text NOT NULL,
                    updated_at timestamptz NOT NULL)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_rules (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    content text NOT NULL)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_uploads (
                    upload_id char(32) PRIMARY KEY,
                    created_at timestamptz NOT NULL,
                    saved_at timestamptz NOT NULL,
                    files text NOT NULL,
                    sheet_filename text NOT NULL,
                    ai_chat_questions integer NOT NULL DEFAULT 0)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_applicants (
                    upload_id char(32) NOT NULL REFERENCES vta_uploads(upload_id)
                        ON DELETE CASCADE,
                    candidate_id text NOT NULL,
                    ordinal integer NOT NULL,
                    record text NOT NULL,
                    ai_result text,
                    ai_notes text,
                    ai_fit text,
                    PRIMARY KEY (upload_id, candidate_id))""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_ai_budget_meta (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    audit_key bytea NOT NULL CHECK (octet_length(audit_key) = 32),
                    last_seen double precision NOT NULL CHECK (last_seen >= 0))""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_ai_budget_counters (
                    window_key text PRIMARY KEY, calls integer NOT NULL CHECK (calls >= 0),
                    tokens integer NOT NULL CHECK (tokens >= 0))""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_ai_budget_candidates (
                    candidate_hash char(64) PRIMARY KEY,
                    calls integer NOT NULL CHECK (calls >= 0),
                    last_failure double precision,
                    touched double precision NOT NULL)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_ai_budget_reservations (
                    id char(32) PRIMARY KEY, candidate_hash char(64) NOT NULL,
                    day char(10) NOT NULL, month char(7) NOT NULL,
                    tokens integer NOT NULL CHECK (tokens > 0),
                    created double precision NOT NULL, finished boolean NOT NULL DEFAULT false)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_ai_budget_audit (
                    sequence bigserial PRIMARY KEY, timestamp double precision NOT NULL,
                    candidate_hash char(64) NOT NULL, upload_hash char(64) NOT NULL,
                    status text NOT NULL, call_count integer NOT NULL,
                    token_count integer NOT NULL, latency_bucket text NOT NULL,
                    guardrail_decision text NOT NULL, refusal_reason text NOT NULL)""")
                connection.execute("""INSERT INTO vta_ai_budget_meta
                    (singleton, audit_key, last_seen) VALUES (true, %s, 0)
                    ON CONFLICT (singleton) DO NOTHING""", (secrets.token_bytes(32),))
        except Exception:
            raise DatabaseConfigurationError("database_unavailable") from None

    def connect(self):
        return self.driver.connect(self.url, connect_timeout=10, prepare_threshold=None,
            tcp_user_timeout=10000, keepalives=1, keepalives_idle=10,
            keepalives_interval=5, keepalives_count=2)

    def _shared_connection(self):
        if self._connection is None or self._connection.closed:
            self._connection = self.connect()
        return self._connection

    @contextmanager
    def transaction(self):
        with self._lock:
            try:
                connection = self._shared_connection()
                try:
                    connection.execute("""SELECT
                        set_config('statement_timeout', '5000', true),
                        set_config('lock_timeout', '3000', true)""")
                except Exception:
                    try:
                        connection.rollback()
                    except Exception:
                        pass
                    try:
                        connection.close()
                    except Exception:
                        pass
                    self._connection = None
                    connection = self._shared_connection()
                    connection.execute("""SELECT
                        set_config('statement_timeout', '5000', true),
                        set_config('lock_timeout', '3000', true)""")
            except Exception as exc:
                raise _transaction_error(exc, False) from None
            try:
                yield connection
            except Exception as exc:
                try:
                    connection.rollback()
                except Exception:
                    try:
                        connection.close()
                    except Exception:
                        pass
                    self._connection = None
                raise _transaction_error(exc, False) from None
            except BaseException:
                try:
                    connection.rollback()
                except Exception:
                    pass
                raise
            try:
                connection.commit()
            except Exception as exc:
                try:
                    connection.rollback()
                except Exception:
                    try:
                        connection.close()
                    except Exception:
                        pass
                    self._connection = None
                raise _transaction_error(exc, True) from None

    def __repr__(self):
        return "_Database(<configured>)"


class DatabaseEvaluations:
    database = True
    keyname = "hr-evaluations.key"

    def __init__(self, database: _Database, data_dir: Path):
        self.db, self.data_dir = database, data_dir
        self._cache = None
        self._lock = threading.RLock()

    def _key(self, create: bool = False) -> bytes | None:
        if fcntl is None:
            raise EvaluationError("evaluation_store_unavailable")
        try:
            self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            directory = os.open(self.data_dir,
                os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            try:
                fcntl.flock(directory, fcntl.LOCK_EX if create else fcntl.LOCK_SH)
                try:
                    key = _read(directory, self.keyname)
                except FileNotFoundError:
                    if not create:
                        return None
                    key = os.urandom(32)
                    _replace(directory, self.keyname, key)
                if len(key) != 32:
                    raise ValueError
                return key
            finally:
                os.close(directory)
        except (OSError, ValueError, TypeError):
            raise EvaluationError("evaluation_store_unavailable") from None

    def snapshot(self):
        with self._lock:
            if self._cache is not None:
                return deepcopy(self._cache)
            try:
                key = self._key()
                with self.db.transaction() as connection:
                    rows = connection.execute(
                        "SELECT digest, evaluation, updated_at FROM vta_evaluations").fetchall()
                entries = {digest: {"evaluation": evaluation,
                    "updated_at": updated_at.isoformat()} for digest, evaluation, updated_at in rows}
                if any(not re.fullmatch("[0-9a-f]{64}", digest)
                        or not _valid_stored_evaluation(entry["evaluation"])
                        for digest, entry in entries.items()):
                    raise ValueError
                self._cache = (key, entries)
                return deepcopy(self._cache)
            except Exception:
                raise EvaluationError("evaluation_store_unavailable") from None

    @staticmethod
    def effective(record, snapshot):
        from .upload.evaluation_store import EvaluationStore
        return EvaluationStore.effective(record, snapshot)

    def update(self, record, evaluation):
        identity = _identity(record)
        if evaluation is not None:
            evaluation = _approved_evaluation(evaluation)
            normalized = " ".join(evaluation.casefold().replace("_", " ").split())
            if not evaluation or normalized in {"chua danh gia", "chưa đánh giá"}:
                raise EvaluationError("invalid_evaluation")
        try:
            with self._lock:
                key = self._key(create=evaluation is not None)
                if key is None:
                    return self.effective(record, (None, {}))
                digest = hmac.digest(key, identity, "sha256").hex()
                with self.db.transaction() as connection:
                    if evaluation is None:
                        connection.execute("DELETE FROM vta_evaluations WHERE digest = %s", (digest,))
                    else:
                        now = datetime.now(timezone.utc)
                        connection.execute("""INSERT INTO vta_evaluations
                            (digest, evaluation, updated_at) VALUES (%s, %s, %s)
                            ON CONFLICT (digest) DO UPDATE SET evaluation = EXCLUDED.evaluation,
                            updated_at = EXCLUDED.updated_at""", (digest, evaluation, now))
                if self._cache is not None:
                    cached_key, entries = self._cache
                    if evaluation is None:
                        entries.pop(digest, None)
                    else:
                        entries[digest] = {"evaluation": evaluation,
                            "updated_at": now.isoformat()}
                    self._cache = (cached_key or key, entries)
                return self.effective(record, (None, {})) if evaluation is None \
                    else (evaluation, "saved")
        except EvaluationError:
            with self._lock:
                self._cache = None
            raise
        except Exception:
            with self._lock:
                self._cache = None
            raise EvaluationError("evaluation_store_unavailable") from None


class DatabaseRules:
    def __init__(self, database: _Database, data_dir: Path):
        self.db, self.data_dir = database, data_dir
        self.validator = RulesStore(data_dir)
        self._cache = None
        self._lock = threading.RLock()

    def load(self):
        with self._lock:
            if self._cache is not None:
                return self._cache
            try:
                with self.db.transaction() as connection:
                    row = connection.execute(
                        "SELECT content FROM vta_rules WHERE singleton = true").fetchone()
                self._cache = load_rules(self.data_dir,
                    None if row is None else row[0].encode("utf-8"))
                return self._cache
            except CompletenessConfigError:
                raise
            except Exception:
                raise CompletenessConfigError() from None

    def replace(self, content: bytes):
        normalized, encoded = self.validator.validate_bytes(content)
        try:
            with self._lock:
                with self.db.transaction() as connection:
                    connection.execute("""INSERT INTO vta_rules (singleton, content)
                        VALUES (true, %s) ON CONFLICT (singleton)
                        DO UPDATE SET content = EXCLUDED.content""", (encoded.decode("utf-8"),))
                self._cache = load_rules(self.data_dir, encoded)
                return normalized
        except Exception:
            with self._lock:
                self._cache = None
            raise RulesStoreError("rules_write_failed") from None


class DatabaseUploadStore(UploadStore):
    """Local validated files with synthetic session records in PostgreSQL."""

    unavailable = UploadError(503, "upload_store_unavailable",
        "Không thể truy cập kho dữ liệu đã lưu. Vui lòng thử lại.")

    def __init__(self, data_dir: Path | str, database: _Database):
        super().__init__(data_dir)
        self.db = database
        # shortcut: one local process owns this write-through cache to avoid batch N+1 reads.
        self._cache: dict[str, dict] = {}
        self._persisted: dict[str, dict] = {}

    def _local_meta(self, session: Path) -> dict:
        try:
            self._regular(session / "meta.json")
            with self._open_session_file(session, ("meta.json",), os.O_RDONLY) as handle:
                value = json.loads(handle.read().decode("utf-8"))
            if not isinstance(value, dict):
                raise ValueError
            if value.get("records_file") and not value.get("database_saved"):
                return UploadStore._read_meta(self, session)
            return value
        except (OSError, ValueError, TypeError):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên") from None

    def _database_meta(self, upload_id: str, *, refresh: bool = False) -> dict:
        with _lock(f"{self.root}/{upload_id}"):
            if not refresh and upload_id in self._cache:
                return deepcopy(self._cache[upload_id])
            try:
                with self.db.transaction() as connection:
                    upload = connection.execute("""SELECT created_at, files,
                        ai_chat_questions FROM vta_uploads WHERE upload_id = %s""",
                        (upload_id,)).fetchone()
                    if upload is None:
                        raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
                    applicants = connection.execute("""SELECT record, ai_result, ai_notes,
                        ai_fit FROM vta_applicants WHERE upload_id = %s ORDER BY ordinal""",
                        (upload_id,)).fetchall()
                records, results, notes, fits = [], {}, {}, {}
                for raw_record, raw_result, raw_notes, raw_fit in applicants:
                    record = json.loads(raw_record)
                    candidate_id = record.get("candidate_code")
                    records.append(record)
                    if raw_result is not None: results[candidate_id] = json.loads(raw_result)
                    if raw_notes is not None: notes[candidate_id] = json.loads(raw_notes)
                    if raw_fit is not None: fits[candidate_id] = json.loads(raw_fit)
                meta = {"session_id": upload_id, "created_at": upload[0].timestamp(),
                    "accessed_at": upload[0].timestamp(), "files": json.loads(upload[1]),
                    "candidate_records": records, "persistent": True, "database_saved": True,
                    "ai_chat_questions": upload[2]}
                if results: meta["ai_results"] = results
                if notes: meta["ai_notes"] = notes
                if fits: meta["ai_fits"] = fits
                self._cache[upload_id] = deepcopy(meta)
                self._persisted[upload_id] = deepcopy(meta)
                return deepcopy(meta)
            except UploadError:
                raise
            except Exception:
                raise self.unavailable from None

    def _read_meta(self, session: Path) -> dict:
        local = self._local_meta(session)
        if local.get("database_uncertain"):
            reconciled = self._reconcile_initial_save(session, local)
            if reconciled is None:
                raise self.unavailable
            return self._database_meta(session.name) if reconciled else self._local_meta(session)
        return self._database_meta(session.name) if local.get("database_saved") else local

    def _lifecycle_meta(self, session: Path) -> dict:
        return self._local_meta(session)

    def _write_marker(self, session: Path, meta: dict) -> None:
        marker = {"session_id": session.name, "created_at": meta["created_at"],
            "accessed_at": meta["accessed_at"], "persistent": True,
            "database_saved": True}
        UploadStore._write_meta(self, session, marker)

    @staticmethod
    def _persisted_view(meta: dict) -> dict:
        value = deepcopy(meta)
        value["files"] = {file_id: item for file_id, item in value.get("files", {}).items()
            if item.get("state", "ready") != "uploading"}
        return value

    def _reconcile_failed_write(self, session: Path, attempted: dict,
            previous: dict | None, commit_attempted: bool) -> None:
        inflight = {file_id: deepcopy(item) for file_id, item in attempted["files"].items()
            if item.get("state") == "uploading"}
        if not commit_attempted and previous is not None:
            for file_id, item in attempted["files"].items():
                if item.get("state", "ready") == "ready" and file_id not in previous["files"]:
                    folder = "sheet" if item["kind"] == "sheet" else "attachments"
                    try:
                        self._unlink_session_file(session, folder,
                            f"{item['file_id']}{item['extension']}")
                    except OSError:
                        pass
        self._cache.pop(session.name, None)
        self._persisted.pop(session.name, None)
        certain = True
        try:
            authoritative = self._database_meta(session.name, refresh=True)
        except UploadError:
            certain = False
            if previous is not None:
                authoritative = deepcopy(previous)
                self._persisted[session.name] = deepcopy(previous)
            else:
                return
        authoritative["files"].update(inflight)
        self._cache[session.name] = authoritative
        if previous is None or not certain or not commit_attempted:
            return
        for file_id, item in attempted["files"].items():
            if (item.get("state", "ready") == "ready"
                    and file_id not in previous["files"]
                    and file_id not in self._persisted.get(session.name, {}).get("files", {})):
                folder = "sheet" if item["kind"] == "sheet" else "attachments"
                try:
                    self._unlink_session_file(session, folder,
                        f"{item['file_id']}{item['extension']}")
                except OSError:
                    pass

    def _write_meta(self, session: Path, meta: dict) -> None:
        with _lock(f"{self.root}/{session.name}"):
            if not meta.get("database_saved"):
                UploadStore._write_meta(self, session, meta)
                return
            persisted = self._persisted.get(session.name)
            database_meta = self._persisted_view(meta)
            unchanged = persisted is not None and persisted.get("files") == database_meta.get("files") \
                and int(persisted.get("ai_chat_questions", 0)) == int(
                    database_meta.get("ai_chat_questions", 0))
            if unchanged:
                self._cache[session.name] = deepcopy(meta)
                return
            try:
                with self.db.transaction() as connection:
                    connection.execute("""UPDATE vta_uploads SET files = %s,
                        ai_chat_questions = %s WHERE upload_id = %s""", (json.dumps(
                        database_meta["files"], ensure_ascii=False),
                        int(database_meta.get("ai_chat_questions", 0)), session.name))
                self._write_marker(session, meta)
                self._cache[session.name] = deepcopy(meta)
                self._persisted[session.name] = database_meta
            except Exception as exc:
                self._reconcile_failed_write(session, meta, persisted,
                    getattr(exc, "commit_attempted", True))
                raise self.unavailable from None

    def _touch(self, session: Path, meta: dict) -> None:
        if meta.get("database_saved"):
            self._write_meta(session, meta)
        else:
            super()._touch(session, meta)

    def get_session(self, session_id: str, *, touch: bool = True) -> tuple[Path, dict]:
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            local = self._local_meta(session)
            if local.get("database_uncertain"):
                reconciled = self._reconcile_initial_save(session, local)
                if reconciled is None:
                    raise self.unavailable
                local = self._local_meta(session)
                if reconciled:
                    return session, self._database_meta(session_id)
            if local.get("database_saved"):
                return session, self._database_meta(session_id)
            if touch:
                super()._touch_read(session, local)
            return session, local

    def _all_files_synthetic(self, session: Path, meta: dict) -> bool:
        for item in meta["files"].values():
            if item.get("state", "ready") != "ready":
                return False
            folder = "sheet" if item["kind"] == "sheet" else "attachments"
            path = session / folder / f"{item['file_id']}{item['extension']}"
            if not verify_synthetic_file(path, self.root.parent).allowed:
                return False
        return True

    def _save_session(self, session: Path, meta: dict) -> None:
        with _lock(f"{self.root}/{session.name}"):
            local_meta = deepcopy(meta)
            records_file = local_meta.get("records_file")
            records = meta.get("candidate_records", [])
            sheet = next(item for item in meta["files"].values() if item["kind"] == "sheet")
            now = datetime.now(timezone.utc)
            try:
                with self.db.transaction() as connection:
                    connection.execute("""INSERT INTO vta_uploads
                        (upload_id, created_at, saved_at, files, sheet_filename)
                        VALUES (%s, %s, %s, %s, %s)""", (session.name,
                        datetime.fromtimestamp(meta["created_at"], timezone.utc), now,
                        json.dumps(meta["files"], ensure_ascii=False), sheet["display_name"]))
                    connection.cursor().executemany("""INSERT INTO vta_applicants
                        (upload_id, candidate_id, ordinal, record) VALUES (%s, %s, %s, %s)""",
                        [(session.name, record["candidate_code"], ordinal,
                          json.dumps(record, ensure_ascii=False))
                         for ordinal, record in enumerate(records)])
                    meta["persistent"] = meta["database_saved"] = True
                    self._write_marker(session, meta)
            except Exception as exc:
                if getattr(exc, "commit_attempted", True):
                    reconciled = self._reconcile_initial_save(session, local_meta)
                    if reconciled is True:
                        meta["persistent"] = meta["database_saved"] = True
                        self._drop_record_file(session, records_file)
                        return
                    if reconciled is None:
                        uncertain = deepcopy(local_meta)
                        uncertain["persistent"] = uncertain["database_uncertain"] = True
                        try:
                            UploadStore._write_meta(self, session, uncertain)
                        except Exception:
                            pass
                        self._cache.pop(session.name, None)
                        self._persisted.pop(session.name, None)
                        raise self.unavailable from None
                try:
                    UploadStore._write_meta(self, session, local_meta)
                except Exception:
                    pass
                self._cache.pop(session.name, None)
                self._persisted.pop(session.name, None)
                raise self.unavailable from None
            self._drop_record_file(session, records_file)
            self._cache[session.name] = deepcopy(meta)
            self._persisted[session.name] = deepcopy(meta)

    def _reconcile_initial_save(self, session: Path, attempted: dict) -> bool | None:
        self._cache.pop(session.name, None)
        self._persisted.pop(session.name, None)
        try:
            authoritative = self._database_meta(session.name, refresh=True)
        except UploadError as exc:
            if exc.code != "upload_not_found":
                return None
            restored = deepcopy(attempted)
            restored.pop("database_uncertain", None)
            restored["persistent"] = False
            UploadStore._write_meta(self, session, restored)
            return False
        expected_files = self._persisted_view(attempted)["files"]
        if (authoritative.get("files") != expected_files
                or authoritative.get("candidate_records") != attempted.get("candidate_records", [])):
            return None
        self._write_marker(session, authoritative)
        self._drop_record_file(session, attempted.get("records_file"))
        return True

    def _maybe_save_session(self, session_id: str) -> bool:
        with _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id)
            meta = self._local_meta(session)
            if meta.get("database_saved"):
                return True
            if meta.get("database_uncertain"):
                reconciled = self._reconcile_initial_save(session, meta)
                if reconciled is None:
                    raise self.unavailable
                if reconciled:
                    return True
                meta = self._local_meta(session)
            if any(item["kind"] == "sheet" for item in meta["files"].values()) \
                    and self._all_files_synthetic(session, meta):
                self._save_session(session, meta)
                return True
            return False

    async def store_stream(self, session_id: str, kind: str, name: str, stream,
            content_length: str | None) -> dict:
        local = self._local_meta(self._session(session_id))
        database_attachment = local.get("database_saved") and kind == "attachment"
        if database_attachment:
            try:
                declared = int(content_length) if content_length is not None else None
            except ValueError:
                raise UploadError(400, "invalid_content_length", "Content-Length không hợp lệ")
            if declared is not None and (declared < 0 or declared > ATTACHMENT_MAX_BYTES):
                raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
            payload = bytearray()
            async for chunk in stream:
                payload.extend(chunk)
                if len(payload) > ATTACHMENT_MAX_BYTES:
                    raise UploadError(413, "upload_too_large", "Tệp tải lên vượt giới hạn")
            opaque = self._session(session_id) / "attachments" / f".{uuid4().hex}.check"
            try:
                opaque.write_bytes(payload)
                if not verify_synthetic_file(opaque, self.root.parent).allowed:
                    raise UploadError(403, "database_synthetic_only",
                        "Chỉ hồ sơ giả lập đã xác minh mới được lưu vào cơ sở dữ liệu")
            finally:
                opaque.unlink(missing_ok=True)
            async def replay():
                yield bytes(payload)
            stream = replay()
            content_length = str(len(payload))
            def store_attachment():
                return asyncio.run(super(DatabaseUploadStore, self).store_stream(
                    session_id, kind, name, stream, content_length))
            result = await asyncio.to_thread(store_attachment)
        else:
            result = await super().store_stream(session_id, kind, name, stream, content_length)
        saved = await asyncio.to_thread(self._maybe_save_session, session_id)
        if kind == "sheet":
            result = {**result, "saved": saved}
        return result

    def save_ai_fit(self, session_id: str, candidate_id: str, fit: dict) -> None:
        with _lock(f"{self.root}/{session_id}"):
            if not self._local_meta(self._session(session_id)).get("database_saved"):
                return super().save_ai_fit(session_id, candidate_id, fit)
            self._save_applicant_value(session_id, candidate_id, "ai_fit", fit)

    def save_ai_result(self, session_id: str, candidate_id: str, result: dict) -> dict:
        with _lock(f"{self.root}/{session_id}"):
            if not self._local_meta(self._session(session_id)).get("database_saved"):
                return super().save_ai_result(session_id, candidate_id, result)
            kept = {key: result[key] for key in self._AI_KEYS if key in result}
            kept["created_at"] = datetime.now(timezone.utc).isoformat()
            self._save_applicant_value(session_id, candidate_id, "ai_result", kept)
            return kept

    _AI_KEYS = ("summary", "evidence", "confidence", "uncertainty", "criteria", "notes", "fit")

    def save_ai_notes(self, session_id: str, candidate_id: str, notes: list[dict]) -> None:
        with _lock(f"{self.root}/{session_id}"):
            if not self._local_meta(self._session(session_id)).get("database_saved"):
                return super().save_ai_notes(session_id, candidate_id, notes)
            self._save_applicant_value(session_id, candidate_id, "ai_notes", {
                "notes": notes, "created_at": datetime.now(timezone.utc).isoformat()})

    def _save_applicant_value(self, session_id: str, candidate_id: str,
            column: str, value: dict) -> None:
        if column not in {"ai_result", "ai_notes", "ai_fit"}:
            raise ValueError
        with _lock(f"{self.root}/{session_id}"):
            try:
                with self.db.transaction() as connection:
                    row = connection.execute(f"UPDATE vta_applicants SET {column} = %s "
                        "WHERE upload_id = %s AND candidate_id = %s RETURNING candidate_id",
                        (json.dumps(value, ensure_ascii=False), session_id, candidate_id)).fetchone()
                if row is None:
                    raise UploadError(404, "candidate_not_found", "Không tìm thấy ứng viên")
                cached = self._cache.get(session_id)
                if cached is not None:
                    cached.setdefault({"ai_result": "ai_results", "ai_notes": "ai_notes",
                        "ai_fit": "ai_fits"}[column], {})[candidate_id] = deepcopy(value)
            except UploadError:
                raise
            except Exception:
                raise self.unavailable from None

    def list_saved(self) -> list[dict]:
        try:
            with self.db.transaction() as connection:
                rows = connection.execute("""SELECT u.upload_id, u.sheet_filename,
                    u.saved_at, count(a.candidate_id) FROM vta_uploads u
                    LEFT JOIN vta_applicants a ON a.upload_id = u.upload_id
                    GROUP BY u.upload_id ORDER BY u.saved_at DESC""").fetchall()
            return [{"session_id": row[0], "display_name": row[1],
                "saved_at": row[2].isoformat(), "applicant_count": row[3]} for row in rows]
        except Exception:
            raise self.unavailable from None

    def list_positions(self) -> list[str]:
        try:
            with self.db.transaction() as connection:
                rows = connection.execute("SELECT record FROM vta_applicants").fetchall()
            saved = {json.loads(row[0]).get("position", "") for row in rows}
            local = set()
            if self.root.is_dir() and not self.root.is_symlink():
                for path in self.root.iterdir():
                    if not valid_id(path.name) or path.is_symlink() or not path.is_dir():
                        continue
                    try:
                        meta = self._local_meta(path)
                        if not meta.get("database_saved"):
                            local.update(item["position"] for item in
                                meta.get("candidate_records", []) if item.get("position"))
                    except (KeyError, TypeError, UploadError):
                        continue
            return sorted((saved | local) - {""})
        except Exception:
            raise self.unavailable from None

    def delete_session(self, session_id: str) -> None:
        if not valid_id(session_id):
            raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
        with self.root_lock, _lock(f"{self.root}/{session_id}"):
            session = self._session(session_id, existing=False)
            try:
                local = self._local_meta(session)
            except UploadError:
                local = None
            if local is not None and not (local.get("database_saved")
                    or local.get("database_uncertain")):
                return super().delete_session(session_id)
            try:
                with self.db.transaction() as connection:
                    deleted = connection.execute("""DELETE FROM vta_uploads
                        WHERE upload_id = %s RETURNING upload_id""", (session_id,)).fetchone()
            except Exception:
                raise self.unavailable from None
            self._cache.pop(session_id, None)
            self._persisted.pop(session_id, None)
            if not session.exists():
                if deleted is None:
                    raise UploadError(404, "upload_not_found", "Không tìm thấy phiên tải lên")
                return
            self._delete(session)

    def sweep_expired(self, *, now: float | None = None) -> None:
        return super().sweep_expired(now=now)

    def purge_all(self) -> None:
        return super().purge_all()


class DatabaseBudget:
    """The local budget policy with counters serialized in PostgreSQL."""

    _lock_id = 2_082_026

    def __init__(self, database: _Database, monthly_token_cap: object, clock):
        self.db = database
        self._policy = _policy(monthly_token_cap)
        self._clock = clock
        try:
            with database.transaction() as connection:
                row = connection.execute("""SELECT audit_key FROM vta_ai_budget_meta
                    WHERE singleton = true""").fetchone()
            self._key = bytes(row[0])
        except Exception:
            self._key = None
        self.ready = self._policy is not None and callable(clock) and self._key is not None

    @property
    def policy(self):
        return self._policy

    def __repr__(self):
        return "DatabaseBudget(redacted)"

    __str__ = __repr__

    def _refusal(self):
        return BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)

    def _lock(self, connection, pipeline) -> None:
        cursor = connection.execute("SELECT pg_advisory_xact_lock(%s)", (self._lock_id,))
        pipeline.sync()
        cursor.fetchone()

    def _start(self, connection) -> tuple[float, object]:
        value = self._clock()
        if type(value) not in (int, float) or not 0 <= value <= self._policy.max_timestamp:
            raise ValueError
        cutoff = value - self._policy.session_ttl_seconds
        cursor = connection.execute("""WITH
            current AS MATERIALIZED (
                SELECT meta.audit_key, meta.last_seen
                FROM vta_ai_budget_meta AS meta
                WHERE meta.singleton = true FOR UPDATE OF meta),
            updated AS (
                UPDATE vta_ai_budget_meta AS meta SET last_seen = %s
                FROM current WHERE meta.singleton = true AND %s >= current.last_seen
                RETURNING current.audit_key),
            stale AS MATERIALIZED (
                SELECT reservations.id, reservations.day, reservations.month,
                    reservations.tokens, reservations.finished
                FROM vta_ai_budget_reservations AS reservations CROSS JOIN updated
                WHERE reservations.created < %s),
            deltas AS (
                SELECT 'd:' || day AS window_key, count(*)::integer AS calls,
                    0::bigint AS tokens FROM stale WHERE finished = false GROUP BY day
                UNION ALL
                SELECT 'm:' || month, count(*)::integer, sum(tokens)::bigint
                FROM stale WHERE finished = false GROUP BY month),
            counters AS (
                UPDATE vta_ai_budget_counters AS stored
                SET calls = stored.calls - deltas.calls,
                    tokens = stored.tokens - deltas.tokens
                FROM deltas WHERE stored.window_key = deltas.window_key),
            reservations AS (
                DELETE FROM vta_ai_budget_reservations
                WHERE id IN (SELECT id FROM stale)),
            candidates AS (
                DELETE FROM vta_ai_budget_candidates WHERE touched < %s
                AND EXISTS (SELECT 1 FROM updated)),
            audit AS (
                DELETE FROM vta_ai_budget_audit WHERE timestamp < %s
                AND EXISTS (SELECT 1 FROM updated))
            SELECT audit_key FROM updated""",
            (value, value, cutoff, cutoff, cutoff))
        return float(value), cursor

    def _audit(self, connection, now, candidate_hash, upload_hash, status, calls,
            tokens, latency, decision, reason="none") -> None:
        if (not audit_values_valid(status, decision, latency, calls, tokens,
                self._policy.audit_statuses, self._policy.audit_decisions,
                self._policy.latency_buckets)
                or reason not in self._policy.refusal_reasons):
            raise ValueError
        connection.execute("""WITH pruned AS (
            DELETE FROM vta_ai_budget_audit WHERE sequence IN
                (SELECT sequence FROM vta_ai_budget_audit ORDER BY sequence DESC
                 OFFSET %s))
            INSERT INTO vta_ai_budget_audit
                (timestamp, candidate_hash, upload_hash, status, call_count, token_count,
                 latency_bucket, guardrail_decision, refusal_reason)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)""",
            (self._policy.audit_max_rows - 1, now, candidate_hash, upload_hash,
                status, calls, tokens, latency, decision, reason))

    def _refuse_after_validation(self, reason: str, candidate_id: object = "",
            upload_id: object = "") -> BudgetResult:
        refusal = self._refusal()
        if not self.ready:
            return refusal
        try:
            with self.db.transaction() as connection:
                with connection.pipeline() as pipeline:
                    self._lock(connection, pipeline)
                    now, state = self._start(connection)
                    pipeline.sync()
                    if state.fetchone() is None:
                        raise ValueError
                    candidate_hash = keyed_identifier(self._key,
                        candidate_id if safe_identifier(candidate_id) else "invalid",
                        self._policy.digest_bytes)
                    upload_hash = keyed_identifier(self._key,
                        upload_id if safe_identifier(upload_id) else "invalid",
                        self._policy.digest_bytes)
                    self._audit(connection, now, candidate_hash, upload_hash, "refused",
                        0, 0, "none", "deny", reason)
        except Exception:
            pass
        return refusal

    def reserve(self, candidate_id: object, upload_id: object,
            token_count: object) -> BudgetResult:
        refusal = self._refusal()
        if not self.ready:
            return refusal
        if (not safe_identifier(candidate_id) or not safe_identifier(upload_id)
                or type(token_count) is not int or token_count <= 0):
            return self._refuse_after_validation("invalid_request", candidate_id, upload_id)
        try:
            with self.db.transaction() as connection:
                with connection.pipeline() as pipeline:
                    self._lock(connection, pipeline)
                    now, state = self._start(connection)
                    candidate_hash = keyed_identifier(
                        self._key, candidate_id, self._policy.digest_bytes)
                    upload_hash = keyed_identifier(
                        self._key, upload_id, self._policy.digest_bytes)
                    instant = datetime.fromtimestamp(now, timezone.utc)
                    day, month = instant.strftime("%Y-%m-%d"), instant.strftime("%Y-%m")
                    cursor = connection.execute("""SELECT
                        (SELECT calls FROM vta_ai_budget_counters WHERE window_key = %s),
                        (SELECT calls FROM vta_ai_budget_counters WHERE window_key = %s),
                        (SELECT tokens FROM vta_ai_budget_counters WHERE window_key = %s),
                        (SELECT calls FROM vta_ai_budget_candidates WHERE candidate_hash = %s),
                        (SELECT last_failure FROM vta_ai_budget_candidates
                            WHERE candidate_hash = %s),
                        (SELECT count(*) FROM vta_ai_budget_reservations
                            WHERE candidate_hash = %s AND finished = false)""",
                        ("d:" + day, "m:" + month, "m:" + month,
                            candidate_hash, candidate_hash, candidate_hash))
                    pipeline.sync()
                    if state.fetchone() is None:
                        raise ValueError
                    (daily, monthly_calls, monthly_tokens, candidate_calls,
                        last_failure, in_flight) = cursor.fetchone()
                    over_cap = (
                        (daily is not None and daily >= self._policy.daily_call_cap)
                        or (monthly_calls is not None
                            and monthly_calls >= self._policy.monthly_call_cap)
                        or (monthly_tokens is not None and monthly_tokens + token_count
                            > self._policy.monthly_token_cap)
                        or token_count > self._policy.monthly_token_cap
                        or (candidate_calls or 0) + in_flight
                            >= self._policy.per_candidate_cap)
                    cooldown = (last_failure is not None
                        and now < last_failure + self._policy.cooldown_seconds)
                    if over_cap or cooldown:
                        self._audit(connection, now, candidate_hash, upload_hash, "refused",
                            0, 0, "none", "deny", "cooldown" if cooldown else "over_cap")
                        return refusal
                    reservation = secrets.token_hex(16)
                    connection.execute("""INSERT INTO vta_ai_budget_counters
                    VALUES (%s, 1, 0) ON CONFLICT (window_key) DO UPDATE
                    SET calls = vta_ai_budget_counters.calls + 1""", ("d:" + day,))
                    connection.execute("""INSERT INTO vta_ai_budget_counters
                    VALUES (%s, 1, %s) ON CONFLICT (window_key) DO UPDATE SET
                    calls = vta_ai_budget_counters.calls + 1,
                    tokens = vta_ai_budget_counters.tokens + EXCLUDED.tokens""",
                    ("m:" + month, token_count))
                    connection.execute("""INSERT INTO vta_ai_budget_reservations
                    (id, candidate_hash, day, month, tokens, created)
                    VALUES (%s, %s, %s, %s, %s, %s)""",
                    (reservation, candidate_hash, day, month, token_count, now))
                    self._audit(connection, now, candidate_hash, upload_hash, "reserved",
                        1, token_count, "none", "allow")
            return BudgetResult(True, reservation, self._policy.refusal)
        except Exception:
            return refusal

    def finish(self, reservation: object, upload_id: object, success: object,
            latency_bucket: object = "none") -> BudgetResult:
        refusal = self._refusal()
        if not self.ready:
            return refusal
        if (not safe_identifier(reservation) or not safe_identifier(upload_id)
                or type(success) is not bool):
            return self._refuse_after_validation("invalid_request", reservation, upload_id)
        if latency_bucket not in self._policy.latency_buckets:
            return self._refuse_after_validation("invalid_latency", reservation, upload_id)
        try:
            with self.db.transaction() as connection:
                with connection.pipeline() as pipeline:
                    self._lock(connection, pipeline)
                    now, state = self._start(connection)
                    cursor = connection.execute("""SELECT candidate_hash, day, month, tokens,
                        finished FROM vta_ai_budget_reservations WHERE id = %s""",
                        (reservation,))
                    pipeline.sync()
                    if state.fetchone() is None:
                        raise ValueError
                    row = cursor.fetchone()
                    upload_hash = keyed_identifier(
                        self._key, upload_id, self._policy.digest_bytes)
                    if row is None:
                        candidate_hash = keyed_identifier(
                            self._key, reservation, self._policy.digest_bytes)
                        self._audit(connection, now, candidate_hash, upload_hash, "refused",
                            0, 0, "none", "deny", "unknown_reservation")
                        return refusal
                    if row[4]:
                        return BudgetResult(True, "", self._policy.refusal)
                    candidate_hash, day, month, tokens, _finished = row
                    if success:
                        connection.execute("""INSERT INTO vta_ai_budget_candidates
                        VALUES (%s, 1, NULL, %s) ON CONFLICT (candidate_hash) DO UPDATE
                        SET calls = vta_ai_budget_candidates.calls + 1,
                            touched = EXCLUDED.touched""", (candidate_hash, now))
                        status, decision = "committed", "allow"
                    else:
                        connection.execute("""UPDATE vta_ai_budget_counters SET calls = calls - 1
                        WHERE window_key = %s""", ("d:" + day,))
                        connection.execute("""UPDATE vta_ai_budget_counters
                        SET calls = calls - 1, tokens = tokens - %s WHERE window_key = %s""",
                        (tokens, "m:" + month))
                        connection.execute("""INSERT INTO vta_ai_budget_candidates
                        VALUES (%s, 0, %s, %s) ON CONFLICT (candidate_hash) DO UPDATE
                        SET last_failure = EXCLUDED.last_failure,
                            touched = EXCLUDED.touched""", (candidate_hash, now, now))
                        status, decision = "released", "deny"
                    connection.execute("""UPDATE vta_ai_budget_reservations SET finished = true
                    WHERE id = %s""", (reservation,))
                    self._audit(connection, now, candidate_hash, upload_hash, status,
                        1 if success else 0, tokens if success else 0,
                        latency_bucket, decision)
            return BudgetResult(True, "", self._policy.refusal)
        except Exception:
            return refusal


class DatabaseStorage(LocalStorage):
    """PostgreSQL-backed durable stores with local attachment files."""

    def __init__(self, settings: Settings, *, ai_budget=None):
        super().__init__(settings, ai_budget=ai_budget if ai_budget is not None else False)
        database = _Database(settings.database_url.get_secret_value())
        self.uploads = DatabaseUploadStore(settings.data_dir, database)
        self.evaluations = DatabaseEvaluations(database, self.data_dir)
        self.rules = DatabaseRules(database, self.data_dir)
        if ai_budget is None:
            self.ai_budget = (DatabaseBudget(database, settings.ai_monthly_token_cap, time.time)
                if settings.ai_enabled and settings.ai_monthly_token_cap is not None else None)
