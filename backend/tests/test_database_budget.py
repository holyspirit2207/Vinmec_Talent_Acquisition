"""PostgreSQL AI-budget regression coverage for issue #208."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os
import sqlite3

from pydantic import SecretStr
import pytest

import app.ai.budget as budget_policy
from app.ai.budget import BudgetResult, BudgetStore, STATE_FILENAME
from app.config import Settings
from app.db import DatabaseBudget, DatabaseStorage, _Database


@pytest.fixture(scope="module")
def database_url():
    value = os.environ.get("TEST_DATABASE_URL")
    if value:
        return value
    if os.environ.get("REQUIRE_TEST_DATABASE") == "1":
        pytest.fail("TEST_DATABASE_URL is required")
    pytest.skip("TEST_DATABASE_URL is not configured")


@pytest.fixture(autouse=True)
def empty_budget(database_url):
    database = _Database(database_url)
    with database.connect() as connection:
        connection.execute("""TRUNCATE vta_ai_budget_audit,
            vta_ai_budget_reservations, vta_ai_budget_candidates,
            vta_ai_budget_counters, vta_ai_budget_meta""")
        connection.execute("""INSERT INTO vta_ai_budget_meta
            (singleton, audit_key, last_seen) VALUES (true, %s, 0)""", (b"s" * 32,))


def settings(data, database_url, cap=100):
    return Settings(data_dir=data, database_url=SecretStr(database_url),
        ai_enabled=True, ai_monthly_token_cap=cap)


def test_database_storage_wires_budget_without_local_file(tmp_path, database_url):
    storage = DatabaseStorage(settings(tmp_path, database_url))
    assert isinstance(storage.ai_budget, DatabaseBudget)
    assert storage.ai_budget.policy.monthly_token_cap == 100
    assert not (tmp_path / STATE_FILENAME).exists()


def test_postgres_matches_release_candidate_and_token_refusals(
        tmp_path, database_url, monkeypatch):
    monkeypatch.setattr(budget_policy, "PER_CANDIDATE_CAP", 1)
    subject = DatabaseStorage(settings(tmp_path, database_url, 4)).ai_budget
    first = subject.reserve("candidate-a", "upload-a", 4)
    assert first.ok
    assert subject.reserve("candidate-b", "upload-b", 1) == BudgetResult()
    assert subject.finish(first.reservation, "upload-a", False).ok
    second = subject.reserve("candidate-c", "upload-c", 1)
    assert second.ok and subject.finish(second.reservation, "upload-c", True, "fast").ok
    assert not subject.reserve("candidate-c", "upload-d", 1).ok


@pytest.mark.parametrize("limited", ["daily", "monthly", "candidate", "tokens"])
def test_concurrent_instances_never_exceed_caps(
        tmp_path, database_url, monkeypatch, limited):
    monkeypatch.setattr(budget_policy, "DAILY_CALL_CAP", 3 if limited == "daily" else 99)
    monkeypatch.setattr(budget_policy, "MONTHLY_CALL_CAP", 3 if limited == "monthly" else 99)
    monkeypatch.setattr(budget_policy, "PER_CANDIDATE_CAP", 3 if limited == "candidate" else 99)
    cap = 3 if limited == "tokens" else 1_000
    subjects = [DatabaseStorage(settings(tmp_path / str(index), database_url, cap)).ai_budget
        for index in range(4)]

    def attempt(index):
        candidate = "same-candidate" if limited == "candidate" else f"candidate-{index}"
        return subjects[index].reserve(candidate, f"upload-{index}", 1).ok

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(attempt, range(4)))
    assert sum(results) == 3


def test_counts_and_failure_cooldown_survive_new_instance(
        tmp_path, database_url, monkeypatch):
    now = [2_000_000_000.0]
    monkeypatch.setattr(budget_policy, "FAILURE_COOLDOWN_SECONDS", 10)
    database = _Database(database_url)
    first = DatabaseBudget(database, 100, lambda: now[0])
    reserved = first.reserve("candidate", "upload", 1)
    assert reserved.ok and first.finish(reserved.reservation, "upload", False).ok
    second = DatabaseBudget(_Database(database_url), 100, lambda: now[0])
    assert not second.reserve("candidate", "upload-two", 1).ok
    now[0] += 11
    assert second.reserve("candidate", "upload-three", 1).ok


def test_outage_refuses_without_local_fallback_and_recovers(tmp_path, database_url, monkeypatch):
    subject = DatabaseStorage(settings(tmp_path, database_url)).ai_budget
    original_connect = subject.db.connect
    subject.db._connection.close()
    monkeypatch.setattr(subject.db, "connect",
        lambda: (_ for _ in ()).throw(RuntimeError("synthetic outage")))
    assert subject.reserve("candidate", "upload", 1) == BudgetResult()
    assert not (tmp_path / STATE_FILENAME).exists()
    monkeypatch.setattr(subject.db, "connect", original_connect)
    assert subject.reserve("candidate", "upload", 1).ok


def test_lost_reserve_commit_reply_consumes_allowance_once(
        tmp_path, database_url, monkeypatch):
    monkeypatch.setattr(budget_policy, "DAILY_CALL_CAP", 1)
    subject = DatabaseStorage(settings(tmp_path, database_url)).ai_budget
    original = subject.db.transaction

    @contextmanager
    def committed_then_lost():
        with original() as connection:
            yield connection
        raise RuntimeError("synthetic lost reply")

    monkeypatch.setattr(subject.db, "transaction", committed_then_lost)
    assert not subject.reserve("candidate", "upload", 1).ok
    monkeypatch.setattr(subject.db, "transaction", original)
    assert not subject.reserve("other-candidate", "other-upload", 1).ok


def test_lost_finish_commit_reply_is_idempotent(tmp_path, database_url, monkeypatch):
    subject = DatabaseStorage(settings(tmp_path, database_url)).ai_budget
    reserved = subject.reserve("candidate", "upload", 1)
    original = subject.db.transaction

    @contextmanager
    def committed_then_lost():
        with original() as connection:
            yield connection
        raise RuntimeError("synthetic lost reply")

    monkeypatch.setattr(subject.db, "transaction", committed_then_lost)
    assert not subject.finish(reserved.reservation, "upload", True, "fast").ok
    monkeypatch.setattr(subject.db, "transaction", original)
    assert subject.finish(reserved.reservation, "upload", True, "fast").ok
    with subject.db.transaction() as connection:
        assert connection.execute("""SELECT calls FROM vta_ai_budget_candidates""").fetchone() == (1,)


def test_reserve_and_finish_each_use_at_most_five_network_round_trips(
        tmp_path, database_url, monkeypatch):
    subject = DatabaseStorage(settings(tmp_path, database_url)).ai_budget
    connection_type = type(subject.db._connection)
    original_wait = connection_type.wait
    waits = []

    def counted_wait(connection, generator, interval=0.1, timeout=None):
        name = getattr(getattr(generator, "gi_code", None), "co_name", "unknown")
        if (name not in {"_execute_gen", "_enter_gen"}
                or (name == "_execute_gen" and connection.info.pipeline_status.name == "OFF")):
            waits.append(name)
        return original_wait(connection, generator, interval=interval, timeout=timeout)

    monkeypatch.setattr(connection_type, "wait", counted_wait)
    reserved = subject.reserve("candidate", "upload", 1)
    assert reserved.ok and len(waits) <= 5, waits
    waits.clear()
    assert subject.finish(reserved.reservation, "upload", True, "fast").ok
    assert len(waits) <= 5


def _refusal(subject, case):
    if case == "invalid_request":
        return subject.reserve(None, "upload", 1)
    if case == "invalid_latency":
        return subject.finish("missing", "upload", True, "invalid")
    return subject.finish("missing", "upload", True, "fast")


@pytest.mark.parametrize("reason", [
    "invalid_request", "invalid_latency", "unknown_reservation"])
def test_postgres_refusal_audit_matches_local_store(
        tmp_path, database_url, reason):
    now = lambda: 2_000_000_000.0
    local = BudgetStore(tmp_path / "local", 100, now)
    database = _Database(database_url)
    postgres = DatabaseBudget(database, 100, now)

    assert _refusal(local, reason) == _refusal(postgres, reason) == BudgetResult()
    with sqlite3.connect(tmp_path / "local" / STATE_FILENAME) as connection:
        local_row = connection.execute("""SELECT status, call_count, token_count,
            latency_bucket, guardrail_decision, refusal_reason FROM audit""").fetchone()
    with database.transaction() as connection:
        postgres_row = connection.execute("""SELECT status, call_count, token_count,
            latency_bucket, guardrail_decision, refusal_reason
            FROM vta_ai_budget_audit""").fetchone()
        stored = connection.execute("""SELECT candidate_hash, upload_hash
            FROM vta_ai_budget_audit""").fetchone()
    assert postgres_row == local_row
    assert postgres_row[-1] == reason
    assert all(len(value) == 64 for value in stored)
    assert "missing" not in str(stored) and "upload" not in str(stored)
