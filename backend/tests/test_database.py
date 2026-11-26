"""Real PostgreSQL and fail-closed database storage coverage for issue #206."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import asyncio
import builtins
import hashlib
import hmac
import json
import os
from pathlib import Path
import threading

from fastapi.testclient import TestClient
from pydantic import SecretStr
import pytest

from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX
from app.config import Settings
from app.db import DatabaseConfigurationError, DatabaseStorage, _Database, _checked_url
from app.main import create_app
from app.storage import LocalStorage, build_storage
from app.upload.completeness import CompletenessConfigError
from app.upload.evaluation_store import EvaluationError
from app.upload.rules_store import RulesStore
from tests.test_form_import_real_shapes import _make_xlsx
from app.upload.form_mapping import BLOCK, FORM_HEADERS, HOSPITAL, NAME, SUBMITTED_DATE


SAVED = "Phù hợp, mời phỏng vấn"
RECORD = {"candidate_code": "UV-00001", "full_name": "Ứng viên Giả Lập",
    "submitted_date": "2026-01-02", "position": "Điều phối", "hospital": "Bệnh viện Giả",
    "block": "Hỗ trợ", "department": "Phòng", "experience_years": 1,
    "highest_degree": "", "practising_certificate": None, "consent": True,
    "cv_evaluation": "", "interview_result": "", "experience_summary": ""}
RULES = {"blocks": {"Hỗ trợ": ["cv"]}, "positions": {}, "aliases": {}}


@pytest.fixture(scope="module")
def database_url():
    value = os.environ.get("TEST_DATABASE_URL")
    if value:
        return value
    if os.environ.get("REQUIRE_TEST_DATABASE") == "1":
        pytest.fail("TEST_DATABASE_URL is required")
    pytest.skip("TEST_DATABASE_URL is not configured")


@pytest.fixture(autouse=True)
def empty_database(database_url):
    database = _Database(database_url)
    with database.connect() as connection:
        connection.execute("TRUNCATE vta_applicants, vta_uploads, vta_evaluations, vta_rules")


def _settings(data: Path, url: str) -> Settings:
    return Settings(data_dir=data, ui_real_data_enabled=True,
        database_url=SecretStr(url))


def _rules_bytes(value=RULES):
    return json.dumps(value, ensure_ascii=False).encode()


def _client(settings):
    app = create_app(settings)
    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000")


def _upload(api, data: Path, *, signed: bool):
    values = {NAME: RECORD["full_name"], SUBMITTED_DATE: RECORD["submitted_date"],
        HOSPITAL: RECORD["hospital"], BLOCK: RECORD["block"]}
    payload = _make_xlsx(list(FORM_HEADERS),
        [[values.get(header, "") for header in FORM_HEADERS]])
    if signed:
        key = b"s" * 32
        data.mkdir(parents=True, exist_ok=True)
        key_path = data / KEY_FILENAME
        key_path.write_bytes(key)
        key_path.chmod(0o600)
        payload += MARKER_PREFIX + hmac.new(key, payload, hashlib.sha256).hexdigest().encode() + b"\n"
    session = api.post("/api/uploads", json={}).json()["session_id"]
    response = api.put(f"/api/uploads/{session}/sheet", params={"name": "synthetic.xlsx"},
        content=payload, headers={"content-type": "application/octet-stream"})
    assert response.status_code == 200
    return session


def test_evaluation_and_rules_persist_restart_without_local_value_files(tmp_path, database_url):
    data = tmp_path / "data"
    first = DatabaseStorage(_settings(data, database_url))
    assert first.evaluations.update(RECORD, SAVED) == (SAVED, "saved")
    first.rules.replace(_rules_bytes())

    second = DatabaseStorage(_settings(data, database_url))
    assert second.evaluations.effective(RECORD, second.evaluations.snapshot()) == (SAVED, "saved")
    assert "Hỗ trợ" in second.rules.load()["blocks"]
    assert not (data / "hr-evaluations.json").exists()
    assert not (data / "completeness_rules.json").exists()
    assert second.evaluations.update(RECORD, None) == (None, "sheet")
    assert second.evaluations.effective(RECORD, second.evaluations.snapshot()) == (None, "sheet")


def test_non_synthetic_api_write_is_refused_before_database_mutation(tmp_path, database_url):
    data = tmp_path / "data"
    with _client(_settings(data, database_url)) as api:
        session = _upload(api, data, signed=False)
        response = api.put(f"/api/candidates/UV-00001/evaluation?session_id={session}",
            json={"evaluation": SAVED})
    assert response.status_code == 403
    assert response.json() == {"error": {"code": "database_synthetic_only"}}
    database = _Database(database_url)
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_evaluations").fetchone()[0] == 0
    assert not (data / "hr-evaluations.json").exists()


def test_synthetic_api_write_stores_digest_without_applicant_values(tmp_path, database_url):
    data = tmp_path / "data"
    with _client(_settings(data, database_url)) as api:
        session = _upload(api, data, signed=True)
        response = api.put(f"/api/candidates/UV-00001/evaluation?session_id={session}",
            json={"evaluation": SAVED})
    assert response.status_code == 200
    database = _Database(database_url)
    with database.connect() as connection:
        row = connection.execute("SELECT digest, evaluation FROM vta_evaluations").fetchone()
    assert len(row[0]) == 64 and row[1] == SAVED
    assert all(value not in repr(row) for value in (
        RECORD["full_name"], RECORD["submitted_date"], RECORD["position"], RECORD["hospital"]))


def test_concurrent_evaluation_upserts_for_adjacent_applicants_lose_nothing(tmp_path, database_url):
    store = DatabaseStorage(_settings(tmp_path / "data", database_url)).evaluations
    records = [{**RECORD, "full_name": f"Ứng viên Giả {number}"} for number in range(12)]
    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(lambda record: store.update(record, SAVED), records)) == \
            [(SAVED, "saved")] * len(records)
    snapshot = store.snapshot()
    assert all(store.effective(record, snapshot) == (SAVED, "saved") for record in records)


def test_corrupt_database_rules_match_corrupt_local_semantics(tmp_path, database_url):
    database = _Database(database_url)
    with database.connect() as connection:
        connection.execute("INSERT INTO vta_rules (singleton, content) VALUES (true, %s)",
            ("PRIVATE-CORRUPT",))
    store = DatabaseStorage(_settings(tmp_path / "data", database_url))
    with pytest.raises(CompletenessConfigError, match="completeness_config_invalid"):
        store.rules.load()


def test_database_uses_local_rules_until_database_rules_are_saved(tmp_path, database_url):
    data = tmp_path / "data"
    local = {"blocks": {}, "positions": {"Local only": ["cv"]}, "aliases": {}}
    RulesStore(data).replace(_rules_bytes(local))
    stored = DatabaseStorage(_settings(data, database_url)).rules.load()
    assert "Local only" in stored["positions"]
    database = _Database(database_url)
    with database.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_rules").fetchone()[0] == 0
    database_rules = {"blocks": {}, "positions": {"Database only": ["degree"]}, "aliases": {}}
    storage = DatabaseStorage(_settings(data, database_url))
    storage.rules.replace(_rules_bytes(database_rules))
    assert "Database only" in storage.rules.load()["positions"]
    assert "Local only" not in storage.rules.load()["positions"]


def test_connect_preserves_url_options_without_startup_options(database_url, monkeypatch):
    import psycopg

    calls, statements = [], []
    class Connection:
        closed = False
        def execute(self, statement, _parameters=None):
            statements.append(statement)
            return self
        def commit(self): pass
        def rollback(self): pass
        def close(self): self.closed = True
    def connect(*args, **kwargs):
        calls.append((args, kwargs))
        return Connection()

    monkeypatch.setattr(psycopg, "connect", connect)
    separator = "&" if "?" in database_url else "?"
    configured = database_url + separator + "options=-c%20search_path%3Dpublic"
    _Database(configured)

    assert calls == [((configured,), {"connect_timeout": 10, "prepare_threshold": None,
        "tcp_user_timeout": 10000, "keepalives": 1, "keepalives_idle": 10,
        "keepalives_interval": 5, "keepalives_count": 2})]
    assert "options" not in calls[0][1]
    assert "set_config('statement_timeout', '5000', true)" in statements[0]
    assert "set_config('lock_timeout', '3000', true)" in statements[0]
    assert statements[1].startswith("CREATE TABLE IF NOT EXISTS vta_evaluations")
    assert statements[2].startswith("CREATE TABLE IF NOT EXISTS vta_rules")


def test_real_transaction_timeouts_cover_table_and_operation_sql(database_url):
    database = _Database(database_url)
    with database.transaction() as connection:
        timeouts = connection.execute("""SELECT current_setting('statement_timeout'),
            current_setting('lock_timeout')""").fetchone()
        connection.execute("CREATE TEMP TABLE vta_timeout_probe (value integer)")
        connection.execute("INSERT INTO vta_timeout_probe (value) VALUES (%s)", (1,))
        assert connection.execute(
            "SELECT value FROM vta_timeout_probe").fetchone() == (1,)
    assert timeouts == ("5s", "3s")


def test_database_request_failure_has_fixed_code_and_no_local_fallback(tmp_path, database_url, monkeypatch):
    storage = DatabaseStorage(_settings(tmp_path / "data", database_url))
    storage.evaluations.db._connection.close()
    monkeypatch.setattr(storage.evaluations.db, "connect",
        lambda: (_ for _ in ()).throw(RuntimeError("PRIVATE password=secret")))
    with pytest.raises(EvaluationError, match="^evaluation_store_unavailable$") as caught:
        storage.evaluations.update(RECORD, SAVED)
    assert "PRIVATE" not in repr(caught.value)
    assert not (tmp_path / "data" / "hr-evaluations.json").exists()


def test_reused_connection_recovers_closed_and_failed_transactions(database_url):
    database = _Database(database_url)
    database._connection.close()
    with database.transaction() as connection:
        connection.execute("INSERT INTO vta_evaluations VALUES (%s, %s, now())",
            ("a" * 64, SAVED))
    with pytest.raises(Exception):
        with database.transaction() as connection:
            connection.execute("SELECT missing_column FROM vta_evaluations")
    with database.transaction() as connection:
        assert connection.execute(
            "SELECT count(*) FROM vta_evaluations WHERE digest = %s", ("a" * 64,)).fetchone() == (1,)


def test_transaction_failure_reports_whether_commit_started(database_url, monkeypatch):
    database = _Database(database_url)
    database._connection.close()
    monkeypatch.setattr(database, "connect", lambda: (_ for _ in ()).throw(
        RuntimeError("PRIVATE unavailable")))
    with pytest.raises(Exception) as before_commit:
        with database.transaction():
            pytest.fail("transaction body must not run")
    assert before_commit.value.commit_attempted is False

    database = _Database(database_url)
    original_commit = database._connection.commit
    monkeypatch.setattr(database._connection, "commit", lambda: (_ for _ in ()).throw(
        RuntimeError("PRIVATE lost reply")))
    with pytest.raises(Exception) as during_commit:
        with database.transaction() as connection:
            connection.execute("SELECT 1")
    assert during_commit.value.commit_attempted is True
    monkeypatch.setattr(database._connection, "commit", original_commit)


def test_rules_and_evaluations_cache_successful_reads_and_writes(tmp_path, database_url, monkeypatch):
    storage = DatabaseStorage(_settings(tmp_path / "data", database_url))
    calls = []
    original = storage.evaluations.db.transaction
    monkeypatch.setattr(storage.evaluations.db, "transaction",
        lambda: (calls.append(1), original())[1])

    first_snapshot = storage.evaluations.snapshot()
    storage.rules.load()
    assert len(calls) == 2
    storage.evaluations.snapshot()
    storage.rules.load()
    assert len(calls) == 2
    storage.evaluations.update(RECORD, SAVED)
    storage.rules.replace(_rules_bytes())
    assert storage.evaluations.effective(RECORD, storage.evaluations.snapshot()) == (SAVED, "saved")
    assert "Hỗ trợ" in storage.rules.load()["blocks"]
    assert len(calls) == 4
    assert first_snapshot == (None, {})


def test_rule_cache_invalidates_after_ambiguous_commit(tmp_path, database_url, monkeypatch):
    rules = DatabaseStorage(_settings(tmp_path / "data", database_url)).rules
    assert rules.load()["positions"] == {}
    original = rules.db.transaction
    @contextmanager
    def committed_then_lost():
        with original() as connection:
            yield connection
        raise RuntimeError("PRIVATE lost reply")
    monkeypatch.setattr(rules.db, "transaction", committed_then_lost)
    with pytest.raises(Exception, match="rules_write_failed"):
        rules.replace(_rules_bytes(
            {"blocks": {}, "positions": {"Database only": ["cv"]}, "aliases": {}}))
    monkeypatch.setattr(rules.db, "transaction", original)
    assert "Database only" in rules.load()["positions"]


def test_evaluation_cache_invalidates_after_ambiguous_commit(tmp_path, database_url, monkeypatch):
    evaluations = DatabaseStorage(_settings(tmp_path / "data", database_url)).evaluations
    assert evaluations.effective(RECORD, evaluations.snapshot()) == (None, "sheet")
    original = evaluations.db.transaction
    @contextmanager
    def committed_then_lost():
        with original() as connection:
            yield connection
        raise RuntimeError("PRIVATE lost reply")
    monkeypatch.setattr(evaluations.db, "transaction", committed_then_lost)
    with pytest.raises(EvaluationError, match="evaluation_store_unavailable"):
        evaluations.update(RECORD, SAVED)
    monkeypatch.setattr(evaluations.db, "transaction", original)
    assert evaluations.effective(RECORD, evaluations.snapshot()) == (SAVED, "saved")


def test_rules_api_replace_does_not_block_event_loop():
    from app.web import rules_api

    entered, release = threading.Event(), threading.Event()
    class Rules:
        def replace(self, _body):
            entered.set()
            if not release.wait(1):
                raise AssertionError("event loop blocked")
            return {"blocks": {}, "positions": {}, "aliases": {}}
    class Request:
        method = "PUT"
        client = type("Client", (), {"host": "127.0.0.1"})()
        headers = {"host": "127.0.0.1:8000", "content-type": "application/json"}
        app = type("App", (), {"state": type("State", (), {
            "settings": type("Settings", (), {"demo_mode": False,
                "ui_real_data_enabled": True})(),
            "storage": type("Storage", (), {"rules": Rules()})()})()})()
        async def stream(self):
            yield _rules_bytes()

    async def exercise():
        task = asyncio.create_task(rules_api.put_rules(Request()))
        await asyncio.to_thread(entered.wait)
        heartbeat = asyncio.Event()
        asyncio.get_running_loop().call_soon(heartbeat.set)
        await asyncio.wait_for(heartbeat.wait(), 0.5)
        release.set()
        return await task
    assert asyncio.run(exercise()) == {"rules": {"blocks": {}, "positions": {}, "aliases": {}}}


def test_tls_override_rejection_and_errors_are_secret_safe(tmp_path, monkeypatch):
    import psycopg

    secret = "postgresql://user:PRIVATE@db.example.invalid/app"
    settings = Settings.from_env({"DATABASE_URL": secret})
    assert settings.database_url.get_secret_value() == secret
    assert "PRIVATE" not in repr(settings) and "db.example.invalid" not in repr(settings)
    cases = [secret, secret + "?sslmode=disable", secret + "?sslmode=require&host=127.0.0.1",
        secret + "?sslmode=require&hostaddr=127.0.0.1", secret + "?sslmode=require&service=x",
        "postgresql://u@evil.example,x@127.0.0.1/db?sslmode=require",
        "postgresql://u@evil.example%2C127.0.0.1/db?sslmode=require",
        "postgresql://u@evil.example%40127.0.0.1/db?sslmode=require",
        "postgresql://u@localhost/db?%68ost=127.0.0.1"]
    for value in cases:
        with pytest.raises(DatabaseConfigurationError,
                match="^database_configuration_invalid$") as caught:
            _checked_url(value, psycopg)
        assert "PRIVATE" not in repr(caught.value)

    for valid in ("postgresql://u@localhost/app", "postgresql://u@127.0.0.1/app",
            "postgresql://u@[::1]/app",
            "postgresql://u@db.example.invalid/app?sslmode=require",
            "postgresql://u@db.example.invalid/app?sslmode=verify-full"):
        assert _checked_url(valid, psycopg) == valid

    with pytest.raises(DatabaseConfigurationError,
            match="^database_configuration_invalid$") as caught:
        _checked_url("postgresql://user:PRIVATE@localhost/app?PRIVATE_UNKNOWN=x", psycopg)
    assert "PRIVATE" not in repr(caught.value)

    for variable in ("PGHOSTADDR", "PGSERVICE"):
        monkeypatch.setenv(variable, "synthetic-present")
        with pytest.raises(DatabaseConfigurationError,
                match="^database_configuration_invalid$"):
            _checked_url("postgresql://u@localhost/app", psycopg)
        monkeypatch.delenv(variable)

    original = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *args, **kwargs:
        (_ for _ in ()).throw(ImportError()) if name == "psycopg" else original(name, *args, **kwargs))
    monkeypatch.setenv("PGSERVICE", "synthetic-present")
    with pytest.raises(DatabaseConfigurationError, match="^database_driver_missing$") as caught:
        _Database("not-a-valid-database-url-with-PRIVATE")
    assert "postgresql" not in repr(caught.value)


def test_unreachable_startup_is_fixed_and_local_or_demo_need_no_driver(tmp_path, monkeypatch):
    with pytest.raises(DatabaseConfigurationError, match="^database_unavailable$") as caught:
        _Database("postgresql://127.0.0.1:1/app")
    assert "127.0.0.1" not in repr(caught.value)

    original = builtins.__import__
    monkeypatch.setattr(builtins, "__import__", lambda name, *args, **kwargs:
        (_ for _ in ()).throw(ImportError()) if name == "psycopg" else original(name, *args, **kwargs))
    assert isinstance(build_storage(Settings(data_dir=tmp_path / "local")), LocalStorage)
    demo = Settings(data_dir=tmp_path / "demo", demo_mode=True,
        demo_password="synthetic-password", demo_secret="s" * 32,
        database_url=SecretStr("postgresql://db.example.invalid/ignored"))
    assert isinstance(build_storage(demo), LocalStorage)
