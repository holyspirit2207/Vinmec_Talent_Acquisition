"""PostgreSQL AI-budget regression coverage for issue #208."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import os

from pydantic import SecretStr
import pytest

import app.ai.budget as budget_policy
from app.ai.budget import BudgetResult, STATE_FILENAME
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
        for index in range(8)]

    def attempt(index):
        candidate = "same-candidate" if limited == "candidate" else f"candidate-{index}"
        return subjects[index].reserve(candidate, f"upload-{index}", 1).ok

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))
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
