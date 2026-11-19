"""Fail-closed atomic local AI budgets and audit storage (AI-EG-07).

The identity checks narrow pathname races; they are not a sandbox. A same-user
writer able to modify the private DATA_DIR remains outside this local boundary.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import os
import hashlib
from pathlib import Path
import secrets
import sqlite3
import stat
from typing import Final

from app.ai.audit import (
    audit_values_valid,
    keyed_identifier,
    safe_identifier,
    snapshot_audit_policy,
)


DAILY_CALL_CAP: Final = 200
MONTHLY_CALL_CAP: Final = 2_000
PER_CANDIDATE_CAP: Final = 3
FAILURE_COOLDOWN_SECONDS: Final = 60
UPLOAD_SESSION_TTL_SECONDS: Final = 3600
AUDIT_MAX_ROWS: Final = 200
MAX_STORE_BYTES: Final = 1_048_576
STATE_FILENAME: Final = "ai-budget.sqlite3"
FILE_MODE: Final = 0o600
REFUSAL: Final = "ai_budget_refused"
SCHEMA_VERSION: Final = 1
KEY_BYTES: Final = 32
MAX_TIMESTAMP: Final = 253_402_300_799
SCHEMA_HASHES: Final = (
    "audit:c49a62f6c865f893680f872d1fc2415794784339b68aafb3ef8a6d84e6b8f0e7",
    "candidates:e969c934c6af7c963970e49bd22f90c7e0a9f01b068ea58ae41c34982841081d",
    "counters:51ee4343c852026bfb6ed9276b7753bf0562a9500bb950ec1600bc83b303fb20",
    "meta:75036e7befc6a0bff8aff2f852b82d5fd17bb642044963bdd280d693e0ce1e01",
    "reservations:b1d6810661cd9e8e0b7379ca37b2244e7c570656a34557a78fada9bc9becd3ee",
)


@dataclass(frozen=True, slots=True, repr=False)
class BudgetPolicy:
    daily_call_cap: int
    monthly_call_cap: int
    monthly_token_cap: int
    per_candidate_cap: int
    cooldown_seconds: int
    session_ttl_seconds: int
    audit_max_rows: int
    max_store_bytes: int
    state_filename: str
    file_mode: int
    refusal: str
    schema_version: int
    key_bytes: int
    max_timestamp: int
    schema_hashes: tuple[str, ...]
    audit_statuses: tuple[str, ...]
    audit_decisions: tuple[str, ...]
    latency_buckets: tuple[str, ...]
    refusal_reasons: tuple[str, ...]
    digest_bytes: int

    def __repr__(self) -> str:
        return "BudgetPolicy(redacted)"

    __str__ = __repr__


@dataclass(frozen=True, slots=True, repr=False)
class BudgetResult:
    ok: bool = False
    reservation: str = ""
    refusal: str = REFUSAL

    def __repr__(self) -> str:
        return "BudgetResult(ok)" if self.ok else "BudgetResult(refused)"

    __str__ = __repr__


Clock = Callable[[], float]


def _policy(monthly_token_cap: object) -> BudgetPolicy | None:
    if type(monthly_token_cap) is not int or monthly_token_cap <= 0:
        return None
    audit = snapshot_audit_policy()
    return BudgetPolicy(
        DAILY_CALL_CAP,
        MONTHLY_CALL_CAP,
        monthly_token_cap,
        PER_CANDIDATE_CAP,
        FAILURE_COOLDOWN_SECONDS,
        UPLOAD_SESSION_TTL_SECONDS,
        AUDIT_MAX_ROWS,
        MAX_STORE_BYTES,
        STATE_FILENAME,
        FILE_MODE,
        REFUSAL,
        SCHEMA_VERSION,
        KEY_BYTES,
        MAX_TIMESTAMP,
        tuple(SCHEMA_HASHES),
        audit.statuses,
        audit.decisions,
        audit.latency_buckets,
        audit.refusal_reasons,
        audit.digest_bytes,
    )


@dataclass(frozen=True, slots=True, repr=False, init=False)
class BudgetStore:
    """A policy snapshot and injected clock around one secured SQLite file."""

    _clock: Clock
    _data_dir: str
    _policy: BudgetPolicy | None
    _ready: bool
    _identity: tuple[int, int] | None

    def __init__(self, data_dir: object, monthly_token_cap: object, clock: object):
        object.__setattr__(self, "_clock", clock)
        object.__setattr__(self, "_data_dir", str(data_dir) if isinstance(data_dir, Path) else data_dir)
        object.__setattr__(self, "_policy", _policy(monthly_token_cap))
        object.__setattr__(self, "_ready", False)
        object.__setattr__(self, "_identity", None)
        if type(self._data_dir) is str and callable(clock) and self._policy is not None:
            object.__setattr__(self, "_ready", self._initialize())

    def __repr__(self) -> str:
        return "BudgetStore(redacted)"

    __str__ = __repr__

    @property
    def policy(self) -> BudgetPolicy | None:
        return self._policy

    @property
    def ready(self) -> bool:
        return self._ready

    def _path(self) -> str:
        return os.path.join(self._data_dir, self._policy.state_filename)

    def _secure_parent(self) -> bool:
        try:
            if not os.path.isabs(os.path.abspath(self._data_dir)):
                return False
            parent = os.lstat(self._data_dir)
            if not stat.S_ISDIR(parent.st_mode) or stat.S_ISLNK(parent.st_mode):
                return False
            if stat.S_IMODE(parent.st_mode) != 0o700:
                return False
            absolute = os.path.abspath(self._data_dir)
            current = os.path.sep
            for part in Path(absolute).parts[1:]:
                current = os.path.join(current, part)
                if stat.S_ISLNK(os.lstat(current).st_mode):
                    return False
            return True
        except (OSError, TypeError, ValueError):
            return False

    def _secure_file(self, create: bool = False, writable: bool = True) -> tuple[int, tuple[int, int]] | None:
        if not self._secure_parent():
            return None
        flags = (os.O_RDWR if writable else os.O_RDONLY) | getattr(os, "O_NOFOLLOW", 0)
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        try:
            descriptor = os.open(self._path(), flags, self._policy.file_mode)
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode):
                os.close(descriptor)
                return None
            if stat.S_IMODE(info.st_mode) != self._policy.file_mode:
                os.close(descriptor)
                return None
            if info.st_size > self._policy.max_store_bytes:
                os.close(descriptor)
                return None
            identity = (info.st_dev, info.st_ino)
            if self._identity is not None and identity != self._identity:
                os.close(descriptor)
                return None
            return descriptor, identity
        except FileExistsError:
            return None
        except OSError:
            return None

    def _identity_ok(self, identity: tuple[int, int]) -> bool:
        try:
            info = os.lstat(self._path())
            return stat.S_ISREG(info.st_mode) and not stat.S_ISLNK(info.st_mode) and (info.st_dev, info.st_ino) == identity
        except OSError:
            return False

    def _connect(self, readonly: bool = False) -> tuple[sqlite3.Connection, int, tuple[int, int]]:
        secured = self._secure_file(writable=not readonly)
        if secured is None:
            raise sqlite3.OperationalError("unsafe store")
        descriptor, identity = secured
        try:
            target = f"file:/proc/self/fd/{descriptor}?mode=ro" if readonly else f"/proc/self/fd/{descriptor}"
            connection = sqlite3.connect(target, timeout=5, isolation_level=None, uri=readonly)
            connection.execute("PRAGMA foreign_keys=ON")
            if not self._connection_identity_ok(connection, identity):
                connection.close()
                raise sqlite3.OperationalError("store identity changed")
            return connection, descriptor, identity
        except Exception:
            os.close(descriptor)
            raise

    def _connection_identity_ok(self, connection: sqlite3.Connection, identity: tuple[int, int]) -> bool:
        if not self._identity_ok(identity):
            return False
        try:
            databases = connection.execute("PRAGMA database_list").fetchall()
            main = [row for row in databases if row[1] == "main"]
            if len(main) != 1 or any(row[1] not in ("main", "temp") for row in databases):
                return False
            info = os.stat(main[0][2])
            return (info.st_dev, info.st_ino) == identity
        except OSError:
            return False

    @staticmethod
    def _close(connection: sqlite3.Connection, descriptor: int) -> None:
        connection.close()
        os.close(descriptor)

    def _initialize(self) -> bool:
        if type(self._data_dir) is not str or not self._data_dir or "\x00" in self._data_dir:
            return False
        if self._data_dir == ":memory:" or self._data_dir.startswith("file:") or ".." in Path(self._data_dir).parts:
            return False
        try:
            os.makedirs(self._data_dir, mode=0o700, exist_ok=True)
            if not self._secure_parent():
                return False
            exists = os.path.lexists(self._path())
            if not exists:
                secured = self._secure_file(True)
                if secured is None:
                    return False
                os.close(secured[0])
            connection, descriptor, identity = self._connect(readonly=exists)
            try:
                if exists:
                    valid = self._validate_store(connection)
                    if valid:
                        object.__setattr__(self, "_identity", identity)
                    return valid
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS meta(version INTEGER NOT NULL CHECK(version = 1), audit_key BLOB NOT NULL CHECK(typeof(audit_key) = 'blob' AND length(audit_key) = 32), last_seen REAL NOT NULL CHECK(typeof(last_seen) IN ('integer','real') AND last_seen BETWEEN 0 AND 253402300799));
                    CREATE TABLE IF NOT EXISTS counters(window TEXT PRIMARY KEY CHECK(typeof(window) = 'text' AND ((window GLOB 'd:[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m-%d', substr(window, 3)) = substr(window, 3), 0)) OR (window GLOB 'm:[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m', substr(window, 3) || '-01') = substr(window, 3), 0)))), calls INTEGER NOT NULL CHECK(typeof(calls) = 'integer' AND calls BETWEEN 0 AND 2147483647), tokens INTEGER NOT NULL CHECK(typeof(tokens) = 'integer' AND tokens BETWEEN 0 AND 2147483647));
                    CREATE TABLE IF NOT EXISTS candidates(candidate_hash TEXT PRIMARY KEY CHECK(typeof(candidate_hash) = 'text' AND length(candidate_hash) = 64 AND candidate_hash NOT GLOB '*[^0-9a-f]*'), calls INTEGER NOT NULL CHECK(typeof(calls) = 'integer' AND calls BETWEEN 0 AND 2147483647), last_failure REAL CHECK(last_failure IS NULL OR (typeof(last_failure) IN ('integer','real') AND last_failure BETWEEN 0 AND 253402300799)), touched REAL NOT NULL CHECK(typeof(touched) IN ('integer','real') AND touched BETWEEN 0 AND 253402300799));
                    CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY CHECK(typeof(id) = 'text' AND length(id) = 32 AND id NOT GLOB '*[^0-9a-f]*'), candidate_hash TEXT NOT NULL CHECK(typeof(candidate_hash) = 'text' AND length(candidate_hash) = 64 AND candidate_hash NOT GLOB '*[^0-9a-f]*'), day TEXT NOT NULL CHECK(day GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m-%d', day) = day, 0)), month TEXT NOT NULL CHECK(month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m', month || '-01') = month, 0)), tokens INTEGER NOT NULL CHECK(typeof(tokens) = 'integer' AND tokens BETWEEN 1 AND 2147483647), created REAL NOT NULL CHECK(typeof(created) IN ('integer','real') AND created BETWEEN 0 AND 253402300799));
                    CREATE TABLE IF NOT EXISTS audit(timestamp REAL NOT NULL CHECK(typeof(timestamp) IN ('integer','real') AND timestamp BETWEEN 0 AND 253402300799), candidate_hash TEXT NOT NULL CHECK(typeof(candidate_hash) = 'text' AND length(candidate_hash) = 64 AND candidate_hash NOT GLOB '*[^0-9a-f]*'), upload_hash TEXT NOT NULL CHECK(typeof(upload_hash) = 'text' AND length(upload_hash) = 64 AND upload_hash NOT GLOB '*[^0-9a-f]*'), status TEXT NOT NULL CHECK(status IN ('reserved','committed','released','refused')), call_count INTEGER NOT NULL CHECK(typeof(call_count) = 'integer' AND call_count BETWEEN 0 AND 1), token_count INTEGER NOT NULL CHECK(typeof(token_count) = 'integer' AND token_count BETWEEN 0 AND 2147483647), latency_bucket TEXT NOT NULL CHECK(latency_bucket IN ('none','fast','medium','slow')), guardrail_decision TEXT NOT NULL CHECK(guardrail_decision IN ('allow','deny')), refusal_reason TEXT NOT NULL CHECK(refusal_reason IN ('none','invalid_request','unknown_reservation','invalid_latency','over_cap','cooldown','state_error','audit_error')));
                    """
                )
                row = connection.execute("SELECT COUNT(*) FROM meta").fetchone()
                if row != (0,):
                    return row == (1,) and self._validate_store(connection)
                connection.execute(
                    "INSERT INTO meta VALUES (?, ?, ?)",
                    (self._policy.schema_version, secrets.token_bytes(self._policy.key_bytes), 0.0),
                )
                valid = self._validate_store(connection)
                if valid:
                    object.__setattr__(self, "_identity", identity)
                return valid
            finally:
                self._close(connection, descriptor)
        except Exception:
            return False

    def _validate_store(self, connection: sqlite3.Connection) -> bool:
        expected = {
            "meta": ("version", "audit_key", "last_seen"),
            "counters": ("window", "calls", "tokens"),
            "candidates": ("candidate_hash", "calls", "last_failure", "touched"),
            "reservations": ("id", "candidate_hash", "day", "month", "tokens", "created"),
            "audit": ("timestamp", "candidate_hash", "upload_hash", "status", "call_count", "token_count", "latency_bucket", "guardrail_decision", "refusal_reason"),
        }
        objects = connection.execute("SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY name").fetchall()
        allowed_auto = {"sqlite_autoindex_counters_1", "sqlite_autoindex_candidates_1", "sqlite_autoindex_reservations_1"}
        if any((kind == "table" and name not in expected) or (kind == "index" and name not in allowed_auto) or kind in ("view", "trigger") for kind, name, _table, _sql in objects):
            return False
        if {name for kind, name, _table, _sql in objects if kind == "table"} != set(expected):
            return False
        schema_hashes = tuple(
            f"{name}:{hashlib.sha256(' '.join(sql.split()).encode()).hexdigest()}"
            for kind, name, _table, sql in objects if kind == "table"
        )
        if schema_hashes != self._policy.schema_hashes:
            return False
        for table, columns in expected.items():
            actual = tuple(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))
            if actual != columns:
                return False
        if connection.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
            return False
        meta = connection.execute("SELECT version, typeof(audit_key), length(audit_key), typeof(last_seen), last_seen FROM meta").fetchall()
        if len(meta) != 1 or meta[0][0:3] != (self._policy.schema_version, "blob", self._policy.key_bytes) or meta[0][3] not in ("integer", "real") or meta[0][4] < 0:
            return False
        return self._rows_valid(connection)

    def _rows_valid(self, connection: sqlite3.Connection) -> bool:
        checks = (
            f"SELECT 1 FROM counters WHERE typeof(window)!='text' OR NOT ((window GLOB 'd:[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m-%d',substr(window,3))=substr(window,3),0)) OR (window GLOB 'm:[0-9][0-9][0-9][0-9]-[0-9][0-9]' AND COALESCE(strftime('%Y-%m',substr(window,3)||'-01')=substr(window,3),0))) OR typeof(calls)!='integer' OR calls<0 OR calls>{max(self._policy.daily_call_cap, self._policy.monthly_call_cap)} OR typeof(tokens)!='integer' OR tokens<0 OR tokens>{self._policy.monthly_token_cap} LIMIT 1",
            f"SELECT 1 FROM candidates WHERE typeof(candidate_hash)!='text' OR length(candidate_hash)!=64 OR candidate_hash GLOB '*[^0-9a-f]*' OR typeof(calls)!='integer' OR calls<0 OR calls>{self._policy.per_candidate_cap} OR (last_failure IS NOT NULL AND (typeof(last_failure) NOT IN ('integer','real') OR last_failure<0 OR last_failure>{self._policy.max_timestamp})) OR typeof(touched) NOT IN ('integer','real') OR touched<0 OR touched>{self._policy.max_timestamp} LIMIT 1",
            f"SELECT 1 FROM reservations WHERE typeof(id)!='text' OR length(id)!=32 OR id GLOB '*[^0-9a-f]*' OR typeof(candidate_hash)!='text' OR length(candidate_hash)!=64 OR candidate_hash GLOB '*[^0-9a-f]*' OR day NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]' OR COALESCE(strftime('%Y-%m-%d',day)=day,0)=0 OR month NOT GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]' OR COALESCE(strftime('%Y-%m',month||'-01')=month,0)=0 OR typeof(tokens)!='integer' OR tokens<=0 OR tokens>{self._policy.monthly_token_cap} OR typeof(created) NOT IN ('integer','real') OR created<0 OR created>{self._policy.max_timestamp} LIMIT 1",
            f"SELECT 1 FROM audit WHERE typeof(timestamp) NOT IN ('integer','real') OR timestamp<0 OR timestamp>{self._policy.max_timestamp} OR typeof(candidate_hash)!='text' OR length(candidate_hash)!=64 OR candidate_hash GLOB '*[^0-9a-f]*' OR typeof(upload_hash)!='text' OR length(upload_hash)!=64 OR upload_hash GLOB '*[^0-9a-f]*' OR status NOT IN ('reserved','committed','released','refused') OR typeof(call_count)!='integer' OR call_count<0 OR call_count>1 OR typeof(token_count)!='integer' OR token_count<0 OR token_count>{self._policy.monthly_token_cap} OR latency_bucket NOT IN ('none','fast','medium','slow') OR guardrail_decision NOT IN ('allow','deny') OR refusal_reason NOT IN ('none','invalid_request','unknown_reservation','invalid_latency','over_cap','cooldown','state_error','audit_error') LIMIT 1",
        )
        return all(connection.execute(query).fetchone() is None for query in checks)

    def _begin(self) -> tuple[sqlite3.Connection, int, tuple[int, int], float] | None:
        if not self._ready:
            return None
        try:
            probe, probe_descriptor, _probe_identity = self._connect(readonly=True)
            try:
                if not self._validate_store(probe):
                    return None
            finally:
                self._close(probe, probe_descriptor)
            connection, descriptor, identity = self._connect()
            if not self._connection_identity_ok(connection, identity) or not self._validate_store(connection):
                self._close(connection, descriptor)
                return None
            connection.execute("BEGIN IMMEDIATE")
            if not self._connection_identity_ok(connection, identity) or not self._validate_store(connection):
                connection.rollback()
                self._close(connection, descriptor)
                return None
            now = self._clock()
            if type(now) not in (int, float) or now < 0:
                connection.rollback()
                self._close(connection, descriptor)
                return None
            last_seen = connection.execute("SELECT last_seen FROM meta").fetchone()[0]
            if now < last_seen:
                connection.rollback()
                self._close(connection, descriptor)
                return None
            connection.execute("UPDATE meta SET last_seen=?", (now,))
            self._cleanup(connection, now)
            return connection, descriptor, identity, float(now)
        except Exception:
            try:
                self._close(connection, descriptor)
            except Exception:
                pass
            return None

    def _cleanup(self, connection: sqlite3.Connection, now: float) -> None:
        cutoff = now - self._policy.session_ttl_seconds
        stale = connection.execute(
            "SELECT day, month, tokens FROM reservations WHERE created < ?", (cutoff,)
        ).fetchall()
        for day, month, tokens in stale:
            connection.execute("UPDATE counters SET calls=calls-1 WHERE window=?", ("d:" + day,))
            connection.execute("UPDATE counters SET calls=calls-1, tokens=tokens-? WHERE window=?", (tokens, "m:" + month))
        connection.execute("DELETE FROM reservations WHERE created < ?", (cutoff,))
        connection.execute("DELETE FROM candidates WHERE touched < ?", (cutoff,))
        connection.execute("DELETE FROM audit WHERE timestamp < ?", (cutoff,))

    def _audit(self, connection: sqlite3.Connection, now: float, candidate_hash: str, upload_hash: str, status: str, calls: int, tokens: int, latency: str, decision: str, reason: str = "none") -> bool:
        if not audit_values_valid(status, decision, latency, calls, tokens, self._policy.audit_statuses, self._policy.audit_decisions, self._policy.latency_buckets) or reason not in self._policy.refusal_reasons:
            return False
        connection.execute("INSERT INTO audit VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (now, candidate_hash, upload_hash, status, calls, tokens, latency, decision, reason))
        connection.execute(
            "DELETE FROM audit WHERE rowid NOT IN (SELECT rowid FROM audit ORDER BY rowid DESC LIMIT ?)",
            (self._policy.audit_max_rows,),
        )
        return True

    def _refuse_after_validation(self, reason: str, candidate_id: object = "", upload_id: object = "") -> BudgetResult:
        refusal = BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)
        try:
            probe, probe_descriptor, _probe_identity = self._connect(readonly=True)
            try:
                if not self._validate_store(probe):
                    return refusal
            finally:
                self._close(probe, probe_descriptor)
            connection, descriptor, identity = self._connect()
            connection.execute("BEGIN IMMEDIATE")
            if not self._connection_identity_ok(connection, identity) or not self._validate_store(connection):
                connection.rollback()
                self._close(connection, descriptor)
                return refusal
        except Exception:
            return refusal
        try:
            last_seen = connection.execute("SELECT last_seen FROM meta").fetchone()[0]
            clock_value = self._clock()
            now = float(clock_value) if type(clock_value) in (int, float) and last_seen <= clock_value <= self._policy.max_timestamp else float(last_seen)
            key = connection.execute("SELECT audit_key FROM meta").fetchone()[0]
            candidate_hash = keyed_identifier(key, candidate_id if safe_identifier(candidate_id) else "invalid", self._policy.digest_bytes)
            upload_hash = keyed_identifier(key, upload_id if safe_identifier(upload_id) else "invalid", self._policy.digest_bytes)
            if not self._audit(connection, now, candidate_hash, upload_hash, "refused", 0, 0, "none", "deny", reason):
                connection.rollback()
                return refusal
            connection.commit()
            return refusal
        except Exception:
            connection.rollback()
            return refusal
        finally:
            self._close(connection, descriptor)

    def reserve(self, candidate_id: object, upload_id: object, token_count: object) -> BudgetResult:
        refusal = BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)
        if not safe_identifier(candidate_id) or not safe_identifier(upload_id) or type(token_count) is not int or token_count <= 0:
            return self._refuse_after_validation("invalid_request", candidate_id, upload_id) if self._ready else refusal
        begun = self._begin()
        if begun is None:
            return self._refuse_after_validation("state_error", candidate_id, upload_id)
        connection, descriptor, _identity, now = begun
        try:
            key = connection.execute("SELECT audit_key FROM meta").fetchone()[0]
            candidate_hash = keyed_identifier(key, candidate_id, self._policy.digest_bytes)
            upload_hash = keyed_identifier(key, upload_id, self._policy.digest_bytes)
            instant = datetime.fromtimestamp(now, timezone.utc)
            day, month = instant.strftime("%Y-%m-%d"), instant.strftime("%Y-%m")
            daily = connection.execute("SELECT calls FROM counters WHERE window=?", ("d:" + day,)).fetchone()
            monthly = connection.execute("SELECT calls, tokens FROM counters WHERE window=?", ("m:" + month,)).fetchone()
            candidate = connection.execute("SELECT calls, last_failure FROM candidates WHERE candidate_hash=?", (candidate_hash,)).fetchone()
            in_flight = connection.execute("SELECT COUNT(*) FROM reservations WHERE candidate_hash=?", (candidate_hash,)).fetchone()[0]
            over_cap = (
                (daily and daily[0] >= self._policy.daily_call_cap)
                or (monthly and monthly[0] >= self._policy.monthly_call_cap)
                or (monthly and monthly[1] + token_count > self._policy.monthly_token_cap)
                or token_count > self._policy.monthly_token_cap
                or (candidate[0] if candidate else 0) + in_flight >= self._policy.per_candidate_cap
            )
            cooldown = candidate and candidate[1] is not None and now < candidate[1] + self._policy.cooldown_seconds
            if over_cap or cooldown:
                if not self._audit(connection, now, candidate_hash, upload_hash, "refused", 0, 0, "none", "deny", "cooldown" if cooldown else "over_cap"):
                    connection.rollback()
                    return refusal
                connection.commit()
                return refusal
            reservation = secrets.token_hex(16)
            connection.execute("INSERT INTO counters VALUES (?, 1, 0) ON CONFLICT(window) DO UPDATE SET calls=calls+1", ("d:" + day,))
            connection.execute("INSERT INTO counters VALUES (?, 1, ?) ON CONFLICT(window) DO UPDATE SET calls=calls+1, tokens=tokens+excluded.tokens", ("m:" + month, token_count))
            connection.execute("INSERT INTO reservations VALUES (?, ?, ?, ?, ?, ?)", (reservation, candidate_hash, day, month, token_count, now))
            if not self._audit(connection, now, candidate_hash, upload_hash, "reserved", 1, token_count, "none", "allow"):
                connection.rollback()
                return refusal
            connection.commit()
            return BudgetResult(True, reservation, self._policy.refusal)
        except Exception:
            connection.rollback()
            return self._refuse_after_validation("state_error", candidate_id, upload_id)
        finally:
            self._close(connection, descriptor)

    def finish(self, reservation: object, upload_id: object, success: object, latency_bucket: object = "none") -> BudgetResult:
        refusal = BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)
        if not safe_identifier(reservation) or not safe_identifier(upload_id) or type(success) is not bool:
            return self._refuse_after_validation("invalid_request", reservation, upload_id) if self._ready else refusal
        if latency_bucket not in self._policy.latency_buckets:
            return self._refuse_after_validation("invalid_latency", reservation, upload_id)
        begun = self._begin()
        if begun is None:
            return self._refuse_after_validation("state_error", reservation, upload_id)
        connection, descriptor, _identity, now = begun
        try:
            row = connection.execute("SELECT candidate_hash, day, month, tokens FROM reservations WHERE id=?", (reservation,)).fetchone()
            if row is None:
                connection.rollback()
                return self._refuse_after_validation("unknown_reservation", reservation, upload_id)
            candidate_hash, day, month, tokens = row
            key = connection.execute("SELECT audit_key FROM meta").fetchone()[0]
            upload_hash = keyed_identifier(key, upload_id, self._policy.digest_bytes)
            if success:
                connection.execute("INSERT INTO candidates VALUES (?, 1, NULL, ?) ON CONFLICT(candidate_hash) DO UPDATE SET calls=calls+1, touched=excluded.touched", (candidate_hash, now))
                status, decision = "committed", "allow"
            else:
                connection.execute("UPDATE counters SET calls=calls-1 WHERE window=?", ("d:" + day,))
                connection.execute("UPDATE counters SET calls=calls-1, tokens=tokens-? WHERE window=?", (tokens, "m:" + month))
                connection.execute("INSERT INTO candidates VALUES (?, 0, ?, ?) ON CONFLICT(candidate_hash) DO UPDATE SET last_failure=excluded.last_failure, touched=excluded.touched", (candidate_hash, now, now))
                status, decision = "released", "deny"
            connection.execute("DELETE FROM reservations WHERE id=?", (reservation,))
            if not self._audit(connection, now, candidate_hash, upload_hash, status, 1 if success else 0, tokens if success else 0, latency_bucket, decision):
                connection.rollback()
                return refusal
            connection.commit()
            return BudgetResult(True, "", self._policy.refusal)
        except Exception:
            connection.rollback()
            return self._refuse_after_validation("state_error", reservation, upload_id)
        finally:
            self._close(connection, descriptor)
