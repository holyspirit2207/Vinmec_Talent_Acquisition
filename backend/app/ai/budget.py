"""Fail-closed atomic local AI budgets and audit storage (AI-EG-07)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from typing import Final

from app.ai.audit import (
    AuditPolicy,
    audit_values_valid,
    keyed_identifier,
    safe_identifier,
    snapshot_audit_policy,
)


DAILY_CALL_CAP: Final = 20
MONTHLY_CALL_CAP: Final = 200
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
    audit: AuditPolicy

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
        snapshot_audit_policy(),
    )


@dataclass(frozen=True, slots=True, repr=False, init=False)
class BudgetStore:
    """A policy snapshot and injected clock around one secured SQLite file."""

    _clock: Clock
    _data_dir: str
    _policy: BudgetPolicy | None
    _ready: bool

    def __init__(self, data_dir: object, monthly_token_cap: object, clock: object):
        object.__setattr__(self, "_clock", clock)
        object.__setattr__(self, "_data_dir", str(data_dir) if isinstance(data_dir, Path) else data_dir)
        object.__setattr__(self, "_policy", _policy(monthly_token_cap))
        object.__setattr__(self, "_ready", False)
        if type(self._data_dir) is str and callable(clock) and self._policy is not None:
            object.__setattr__(self, "_ready", self._initialize())

    def __repr__(self) -> str:
        return "BudgetStore(redacted)"

    __str__ = __repr__

    @property
    def policy(self) -> BudgetPolicy | None:
        return self._policy

    def _path(self) -> str:
        return os.path.join(self._data_dir, self._policy.state_filename)

    def _secure_parent(self) -> bool:
        try:
            parent = os.lstat(self._data_dir)
            if not stat.S_ISDIR(parent.st_mode) or stat.S_ISLNK(parent.st_mode):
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

    def _secure_file(self, create: bool = False) -> bool:
        if not self._secure_parent():
            return False
        flags = os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
        if create:
            flags |= os.O_CREAT | os.O_EXCL
        try:
            descriptor = os.open(self._path(), flags, self._policy.file_mode)
            info = os.fstat(descriptor)
            os.close(descriptor)
            if not stat.S_ISREG(info.st_mode):
                return False
            if stat.S_IMODE(info.st_mode) != self._policy.file_mode:
                return False
            return info.st_size <= self._policy.max_store_bytes
        except FileExistsError:
            return self._secure_file(False) if create else False
        except OSError:
            return False

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self._path(), timeout=5, isolation_level=None)
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    def _initialize(self) -> bool:
        if not self._secure_file(True):
            return False
        try:
            with self._connect() as connection:
                connection.executescript(
                    """
                    CREATE TABLE IF NOT EXISTS meta(version INTEGER NOT NULL, audit_key BLOB NOT NULL, last_seen REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS counters(window TEXT PRIMARY KEY, calls INTEGER NOT NULL, tokens INTEGER NOT NULL);
                    CREATE TABLE IF NOT EXISTS candidates(candidate_hash TEXT PRIMARY KEY, calls INTEGER NOT NULL, last_failure REAL, touched REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS reservations(id TEXT PRIMARY KEY, candidate_hash TEXT NOT NULL, day TEXT NOT NULL, month TEXT NOT NULL, tokens INTEGER NOT NULL, created REAL NOT NULL);
                    CREATE TABLE IF NOT EXISTS audit(timestamp REAL NOT NULL, candidate_hash TEXT NOT NULL, upload_hash TEXT NOT NULL, status TEXT NOT NULL, call_count INTEGER NOT NULL, token_count INTEGER NOT NULL, latency_bucket TEXT NOT NULL, guardrail_decision TEXT NOT NULL);
                    """
                )
                row = connection.execute("SELECT COUNT(*) FROM meta").fetchone()
                if row != (0,):
                    return row == (1,) and self._validate_schema(connection)
                connection.execute(
                    "INSERT INTO meta VALUES (?, ?, ?)",
                    (self._policy.schema_version, secrets.token_bytes(self._policy.key_bytes), 0.0),
                )
                return self._validate_schema(connection)
        except Exception:
            return False

    def _validate_schema(self, connection: sqlite3.Connection) -> bool:
        expected = {
            "meta": ("version", "audit_key", "last_seen"),
            "counters": ("window", "calls", "tokens"),
            "candidates": ("candidate_hash", "calls", "last_failure", "touched"),
            "reservations": ("id", "candidate_hash", "day", "month", "tokens", "created"),
            "audit": ("timestamp", "candidate_hash", "upload_hash", "status", "call_count", "token_count", "latency_bucket", "guardrail_decision"),
        }
        for table, columns in expected.items():
            actual = tuple(row[1] for row in connection.execute(f"PRAGMA table_info({table})"))
            if actual != columns:
                return False
        row = connection.execute("SELECT version, length(audit_key) FROM meta").fetchone()
        return row == (self._policy.schema_version, self._policy.key_bytes)

    def _begin(self) -> tuple[sqlite3.Connection, float] | None:
        if not self._ready or not self._secure_file():
            return None
        try:
            now = self._clock()
            if type(now) not in (int, float) or now < 0:
                return None
            connection = self._connect()
            connection.execute("BEGIN IMMEDIATE")
            if not self._secure_file() or not self._validate_schema(connection):
                connection.rollback()
                connection.close()
                return None
            last_seen = connection.execute("SELECT last_seen FROM meta").fetchone()[0]
            if now < last_seen:
                connection.rollback()
                connection.close()
                return None
            connection.execute("UPDATE meta SET last_seen=?", (now,))
            self._cleanup(connection, now)
            return connection, float(now)
        except Exception:
            try:
                connection.close()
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

    def _audit(self, connection: sqlite3.Connection, now: float, candidate_hash: str, upload_hash: str, status: str, calls: int, tokens: int, latency: str, decision: str) -> bool:
        if not audit_values_valid(status, decision, latency, calls, tokens, self._policy.audit):
            return False
        connection.execute("INSERT INTO audit VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (now, candidate_hash, upload_hash, status, calls, tokens, latency, decision))
        connection.execute(
            "DELETE FROM audit WHERE rowid NOT IN (SELECT rowid FROM audit ORDER BY rowid DESC LIMIT ?)",
            (self._policy.audit_max_rows,),
        )
        return True

    def reserve(self, candidate_id: object, upload_id: object, token_count: object) -> BudgetResult:
        refusal = BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)
        if not safe_identifier(candidate_id) or not safe_identifier(upload_id) or type(token_count) is not int or token_count <= 0:
            return refusal
        begun = self._begin()
        if begun is None:
            return refusal
        connection, now = begun
        try:
            key = connection.execute("SELECT audit_key FROM meta").fetchone()[0]
            candidate_hash = keyed_identifier(key, candidate_id, self._policy.audit)
            upload_hash = keyed_identifier(key, upload_id, self._policy.audit)
            instant = datetime.fromtimestamp(now, timezone.utc)
            day, month = instant.strftime("%Y-%m-%d"), instant.strftime("%Y-%m")
            daily = connection.execute("SELECT calls FROM counters WHERE window=?", ("d:" + day,)).fetchone()
            monthly = connection.execute("SELECT calls, tokens FROM counters WHERE window=?", ("m:" + month,)).fetchone()
            candidate = connection.execute("SELECT calls, last_failure FROM candidates WHERE candidate_hash=?", (candidate_hash,)).fetchone()
            in_flight = connection.execute("SELECT COUNT(*) FROM reservations WHERE candidate_hash=?", (candidate_hash,)).fetchone()[0]
            denied = (
                (daily and daily[0] >= self._policy.daily_call_cap)
                or (monthly and monthly[0] >= self._policy.monthly_call_cap)
                or (monthly and monthly[1] + token_count > self._policy.monthly_token_cap)
                or token_count > self._policy.monthly_token_cap
                or (candidate[0] if candidate else 0) + in_flight >= self._policy.per_candidate_cap
                or (candidate and candidate[1] is not None and now < candidate[1] + self._policy.cooldown_seconds)
            )
            if denied:
                self._audit(connection, now, candidate_hash, upload_hash, "refused", 0, 0, "none", "deny")
                connection.commit()
                return refusal
            reservation = secrets.token_hex(16)
            connection.execute("INSERT INTO counters VALUES (?, 1, 0) ON CONFLICT(window) DO UPDATE SET calls=calls+1", ("d:" + day,))
            connection.execute("INSERT INTO counters VALUES (?, 1, ?) ON CONFLICT(window) DO UPDATE SET calls=calls+1, tokens=tokens+excluded.tokens", ("m:" + month, token_count))
            connection.execute("INSERT INTO reservations VALUES (?, ?, ?, ?, ?, ?)", (reservation, candidate_hash, day, month, token_count, now))
            self._audit(connection, now, candidate_hash, upload_hash, "reserved", 1, token_count, "none", "allow")
            connection.commit()
            return BudgetResult(True, reservation, self._policy.refusal)
        except Exception:
            connection.rollback()
            return refusal
        finally:
            connection.close()

    def finish(self, reservation: object, upload_id: object, success: object, latency_bucket: object = "none") -> BudgetResult:
        refusal = BudgetResult(False, "", self._policy.refusal if self._policy else REFUSAL)
        if not safe_identifier(reservation) or not safe_identifier(upload_id) or type(success) is not bool:
            return refusal
        begun = self._begin()
        if begun is None:
            return refusal
        connection, now = begun
        try:
            row = connection.execute("SELECT candidate_hash, day, month, tokens FROM reservations WHERE id=?", (reservation,)).fetchone()
            if row is None:
                connection.rollback()
                return refusal
            candidate_hash, day, month, tokens = row
            key = connection.execute("SELECT audit_key FROM meta").fetchone()[0]
            upload_hash = keyed_identifier(key, upload_id, self._policy.audit)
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
            return refusal
        finally:
            connection.close()
