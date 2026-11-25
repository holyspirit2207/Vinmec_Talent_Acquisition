"""Small, fail-closed PostgreSQL stores for evaluations and rules."""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hmac
import os
from pathlib import Path
import re
from urllib.parse import parse_qsl, urlsplit

from .config import Settings
from .storage import LocalStorage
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
        try:
            with self.transaction() as connection:
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_evaluations (
                    digest char(64) PRIMARY KEY, evaluation text NOT NULL,
                    updated_at timestamptz NOT NULL)""")
                connection.execute("""CREATE TABLE IF NOT EXISTS vta_rules (
                    singleton boolean PRIMARY KEY DEFAULT true CHECK (singleton),
                    content text NOT NULL)""")
        except Exception:
            raise DatabaseConfigurationError("database_unavailable") from None

    def connect(self):
        return self.driver.connect(self.url, connect_timeout=10)

    @contextmanager
    def transaction(self):
        with self.connect() as connection:
            connection.execute("SET LOCAL statement_timeout = 5000")
            connection.execute("SET LOCAL lock_timeout = 3000")
            yield connection

    def __repr__(self):
        return "_Database(<configured>)"


class DatabaseEvaluations:
    database = True
    keyname = "hr-evaluations.key"

    def __init__(self, database: _Database, data_dir: Path):
        self.db, self.data_dir = database, data_dir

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
            return key, entries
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
            key = self._key(create=evaluation is not None)
            if key is None:
                return self.effective(record, (None, {}))
            digest = hmac.digest(key, identity, "sha256").hex()
            with self.db.transaction() as connection:
                if evaluation is None:
                    connection.execute("DELETE FROM vta_evaluations WHERE digest = %s", (digest,))
                    return self.effective(record, (None, {}))
                now = datetime.now(timezone.utc)
                connection.execute("""INSERT INTO vta_evaluations
                    (digest, evaluation, updated_at) VALUES (%s, %s, %s)
                    ON CONFLICT (digest) DO UPDATE SET evaluation = EXCLUDED.evaluation,
                    updated_at = EXCLUDED.updated_at""", (digest, evaluation, now))
            return evaluation, "saved"
        except EvaluationError:
            raise
        except Exception:
            raise EvaluationError("evaluation_store_unavailable") from None


class DatabaseRules:
    def __init__(self, database: _Database, data_dir: Path):
        self.db, self.data_dir = database, data_dir
        self.validator = RulesStore(data_dir)

    def load(self):
        try:
            with self.db.transaction() as connection:
                row = connection.execute(
                    "SELECT content FROM vta_rules WHERE singleton = true").fetchone()
            empty = b'{"blocks":{},"positions":{},"aliases":{}}'
            return load_rules(self.data_dir, empty if row is None else row[0].encode("utf-8"))
        except CompletenessConfigError:
            raise
        except Exception:
            raise CompletenessConfigError() from None

    def replace(self, content: bytes):
        normalized, encoded = self.validator.validate_bytes(content)
        try:
            with self.db.transaction() as connection:
                connection.execute("""INSERT INTO vta_rules (singleton, content)
                    VALUES (true, %s) ON CONFLICT (singleton)
                    DO UPDATE SET content = EXCLUDED.content""", (encoded.decode("utf-8"),))
            return normalized
        except Exception:
            raise RulesStoreError("rules_write_failed") from None


class DatabaseStorage(LocalStorage):
    """Local uploads/budget with only evaluations and rules in PostgreSQL."""

    def __init__(self, settings: Settings, *, ai_budget=None):
        super().__init__(settings, ai_budget=ai_budget)
        database = _Database(settings.database_url.get_secret_value())
        self.evaluations = DatabaseEvaluations(database, self.data_dir)
        self.rules = DatabaseRules(database, self.data_dir)
