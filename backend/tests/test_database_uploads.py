"""Real PostgreSQL coverage for persistent synthetic uploads (issue #207)."""

from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
import json
import os

import pytest

from app.ai.synthetic_gate import KEY_FILENAME, MARKER_PREFIX
from app.db import DatabaseStorage, _Database
from app.upload.store import SESSION_IDLE_TTL_SECONDS, UploadError
from tests.test_database import RECORD, _client, _settings, _upload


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
    monkeypatch.setattr(store.db, "connect", lambda: (_ for _ in ()).throw(
        RuntimeError("PRIVATE password=secret")))
    with pytest.raises(UploadError, match="^upload_store_unavailable$") as caught:
        store.get_session(session_id)
    assert caught.value.status == 503 and "PRIVATE" not in repr(caught.value)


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
