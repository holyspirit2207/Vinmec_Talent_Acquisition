from dataclasses import FrozenInstanceError, fields, is_dataclass
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import sqlite3
from threading import Lock, Thread
from types import MappingProxyType

import pytest

import app.ai.audit as audit
import app.ai.budget as budget
from app.ai.budget import BudgetResult, BudgetStore


class Clock:
    def __init__(self, value=1_800_000_000.0):
        self.value = value
        self.lock = Lock()

    def __call__(self):
        with self.lock:
            return self.value


def store(tmp_path, clock=None, token_cap=100):
    return BudgetStore(tmp_path, token_cap, clock or Clock())


def rows(tmp_path, table):
    connection = sqlite3.connect(tmp_path / budget.STATE_FILENAME)
    try:
        return connection.execute(f"SELECT * FROM {table}").fetchall()
    finally:
        connection.close()


def reserve_and_finish(subject, candidate="synthetic-candidate", upload="synthetic-upload", success=True, tokens=2, latency="fast"):
    reserved = subject.reserve(candidate, upload, tokens)
    assert reserved.ok
    return subject.finish(reserved.reservation, upload, success, latency)


def test_benign_reserve_commit_is_atomic_and_audit_schema_is_allow_list(tmp_path):
    subject = store(tmp_path)
    assert reserve_and_finish(subject).ok
    audit_rows = rows(tmp_path, "audit")
    assert [row[3] for row in audit_rows] == ["reserved", "committed"]
    assert all("synthetic" not in str(row) for row in audit_rows)
    connection = sqlite3.connect(tmp_path / budget.STATE_FILENAME)
    columns = tuple(row[1] for row in connection.execute("PRAGMA table_info(audit)"))
    connection.close()
    assert columns == ("timestamp", "candidate_hash", "upload_hash", "status", "call_count", "token_count", "latency_bucket", "guardrail_decision", "refusal_reason")
    assert "text" not in columns and stat_mode(tmp_path) == 0o600


def stat_mode(tmp_path):
    return os.stat(tmp_path / budget.STATE_FILENAME).st_mode & 0o777


@pytest.mark.parametrize(
    "cap,constant,same_candidate",
    [(3, "DAILY_CALL_CAP", False), (3, "MONTHLY_CALL_CAP", False), (3, "token", False), (3, "PER_CANDIDATE_CAP", True)],
)
def test_concurrent_reservations_never_exceed_any_cap(tmp_path, monkeypatch, cap, constant, same_candidate):
    monkeypatch.setattr(budget, "DAILY_CALL_CAP", 99)
    monkeypatch.setattr(budget, "MONTHLY_CALL_CAP", 99)
    monkeypatch.setattr(budget, "PER_CANDIDATE_CAP", 99)
    if constant != "token":
        monkeypatch.setattr(budget, constant, cap)
    subject = store(tmp_path, token_cap=cap if constant == "token" else 10_000)
    results = []

    def attempt(index):
        candidate = "same-candidate" if same_candidate else f"candidate-{index}"
        results.append(subject.reserve(candidate, f"upload-{index}", 1).ok)

    threads = [Thread(target=attempt, args=(index,)) for index in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sum(results) == cap


def test_monthly_tokens_calls_candidate_limit_and_release_pairing(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "PER_CANDIDATE_CAP", 1)
    subject = store(tmp_path, token_cap=4)
    first = subject.reserve("candidate-a", "upload-a", 4)
    assert first.ok and subject.reserve("candidate-b", "upload-b", 1) == BudgetResult()
    assert subject.finish(first.reservation, "upload-a", False).ok
    failed = subject.reserve("candidate-c", "upload-d", 4)
    assert failed.ok and subject.finish(failed.reservation, "upload-d", False).ok
    assert [row[3] for row in rows(tmp_path, "audit")][-2:] == ["reserved", "released"]
    committed = subject.reserve("candidate-e", "upload-e", 1)
    assert committed.ok and subject.finish(committed.reservation, "upload-e", True, "fast").ok
    assert not subject.reserve("candidate-e", "upload-c", 1).ok


def test_failure_cooldown_rollovers_and_backward_clock_refuse(tmp_path, monkeypatch):
    clock = Clock(datetime(2030, 1, 30, 23, 58, tzinfo=timezone.utc).timestamp())
    monkeypatch.setattr(budget, "FAILURE_COOLDOWN_SECONDS", 10)
    monkeypatch.setattr(budget, "DAILY_CALL_CAP", 2)
    monkeypatch.setattr(budget, "MONTHLY_CALL_CAP", 4)
    subject = store(tmp_path, clock, 100)
    reserved = subject.reserve("candidate", "upload", 1)
    assert reserved.ok and subject.finish(reserved.reservation, "upload", False).ok
    assert not subject.reserve("candidate", "upload", 1).ok
    clock.value += 11
    assert subject.reserve("candidate", "upload", 1).ok
    assert subject.reserve("second", "second-upload", 1).ok
    assert not subject.reserve("daily-full", "daily-full-upload", 1).ok
    clock.value = datetime(2030, 1, 31, tzinfo=timezone.utc).timestamp()
    assert subject.reserve("third", "third-upload", 1).ok
    assert subject.reserve("fourth", "fourth-upload", 1).ok
    assert not subject.reserve("monthly-full", "monthly-full-upload", 1).ok
    clock.value = datetime(2030, 2, 1, tzinfo=timezone.utc).timestamp()
    assert subject.reserve("new-month", "new-month-upload", 1).ok
    clock.value -= 100
    assert not subject.reserve("other", "other-upload", 1).ok


@pytest.mark.parametrize("bad", ["bad\nvalue", "bad\x00value", "bad\u200bvalue", "bad\u202evalue", ""])
def test_control_and_format_identifiers_are_rejected_with_content_free_audit(tmp_path, bad):
    subject = store(tmp_path)
    result = subject.reserve(bad, "synthetic-upload", 1)
    assert result == BudgetResult()
    assert [row[8] for row in rows(tmp_path, "audit")] == ["invalid_request"]
    if bad:
        assert bad not in repr(result) + str(result) + repr(subject)


def test_missing_corrupt_symlink_nonregular_and_permission_fail_closed(tmp_path, monkeypatch):
    missing = BudgetStore(tmp_path / "missing", 10, Clock())
    assert missing.reserve("candidate", "upload", 1).ok
    corrupt_dir = tmp_path / "corrupt"
    corrupt_dir.mkdir()
    (corrupt_dir / budget.STATE_FILENAME).write_bytes(b"truncated sqlite")
    assert not BudgetStore(corrupt_dir, 10, Clock()).reserve("candidate", "upload", 1).ok
    link_dir = tmp_path / "link-dir"
    link_dir.symlink_to(tmp_path, target_is_directory=True)
    assert not BudgetStore(link_dir, 10, Clock()).reserve("candidate", "upload", 1).ok
    regular_dir = tmp_path / "regular-dir"
    regular_dir.mkdir()
    (regular_dir / budget.STATE_FILENAME).mkdir()
    assert not BudgetStore(regular_dir, 10, Clock()).reserve("candidate", "upload", 1).ok
    denied_dir = tmp_path / "denied"
    denied_dir.mkdir()
    real_open = budget.os.open
    monkeypatch.setattr(budget.os, "open", lambda *_args, **_kwargs: (_ for _ in ()).throw(PermissionError()))
    assert not BudgetStore(denied_dir, 10, Clock()).reserve("candidate", "upload", 1).ok
    monkeypatch.setattr(budget.os, "open", real_open)


def test_point_of_use_recheck_and_sqlite_failure_never_raise(tmp_path, monkeypatch):
    subject = store(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(BudgetStore, "_secure_file", lambda *_args: False)
        assert not subject.reserve("candidate", "upload", 1).ok
    second_dir = tmp_path / "second"
    second_dir.mkdir()
    second = store(second_dir)
    monkeypatch.setattr(budget.sqlite3, "connect", lambda *_args, **_kwargs: (_ for _ in ()).throw(sqlite3.OperationalError()))
    assert not second.reserve("candidate", "upload", 1).ok


def test_audit_is_bounded_and_ttl_cleans_sessions(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "AUDIT_MAX_ROWS", 6)
    monkeypatch.setattr(budget, "UPLOAD_SESSION_TTL_SECONDS", 5)
    clock = Clock()
    subject = store(tmp_path, clock, 1000)
    for index in range(5):
        assert reserve_and_finish(subject, f"candidate-{index}", f"upload-{index}").ok
    assert len(rows(tmp_path, "audit")) == 6
    stale = subject.reserve("stale-candidate", "stale-upload", 1)
    assert stale.ok
    clock.value += 6
    assert subject.reserve("fresh-candidate", "fresh-upload", 1).ok
    assert all(row[0] >= clock.value - 5 for row in rows(tmp_path, "audit"))
    assert all(row[0] != stale.reservation for row in rows(tmp_path, "reservations"))


def test_policy_store_and_results_are_frozen_content_free_and_constant_snapshots(tmp_path, monkeypatch, caplog):
    subject = store(tmp_path)
    policy = subject.policy
    result = subject.reserve("candidate", "upload", 1)
    before = tuple(getattr(policy, field.name) for field in fields(policy))
    for module in (budget, audit):
        for name in tuple(vars(module)):
            if name.isupper():
                monkeypatch.setattr(module, name, "rebound")
    assert tuple(getattr(policy, field.name) for field in fields(policy)) == before
    assert subject.finish(result.reservation, "upload", True, "fast").ok
    with pytest.raises((FrozenInstanceError, AttributeError)):
        policy.daily_call_cap = 999
    forbidden = (dict, list, set, MappingProxyType)

    def inspect(value, seen):
        if id(value) in seen or isinstance(value, (str, bytes, int, float, bool, type(None))):
            return
        seen.add(id(value))
        assert not isinstance(value, forbidden)
        if is_dataclass(value):
            if isinstance(value, budget.BudgetPolicy):
                assert all(not is_dataclass(getattr(value, field.name)) for field in fields(value))
            for field in fields(value):
                if not (isinstance(value, BudgetStore) and field.name == "_clock"):
                    inspect(getattr(value, field.name), seen)
        elif isinstance(value, tuple):
            for item in value:
                inspect(item, seen)
        else:
            for name in getattr(type(value), "__slots__", ()):
                inspect(getattr(value, name), seen)

    for value in (subject, policy, result):
        inspect(value, set())
        assert "candidate" not in repr(value) + str(value)
    assert caplog.text == ""


def test_invalid_policy_refuses_closed_without_creating_state(tmp_path):
    for cap in (None, 0, -1, True, "10"):
        subject = BudgetStore(tmp_path, cap, Clock())
        assert not subject.reserve("candidate", "upload", 1).ok
    assert not (tmp_path / budget.STATE_FILENAME).exists()


def digest(path):
    return hashlib.sha256(path.read_bytes()).digest()


@pytest.mark.parametrize("replacement_kind", ["symlink", "inode"])
@pytest.mark.parametrize("boundary", ["open_connect", "transaction_check", "between_calls"])
def test_store_path_replacement_matrix_refuses_unchanged(tmp_path, monkeypatch, replacement_kind, boundary):
    subject = store(tmp_path)
    victim = tmp_path / budget.STATE_FILENAME
    original = tmp_path / "original.sqlite3"
    replacement_dir = tmp_path / "replacement"
    replacement_dir.mkdir(mode=0o700)
    replacement = replacement_dir / budget.STATE_FILENAME
    replacement.write_bytes(b"replacement bytes")
    os.chmod(replacement, 0o600)
    before = digest(replacement)
    original_before = None

    def swap():
        nonlocal original_before
        victim.rename(original)
        original_before = digest(original)
        if replacement_kind == "symlink":
            victim.symlink_to(replacement)
        else:
            replacement.rename(victim)

    if boundary == "open_connect":
        real_connect = budget.sqlite3.connect

        def replace_between_open_and_connect(*args, **kwargs):
            if not original.exists() and str(args[0]).startswith("file:/proc/self/fd/"):
                swap()
            return real_connect(*args, **kwargs)

        monkeypatch.setattr(budget.sqlite3, "connect", replace_between_open_and_connect)
    elif boundary == "transaction_check":
        real_check = BudgetStore._connection_identity_ok
        calls = 0

        def replace_before_transaction_check(self, connection, identity):
            nonlocal calls
            calls += 1
            if calls == 4:
                swap()
            return real_check(self, connection, identity)

        monkeypatch.setattr(BudgetStore, "_connection_identity_ok", replace_before_transaction_check)
    else:
        assert subject.reserve("first-candidate", "first-upload", 1).ok
        swap()

    assert not subject.reserve("candidate", "upload", 1).ok
    assert digest(replacement if replacement_kind == "symlink" else victim) == before
    assert digest(original) == original_before


@pytest.mark.parametrize(
    "statement",
    [
        "PRAGMA ignore_check_constraints=ON; UPDATE counters SET calls=-1",
        "PRAGMA ignore_check_constraints=ON; UPDATE counters SET tokens=9223372036854775807",
        "PRAGMA ignore_check_constraints=ON; UPDATE meta SET last_seen='text'",
        "PRAGMA ignore_check_constraints=ON; UPDATE meta SET audit_key=printf('%032s','plaintext')",
        "PRAGMA ignore_check_constraints=ON; UPDATE audit SET status='unknown'",
        "PRAGMA ignore_check_constraints=ON; UPDATE audit SET candidate_hash=printf('%064s','plaintext')",
        "PRAGMA ignore_check_constraints=ON; UPDATE audit SET upload_hash=printf('%064s','plaintext')",
        "PRAGMA ignore_check_constraints=ON; INSERT INTO candidates VALUES(printf('%064s','plaintext'),0,NULL,1800000000)",
        "PRAGMA ignore_check_constraints=ON; UPDATE reservations SET id=printf('%032s','plaintext')",
        "PRAGMA ignore_check_constraints=ON; UPDATE reservations SET candidate_hash=printf('%064s','plaintext')",
        "PRAGMA ignore_check_constraints=ON; UPDATE reservations SET day='2030-02-30'",
        "PRAGMA ignore_check_constraints=ON; UPDATE reservations SET month='2030-13'",
        "PRAGMA ignore_check_constraints=ON; UPDATE counters SET window='d:203O-01-01' WHERE window LIKE 'd:%'",
        "PRAGMA ignore_check_constraints=ON; UPDATE counters SET window='m:2030-13' WHERE window LIKE 'm:%'",
        "ALTER TABLE counters RENAME TO old_counters; CREATE TABLE counters(window TEXT, calls INTEGER, tokens INTEGER); INSERT INTO counters VALUES ('d:2030-01-01', NULL, 0)",
        "ALTER TABLE reservations RENAME TO old_reservations; CREATE TABLE reservations(id TEXT, candidate_hash TEXT, day TEXT, month TEXT, tokens INTEGER, created REAL); INSERT INTO reservations SELECT id,candidate_hash,day,month,tokens,created FROM old_reservations; INSERT INTO reservations SELECT id,candidate_hash,day,month,tokens,created FROM old_reservations",
        "CREATE TABLE extra(value INTEGER)",
        "CREATE VIEW extra_view AS SELECT * FROM meta",
        "CREATE TRIGGER extra_trigger AFTER UPDATE ON meta BEGIN SELECT 1; END",
        "CREATE INDEX extra_index ON audit(status)",
        "PRAGMA ignore_check_constraints=ON; UPDATE meta SET version=99",
    ],
)
def test_semantically_or_structurally_corrupt_store_is_unchanged(tmp_path, statement):
    subject = store(tmp_path)
    reserved = subject.reserve("candidate", "upload", 1)
    assert reserved.ok
    path = tmp_path / budget.STATE_FILENAME
    connection = sqlite3.connect(path)
    connection.executescript(statement)
    connection.commit()
    connection.close()
    before = digest(path)
    restarted = store(tmp_path)
    assert not restarted.reserve("other", "other-upload", 1).ok
    assert digest(path) == before


@pytest.mark.parametrize("payload", [b"garbage", b"SQLite format 3\x00truncated"])
def test_unreadable_store_bytes_are_unchanged(tmp_path, payload):
    path = tmp_path / budget.STATE_FILENAME
    path.write_bytes(payload)
    os.chmod(path, 0o600)
    before = digest(path)
    assert not store(tmp_path).reserve("candidate", "upload", 1).ok
    assert digest(path) == before


def test_every_post_validation_refusal_has_exactly_one_durable_reason(tmp_path, monkeypatch):
    monkeypatch.setattr(budget, "DAILY_CALL_CAP", 1)
    monkeypatch.setattr(budget, "FAILURE_COOLDOWN_SECONDS", 60)
    subject = store(tmp_path)
    assert not subject.reserve("", "upload", 1).ok
    assert not subject.finish("missing", "upload", True).ok
    first = subject.reserve("candidate", "upload", 1)
    assert first.ok
    assert not subject.finish(first.reservation, "upload", True, "invalid").ok
    assert not subject.reserve("other", "other-upload", 1).ok
    reasons = [row[8] for row in rows(tmp_path, "audit") if row[3] == "refused"]
    assert reasons == ["invalid_request", "unknown_reservation", "invalid_latency", "over_cap"]


def test_cooldown_and_transaction_exception_refusals_survive_rollback(tmp_path, monkeypatch):
    subject = store(tmp_path)
    reserved = subject.reserve("candidate", "upload", 1)
    assert subject.finish(reserved.reservation, "upload", False).ok
    assert not subject.reserve("candidate", "upload-2", 1).ok
    monkeypatch.setattr(budget.secrets, "token_hex", lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError()))
    assert not subject.reserve("other", "upload-3", 1).ok
    assert [row[8] for row in rows(tmp_path, "audit") if row[3] == "refused"][-2:] == ["cooldown", "state_error"]


def test_audit_failure_never_allows_request(tmp_path, monkeypatch):
    subject = store(tmp_path)
    monkeypatch.setattr(BudgetStore, "_audit", lambda *_args, **_kwargs: False)
    assert not subject.reserve("", "upload", 1).ok
    assert not subject.reserve("candidate", "upload", 1).ok
    assert rows(tmp_path, "audit") == []
    assert rows(tmp_path, "reservations") == []


@pytest.mark.parametrize("bad_path", [":memory:", "file:budget.sqlite3", "safe/../unsafe"])
def test_unsafe_store_path_forms_refuse_without_state(tmp_path, bad_path):
    subject = BudgetStore(bad_path, 10, Clock())
    assert not subject.reserve("candidate", "upload", 1).ok
    assert not (tmp_path / budget.STATE_FILENAME).exists()


def test_group_writable_data_dir_is_rejected(tmp_path):
    unsafe = tmp_path / "unsafe"
    unsafe.mkdir(mode=0o770)
    os.chmod(unsafe, 0o770)
    assert not store(unsafe).reserve("candidate", "upload", 1).ok
    assert not (unsafe / budget.STATE_FILENAME).exists()
