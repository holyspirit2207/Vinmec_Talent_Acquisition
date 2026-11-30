"""Real PostgreSQL coverage for persistent synthetic uploads (issue #207)."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from queue import Empty, Queue
import asyncio
import hashlib
import hmac
import json
import os
import threading

from fastapi.testclient import TestClient
import pytest

from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX
from app.db import DatabaseStorage, _Database
from app.main import create_app
from app.upload import store as store_module
from app.upload.store import SESSION_IDLE_TTL_SECONDS, UploadError
from tests.test_database import RECORD, _client, _settings, _upload
from tests import test_database as database_tests


@pytest.fixture(scope="module")
def database_url():
    value = os.environ.get("TEST_DATABASE_URL")
    if value:
        return value
    if os.environ.get("REQUIRE_TEST_DATABASE") == "1":
        pytest.fail("TEST_DATABASE_URL is required")
    pytest.skip("TEST_DATABASE_URL is not configured")


@pytest.fixture(autouse=True)
def empty_upload_database(database_url):
    database = _Database(database_url)
    with database.connect() as connection:
        connection.execute("TRUNCATE vta_applicants, vta_uploads")


def _sign(data, payload):
    key = b"s" * 32
    data.mkdir(parents=True, exist_ok=True)
    key_path = data / KEY_FILENAME
    key_path.write_bytes(key)
    key_path.chmod(0o600)
    return payload + MARKER_PREFIX + hmac.new(key, payload, hashlib.sha256).hexdigest().encode() + b"\n"


async def _chunks(payload):
    yield payload


def test_saved_upload_survives_restart_expiry_and_lists_without_applicant_values(tmp_path, database_url):
    data = tmp_path / "data"
    with _client(_settings(data, database_url)) as api:
        session_id = _upload(api, data, signed=True)
        body = api.get("/api/uploads").json()
    assert body["enabled"] is True
    assert body["items"][0]["session_id"] == session_id
    assert body["items"][0]["applicant_count"] == 1
    assert RECORD["full_name"] not in json.dumps(body, ensure_ascii=False)

    restarted = DatabaseStorage(_settings(data, database_url)).uploads
    restarted.sweep_expired(now=10**12)
    _session, meta = restarted.get_session(session_id)
    assert meta["candidate_records"][0]["full_name"] == RECORD["full_name"]
    local = json.loads((data / "uploads" / session_id / "meta.json").read_text())
    assert set(local) == {"accessed_at", "created_at", "database_saved", "persistent", "session_id"}
    assert list((data / "uploads" / session_id).glob("records-*.json")) == []


def test_attachment_ai_notes_fit_and_chat_count_survive_restart(tmp_path, database_url):
    data = tmp_path / "data"
    storage = DatabaseStorage(_settings(data, database_url))
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    payload = _sign(data, b"%PDF-synthetic")
    item = __import__("asyncio").run(storage.uploads.store_stream(
        session_id, "attachment", "cv.pdf", _chunks(payload), str(len(payload))))
    storage.uploads.assign_attachment(session_id, item["file_id"], "UV-00001")
    storage.uploads.save_ai_result(session_id, "UV-00001", {"summary": "Tóm tắt"})
    storage.uploads.save_ai_notes(session_id, "UV-00001", [{"text": "Ghi chú"}])
    storage.uploads.save_ai_fit(session_id, "UV-00001", {"percent": 77})
    assert storage.uploads.claim_ai_question(session_id, 2)

    meta = DatabaseStorage(_settings(data, database_url)).uploads.get_session(
        session_id, touch=False)[1]
    assert len(meta["files"]) == 2
    assert meta["ai_results"]["UV-00001"]["summary"] == "Tóm tắt"
    assert meta["ai_notes"]["UV-00001"]["notes"][0]["text"] == "Ghi chú"
    assert meta["ai_fits"]["UV-00001"]["percent"] == 77
    assert meta["ai_chat_questions"] == 1


def test_later_non_synthetic_attachment_is_refused_and_removed(tmp_path, database_url):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    with pytest.raises(UploadError, match="database_synthetic_only") as caught:
        __import__("asyncio").run(store.store_stream(
            session_id, "attachment", "private-name.pdf", _chunks(b"%PDF-private"), "12"))
    assert caught.value.status == 403
    assert list((data / "uploads" / session_id / "attachments").iterdir()) == []
    with _Database(database_url).connect() as connection:
        raw = repr(connection.execute("SELECT files FROM vta_uploads").fetchall())
    assert "private-name" not in raw


def test_unsigned_sheet_and_prior_unsigned_attachment_never_create_database_rows(tmp_path, database_url):
    data = tmp_path / "data"
    with _client(_settings(data, database_url)) as api:
        unsigned = _upload(api, data, signed=False)
        prior = api.post("/api/uploads", json={}).json()["session_id"]
        assert api.put(f"/api/uploads/{prior}/attachments", params={"name": "local.pdf"},
            content=b"%PDF-local", headers={"content-type": "application/octet-stream"}).status_code == 200
        _upload_result = None
    with _Database(database_url).connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads").fetchone()[0] == 0
    assert (data / "uploads" / unsigned / "meta.json").exists()


def test_database_delete_precedes_files_and_retry_after_local_failure_succeeds(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    folder = data / "uploads" / session_id
    original = store._delete
    monkeypatch.setattr(store, "_delete", lambda _path: (_ for _ in ()).throw(
        UploadError(409, "cleanup_conflict", "x")))
    with pytest.raises(UploadError, match="cleanup_conflict"):
        store.delete_session(session_id)
    assert folder.exists()
    monkeypatch.setattr(store, "_delete", original)
    store.delete_session(session_id)
    assert not folder.exists()


def test_database_delete_failure_preserves_local_files(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    monkeypatch.setattr(store.db, "transaction", lambda: (_ for _ in ()).throw(
        RuntimeError("PRIVATE password=secret")))
    with pytest.raises(UploadError, match="upload_store_unavailable") as caught:
        store.delete_session(session_id)
    assert "PRIVATE" not in repr(caught.value)
    assert (data / "uploads" / session_id).exists()


def test_database_unavailable_has_fixed_error_and_no_local_fallback(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    store.db._connection.close()
    monkeypatch.setattr(store.db, "connect", lambda: (_ for _ in ()).throw(
        RuntimeError("PRIVATE password=secret")))
    with pytest.raises(UploadError, match="^upload_store_unavailable$") as caught:
        store.get_session(session_id)
    assert caught.value.status == 503 and "PRIVATE" not in repr(caught.value)


def test_saved_attachments_write_once_and_reuse_connection(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    store.get_session(session_id, touch=False)
    writes = []
    original = store.db.transaction
    monkeypatch.setattr(store.db, "transaction",
        lambda: (writes.append(1), original())[1])
    monkeypatch.setattr(store.db, "connect", lambda: (_ for _ in ()).throw(
        AssertionError("attachment opened a new connection")))

    for number in range(3):
        payload = _sign(data, f"%PDF-synthetic-{number}".encode())
        asyncio.run(store.store_stream(session_id, "attachment", f"cv-{number}.pdf",
            _chunks(payload), str(len(payload))))
    assert len(writes) == 3


def _inflight(file_id="b" * 32):
    return {"file_id": file_id, "kind": "attachment", "extension": ".pdf",
        "display_name": "uploading.pdf", "candidate_folder": "", "size": 0,
        "reserved_size": 4096, "state": "uploading"}


def test_finished_file_persists_while_another_upload_is_inflight(tmp_path, database_url):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    session, meta = store.get_session(session_id, touch=False)
    ready_id, inflight_id = "c" * 32, "b" * 32
    meta["files"][ready_id] = {"file_id": ready_id, "kind": "attachment",
        "extension": ".pdf", "display_name": "ready.pdf", "candidate_folder": "",
        "size": 20, "state": "ready"}
    meta["files"][inflight_id] = _inflight(inflight_id)
    store._touch(session, meta)

    with store.db.connect() as connection:
        saved = json.loads(connection.execute(
            "SELECT files FROM vta_uploads WHERE upload_id = %s", (session_id,)).fetchone()[0])
    assert ready_id in saved and inflight_id not in saved
    assert inflight_id in store.get_session(session_id, touch=False)[1]["files"]


def test_assignment_and_chat_persist_during_inflight_upload(tmp_path, database_url):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    payload = _sign(data, b"%PDF-synthetic-assignment")
    attachment = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
        _chunks(payload), str(len(payload))))
    session, meta = store.get_session(session_id, touch=False)
    meta["files"]["b" * 32] = _inflight()
    meta["files"][attachment["file_id"]]["candidate_code"] = "UV-00001"
    meta["ai_chat_questions"] = 1
    store._touch(session, meta)

    with store.db.connect() as connection:
        raw_files, count = connection.execute("""SELECT files, ai_chat_questions
            FROM vta_uploads WHERE upload_id = %s""", (session_id,)).fetchone()
    saved = json.loads(raw_files)
    assert saved[attachment["file_id"]]["candidate_code"] == "UV-00001"
    assert "b" * 32 not in saved and count == 1


def test_direct_metadata_write_never_persists_uploading_entries(tmp_path, database_url):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    session, meta = store.get_session(session_id, touch=False)
    meta["files"]["b" * 32] = _inflight()
    meta["ai_chat_questions"] = 1
    store._write_meta(session, meta)
    with store.db.connect() as connection:
        raw_files, count = connection.execute("""SELECT files, ai_chat_questions
            FROM vta_uploads WHERE upload_id = %s""", (session_id,)).fetchone()
    assert "b" * 32 not in json.loads(raw_files) and count == 1


def test_applicants_use_one_executemany_transaction(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    values = {database_tests.NAME: RECORD["full_name"],
        database_tests.SUBMITTED_DATE: RECORD["submitted_date"],
        database_tests.HOSPITAL: RECORD["hospital"], database_tests.BLOCK: RECORD["block"]}
    payload = database_tests._make_xlsx(list(database_tests.FORM_HEADERS),
        [[values.get(header, "") for header in database_tests.FORM_HEADERS] for _ in range(20)])
    payload = _sign(data, payload)
    transactions, batches = [], []
    original_transaction = store.db.transaction
    original_executemany = store.db.driver.Cursor.executemany
    monkeypatch.setattr(store.db, "transaction",
        lambda: (transactions.append(1), original_transaction())[1])
    def observed(cursor, statement, parameters, *args, **kwargs):
        batches.append(list(parameters))
        return original_executemany(cursor, statement, batches[-1], *args, **kwargs)
    monkeypatch.setattr(store.db.driver.Cursor, "executemany", observed)

    session_id = store.create_session()["session_id"]
    result = asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
        _chunks(payload), str(len(payload))))
    assert result == {"kind": "form", "record_count": 20, "saved": True}
    assert len(transactions) == 1
    assert len(batches) == 1 and len(batches[0]) == 20


def test_failed_attachment_write_cleans_everything_and_retry_succeeds(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    store.get_session(session_id, touch=False)
    payload = _sign(data, b"%PDF-synthetic-retry")
    original = store.db.transaction
    failed = False
    @contextmanager
    def fail_once():
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("PRIVATE database failure")
        with original() as connection:
            yield connection
    monkeypatch.setattr(store.db, "transaction", fail_once)
    with pytest.raises(UploadError, match="^upload_store_unavailable$") as caught:
        asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
            _chunks(payload), str(len(payload))))
    assert caught.value.status == 503 and "PRIVATE" not in repr(caught.value)
    assert list((data / "uploads" / session_id / "attachments").iterdir()) == []
    assert len(store.get_session(session_id, touch=False)[1]["files"]) == 1
    with store.db.connect() as connection:
        assert len(json.loads(connection.execute(
            "SELECT files FROM vta_uploads WHERE upload_id = %s", (session_id,)).fetchone()[0])) == 1

    retried = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
        _chunks(payload), str(len(payload))))
    assert retried["state"] == "ready"


def test_persistent_precommit_outage_removes_finalized_attachment(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    before = store.get_session(session_id, touch=False)[1]
    calls = []
    @contextmanager
    def unavailable():
        calls.append(1)
        error = RuntimeError("PRIVATE persistent outage")
        error.commit_attempted = False
        raise error
        yield
    monkeypatch.setattr(store.db, "transaction", unavailable)
    payload = _sign(data, b"%PDF-synthetic-outage")
    with pytest.raises(UploadError, match="^upload_store_unavailable$") as caught:
        asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
            _chunks(payload), str(len(payload))))

    assert caught.value.status == 503 and len(calls) == 2
    assert list((data / "uploads" / session_id / "attachments").iterdir()) == []
    recovered = store.get_session(session_id, touch=False)[1]
    assert recovered["files"] == before["files"]
    with _Database(database_url).connect() as connection:
        saved = json.loads(connection.execute(
            "SELECT files FROM vta_uploads WHERE upload_id = %s", (session_id,)).fetchone()[0])
    assert saved == before["files"]


def test_failed_assignment_and_chat_reload_db_but_keep_inflight_reservation(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    payload = _sign(data, b"%PDF-synthetic-existing")
    attachment = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
        _chunks(payload), str(len(payload))))
    session, meta = store.get_session(session_id, touch=False)
    meta["files"]["b" * 32] = _inflight()
    meta["files"][attachment["file_id"]]["candidate_code"] = "UV-00001"
    meta["ai_chat_questions"] = 1
    original = store.db.transaction
    failed = False
    @contextmanager
    def fail_before_write():
        nonlocal failed
        if not failed:
            failed = True
            raise RuntimeError("PRIVATE precommit")
        with original() as connection:
            yield connection
    monkeypatch.setattr(store.db, "transaction", fail_before_write)
    with pytest.raises(UploadError, match="upload_store_unavailable"):
        store._write_meta(session, meta)

    recovered = store.get_session(session_id, touch=False)[1]
    assert "candidate_code" not in recovered["files"][attachment["file_id"]]
    assert recovered["ai_chat_questions"] == 0
    assert recovered["files"]["b" * 32]["reserved_size"] == 4096


def test_ambiguous_attachment_commit_reconciles_and_keeps_file(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    store.get_session(session_id, touch=False)
    original = store.db.transaction
    lost = False
    @contextmanager
    def commit_then_lose_reply():
        nonlocal lost
        with original() as connection:
            yield connection
        if not lost:
            lost = True
            raise RuntimeError("PRIVATE lost reply")
    monkeypatch.setattr(store.db, "transaction", commit_then_lose_reply)
    payload = _sign(data, b"%PDF-synthetic-ambiguous")
    with pytest.raises(UploadError, match="upload_store_unavailable"):
        asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
            _chunks(payload), str(len(payload))))

    with store.db.connect() as connection:
        saved = json.loads(connection.execute(
            "SELECT files FROM vta_uploads WHERE upload_id = %s", (session_id,)).fetchone()[0])
    attachment = next(item for item in saved.values() if item["kind"] == "attachment")
    assert (data / "uploads" / session_id / "attachments" /
        f"{attachment['file_id']}{attachment['extension']}").is_file()
    assert attachment["file_id"] in store.get_session(session_id, touch=False)[1]["files"]


def _new_signed_sheet(data, database_url):
    template = _upload(_client(_settings(data, database_url)), data, signed=True)
    return next((data / "uploads" / template / "sheet").iterdir()).read_bytes()


def test_initial_save_commit_lost_reply_reconciles_without_duplicate(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    sheet = _new_signed_sheet(data, database_url)
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]
    original = store.db.transaction
    first = True
    @contextmanager
    def commit_then_lose_reply():
        nonlocal first
        with original() as connection:
            yield connection
        if first:
            first = False
            error = RuntimeError("PRIVATE lost reply")
            error.commit_attempted = True
            raise error
    monkeypatch.setattr(store.db, "transaction", commit_then_lose_reply)

    result = asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
        _chunks(sheet), str(len(sheet))))
    assert result["saved"] is True
    assert store.get_session(session_id, touch=False)[1]["database_saved"] is True
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM vta_applicants WHERE upload_id = %s",
            (session_id,)).fetchone() == (1,)


def test_uncertain_initial_save_recovers_without_duplicate(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    sheet = _new_signed_sheet(data, database_url)
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]
    original = store.db.transaction
    calls = 0
    @contextmanager
    def commit_then_reconciliation_outage():
        nonlocal calls
        calls += 1
        if calls == 1:
            with original() as connection:
                yield connection
            error = RuntimeError("PRIVATE lost reply")
            error.commit_attempted = True
            raise error
        if calls == 2:
            raise RuntimeError("PRIVATE reconciliation outage")
        with original() as connection:
            yield connection
    monkeypatch.setattr(store.db, "transaction", commit_then_reconciliation_outage)

    with pytest.raises(UploadError, match="upload_store_unavailable"):
        asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
            _chunks(sheet), str(len(sheet))))
    local = json.loads((data / "uploads" / session_id / "meta.json").read_text())
    assert local["database_uncertain"] is True
    assert store.get_session(session_id, touch=False)[1]["database_saved"] is True
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone() == (1,)
        assert connection.execute("SELECT count(*) FROM vta_applicants WHERE upload_id = %s",
            (session_id,)).fetchone() == (1,)


def test_delete_uncertain_initial_save_removes_database_rows(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    sheet = _new_signed_sheet(data, database_url)
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]
    original = store.db.transaction
    calls = 0
    @contextmanager
    def commit_then_reconciliation_outage():
        nonlocal calls
        calls += 1
        if calls == 1:
            with original() as connection:
                yield connection
            error = RuntimeError("PRIVATE lost reply")
            error.commit_attempted = True
            raise error
        if calls == 2:
            raise RuntimeError("PRIVATE reconciliation outage")
        with original() as connection:
            yield connection
    monkeypatch.setattr(store.db, "transaction", commit_then_reconciliation_outage)
    with pytest.raises(UploadError, match="upload_store_unavailable"):
        asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
            _chunks(sheet), str(len(sheet))))

    store.delete_session(session_id)
    assert not (data / "uploads" / session_id).exists()
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone() == (0,)
        assert connection.execute("SELECT count(*) FROM vta_applicants WHERE upload_id = %s",
            (session_id,)).fetchone() == (0,)


def test_unrelated_http_request_completes_during_slow_upload_database_write(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    storage = DatabaseStorage(_settings(data, database_url))
    store = storage.uploads
    app = create_app(_settings(data, database_url), storage=storage)
    async def local(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    entered, release = threading.Event(), threading.Event()
    original = store._write_meta
    def blocked(session, meta):
        entered.set()
        release.wait()
        return original(session, meta)
    payload = _sign(data, b"%PDF-synthetic-slow")
    with TestClient(local, base_url="http://127.0.0.1:8000") as api:
        session_id = _upload(api, data, signed=True)
        monkeypatch.setattr(store, "_write_meta", blocked)
        with ThreadPoolExecutor(max_workers=2) as pool:
            upload = pool.submit(api.put, f"/api/uploads/{session_id}/attachments",
                params={"name": "cv.pdf"}, content=payload,
                headers={"content-type": "application/octet-stream"})
            assert entered.wait(1)
            health = pool.submit(api.get, "/api/health")
            assert health.result(timeout=1).json() == {"status": "ok"}
            assert not upload.done()
            release.set()
            response = upload.result(timeout=2)
    assert response.status_code == 200 and response.json()["state"] == "ready"


def test_concurrent_per_applicant_ai_writes_lose_nothing(tmp_path, database_url):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(lambda call: call(), (
            lambda: store.save_ai_result(session_id, "UV-00001", {"summary": "A"}),
            lambda: store.save_ai_notes(session_id, "UV-00001", [{"text": "B"}]),
            lambda: store.save_ai_fit(session_id, "UV-00001", {"percent": 80}),
        )))
    meta = store.get_session(session_id, touch=False)[1]
    assert meta["ai_results"]["UV-00001"]["summary"] == "A"
    assert meta["ai_notes"]["UV-00001"]["notes"] == [{"text": "B"}]
    assert meta["ai_fits"]["UV-00001"] == {"percent": 80}


def test_saved_cache_serializes_ai_with_chat_and_file_metadata(
        tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    attachment = _sign(data, b"%PDF-synthetic")
    file = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
        _chunks(attachment), str(len(attachment))))
    store.get_session(session_id, touch=False)  # Warm the cache before both interleavings.

    signals = Queue()
    class ObservedRLock:
        def __init__(self):
            self.lock = threading.RLock()
        def acquire(self, blocking=True, timeout=-1):
            if self.lock.acquire(blocking=False):
                return True
            signals.put("waiting")
            if not blocking:
                return False
            return self.lock.acquire() if timeout == -1 else self.lock.acquire(timeout=timeout)
        def release(self):
            self.lock.release()
        def __enter__(self):
            self.acquire()
            return self
        def __exit__(self, *_args):
            self.release()

    lock_key = f"{store.root}/{session_id}"
    monkeypatch.setitem(store_module._LOCKS, lock_key, ObservedRLock())
    original_marker = store._write_marker
    phase = {}
    def blocking_marker(session, meta):
        phase["entered"].set()
        phase["release"].wait()
        original_marker(session, meta)
    monkeypatch.setattr(store, "_write_marker", blocking_marker)

    def interleave(metadata_write, ai_write):
        while True:
            try: signals.get_nowait()
            except Empty: break
        phase.update(entered=threading.Event(), release=threading.Event())
        with ThreadPoolExecutor(max_workers=2) as pool:
            metadata = pool.submit(metadata_write)
            phase["entered"].wait()
            def save_ai():
                ai_write()
                signals.put("done")
            ai = pool.submit(save_ai)
            observed = signals.get()
            phase["release"].set()
            metadata.result()
            ai.result()
        return observed

    first = interleave(lambda: store.claim_ai_question(session_id, 3),
        lambda: store.save_ai_result(session_id, "UV-00001", {"summary": "A"}))
    second = interleave(
        lambda: store.assign_attachment(session_id, file["file_id"], "UV-00001"),
        lambda: (store.save_ai_notes(session_id, "UV-00001", [{"text": "B"}]),
            store.save_ai_fit(session_id, "UV-00001", {"percent": 80})))

    assert (first, second) == ("waiting", "waiting")
    meta = store.get_session(session_id, touch=False)[1]
    assert meta["ai_chat_questions"] == 1
    assert meta["ai_results"]["UV-00001"]["summary"] == "A"
    assert meta["ai_notes"]["UV-00001"]["notes"] == [{"text": "B"}]
    assert meta["ai_fits"]["UV-00001"] == {"percent": 80}
    assert meta["files"][file["file_id"]]["candidate_code"] == "UV-00001"
    with store.db.connect() as connection:
        upload = connection.execute("""SELECT files, ai_chat_questions FROM vta_uploads
            WHERE upload_id = %s""", (session_id,)).fetchone()
        applicant = connection.execute("""SELECT ai_result, ai_notes, ai_fit
            FROM vta_applicants WHERE upload_id = %s AND candidate_id = %s""",
            (session_id, "UV-00001")).fetchone()
    assert json.loads(upload[0])[file["file_id"]]["candidate_code"] == "UV-00001"
    assert upload[1] == 1
    assert json.loads(applicant[0])["summary"] == "A"
    assert json.loads(applicant[1])["notes"] == [{"text": "B"}]
    assert json.loads(applicant[2]) == {"percent": 80}


def test_unsaved_ai_values_stay_local_without_database_calls(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    session_id = _upload(_client(_settings(data, database_url)), data, signed=False)
    store = DatabaseStorage(_settings(data, database_url)).uploads
    calls = []
    monkeypatch.setattr(store.db, "transaction", lambda: calls.append(1))

    assert store.save_ai_result(session_id, "UV-00001", {"summary": "Local"})["summary"] == "Local"
    store.save_ai_notes(session_id, "UV-00001", [{"text": "Local note"}])
    store.save_ai_fit(session_id, "UV-00001", {"percent": 55})

    meta = store.get_session(session_id, touch=False)[1]
    assert calls == []
    assert meta["ai_results"]["UV-00001"]["summary"] == "Local"
    assert meta["ai_notes"]["UV-00001"]["notes"] == [{"text": "Local note"}]
    assert meta["ai_fits"]["UV-00001"] == {"percent": 55}


def test_inflight_unverified_attachment_never_reaches_database(tmp_path, database_url):
    data = tmp_path / "data"
    api = _client(_settings(data, database_url))
    template = _upload(api, data, signed=True)
    sheet = next((data / "uploads" / template / "sheet").iterdir()).read_bytes()
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]

    async def upload_together():
        started, release = asyncio.Event(), asyncio.Event()
        async def slow_attachment():
            yield b"%PDF-1.4 "
            started.set()
            await release.wait()
            yield b"private"
        attachment = asyncio.create_task(store.store_stream(session_id, "attachment",
            "PRIVATE-NAME.pdf", slow_attachment(), None))
        await started.wait()
        sheet_result = await store.store_stream(session_id, "sheet", "synthetic.xlsx",
            _chunks(sheet), str(len(sheet)))
        release.set()
        await attachment
        return sheet_result

    result = asyncio.run(upload_together())
    assert result["saved"] is False
    with store.db.connect() as connection:
        assert connection.execute("SELECT files FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone() is None


def test_completed_unverified_attachment_before_sheet_keeps_session_local(tmp_path, database_url):
    data = tmp_path / "data"
    api = _client(_settings(data, database_url))
    template = _upload(api, data, signed=True)
    sheet = next((data / "uploads" / template / "sheet").iterdir()).read_bytes()
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]
    asyncio.run(store.store_stream(session_id, "attachment", "PRIVATE-FIRST.pdf",
        _chunks(b"%PDF-private"), None))
    result = asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
        _chunks(sheet), str(len(sheet))))
    assert result["saved"] is False
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone()[0] == 0


@pytest.mark.parametrize("missing", ["folder", "meta"])
def test_delete_saved_row_converges_when_local_state_is_missing(tmp_path, database_url, missing):
    data = tmp_path / "data"
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    folder = data / "uploads" / session_id
    if missing == "folder":
        __import__("shutil").rmtree(folder)
    else:
        (folder / "meta.json").unlink()
    store = DatabaseStorage(_settings(data, database_url)).uploads
    store.delete_session(session_id)
    assert not folder.exists()
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone()[0] == 0


def test_marker_write_failure_compensates_database_insert(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    api = _client(_settings(data, database_url))
    template = _upload(api, data, signed=True)
    sheet = next((data / "uploads" / template / "sheet").iterdir()).read_bytes()
    store = DatabaseStorage(_settings(data, database_url)).uploads
    session_id = store.create_session()["session_id"]
    monkeypatch.setattr(store, "_write_marker", lambda *_args: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(UploadError, match="upload_store_unavailable"):
        asyncio.run(store.store_stream(session_id, "sheet", "synthetic.xlsx",
            _chunks(sheet), str(len(sheet))))
    with store.db.connect() as connection:
        assert connection.execute("SELECT count(*) FROM vta_uploads WHERE upload_id = %s",
            (session_id,)).fetchone()[0] == 0
    assert "records_file" in json.loads(
        (data / "uploads" / session_id / "meta.json").read_text())


def test_lifecycle_and_request_paths_have_bounded_transactions(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    api = _client(_settings(data, database_url))
    session_ids = [_upload(api, data, signed=True) for _ in range(3)]
    calls = []
    original = _Database.transaction
    monkeypatch.setattr(_Database, "transaction",
        lambda database: (calls.append(1), original(database))[1])

    assert api.get(f"/api/uploads/{session_ids[0]}").status_code == 200
    assert len(calls) <= 1
    calls.clear()
    assert api.get("/api/uploads").status_code == 200
    assert len(calls) == 1
    calls.clear()
    assert api.post("/api/uploads", json={}).status_code == 200
    assert calls == []

    store = DatabaseStorage(_settings(data, database_url)).uploads
    calls.clear()
    store.sweep_expired(now=10**12)
    store.purge_all()
    assert calls == []
    assert store.list_positions() == []
    assert len(calls) == 1


def test_saved_read_cache_is_invalidated_by_delete(tmp_path, database_url, monkeypatch):
    data = tmp_path / "data"
    session_id = _upload(_client(_settings(data, database_url)), data, signed=True)
    store = DatabaseStorage(_settings(data, database_url)).uploads
    calls = []
    original = store.db.transaction
    monkeypatch.setattr(store.db, "transaction", lambda: (calls.append(1), original())[1])
    assert store.get_session(session_id, touch=False)[1]["database_saved"] is True
    assert store.get_session(session_id, touch=False)[1]["database_saved"] is True
    assert len(calls) == 1
    store.delete_session(session_id)
    assert len(calls) == 2
    with pytest.raises(UploadError, match="upload_not_found"):
        store.get_session(session_id, touch=False)
