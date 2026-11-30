import asyncio
import json
from io import BytesIO
import os
from pathlib import Path
import threading

import pytest

from app.upload.store import UploadError, UploadStore
from app.upload import store as store_module


def _records(count):
    return [{"candidate_code": f"UV-{index:05d}", "position": "Nurse"}
        for index in range(count)]


def _session(store, records):
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = records
    store._write_meta(session, meta)
    return session_id


def _pdf_stream(payload=b"%PDF-synthetic"):
    async def chunks():
        yield payload
    return chunks()


def test_attachment_and_reassignment_write_size_is_applicant_count_independent(
        tmp_path, monkeypatch):
    def measure(count):
        store = UploadStore(tmp_path / f"data-{count}")
        session_id = _session(store, _records(count))
        write_sizes = []
        bytes_written = 0
        original = store._write_meta
        original_open = store._open_session_file

        class CountWrites:
            def __init__(self, handle): self.handle = handle
            def __enter__(self): self.handle.__enter__(); return self
            def __exit__(self, *args): return self.handle.__exit__(*args)
            def __getattr__(self, name): return getattr(self.handle, name)
            def write(self, data):
                nonlocal bytes_written
                bytes_written += len(data)
                return self.handle.write(data)

        def measured(session, meta):
            write_sizes.append(len(json.dumps({key: value for key, value in meta.items()
                if key != "candidate_records"}, ensure_ascii=False).encode()))
            return original(session, meta)

        monkeypatch.setattr(store, "_write_meta", measured)
        monkeypatch.setattr(store, "_open_session_file", lambda *args, **kwargs:
            CountWrites(original_open(*args, **kwargs)))
        attachment = asyncio.run(store.store_stream(session_id, "attachment", "cv.pdf",
            _pdf_stream(), "14"))
        store.assign_attachment(session_id, attachment["file_id"], "UV-00001")
        assert len(write_sizes) == 3  # reservation, finalization, reassignment
        assert max(write_sizes) < 2_000
        assert (store.root / session_id / "meta.json").stat().st_size < 2_000
        assert bytes_written < 5_000
        return bytes_written

    small = measure(3)
    large = measure(14_000)
    assert abs(small - large) < 32  # only the decimal length of records_size can vary


def test_records_are_parsed_once_for_fifty_attachments_and_request_mutation_isolated(
        tmp_path, monkeypatch):
    store = UploadStore(tmp_path / "data")
    session_id = _session(store, _records(14_000))
    session = store.root / session_id
    cached = store._read_meta(session)["candidate_records"]
    with pytest.raises(TypeError):
        cached.clear()
    with pytest.raises(TypeError):
        cached[0]["position"] = "mutated"
    meta = store.get_session(session_id, touch=False)[1]
    meta["candidate_records"].clear()
    meta["candidate_records"].append({"candidate_code": "mutation"})
    assert len(store.get_session(session_id, touch=False)[1]["candidate_records"]) == 14_000
    with store_module._RECORD_CACHE_LOCK:
        store_module._RECORD_CACHE.clear()

    original = json.loads
    parses = 0
    def count_records(value, *args, **kwargs):
        nonlocal parses
        if isinstance(value, str) and value.startswith("[{\"candidate_code\":"):
            parses += 1
        return original(value, *args, **kwargs)
    monkeypatch.setattr(json, "loads", count_records)
    for number in range(50):
        item = asyncio.run(store.store_stream(session_id, "attachment", f"cv-{number}.pdf",
            _pdf_stream(), "14"))
        store.assign_attachment(session_id, item["file_id"], "UV-00001")
    assert parses <= 1


def test_previous_inline_session_still_reads_and_rewrites_without_migration(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = _records(2)
    # Previous format has no sidecar pointer and keeps records directly in meta.json.
    path = session / "meta.json"
    path.write_text(json.dumps(meta), encoding="utf-8")
    assert store.get_session(session_id, touch=False)[1]["candidate_records"] == _records(2)
    store.assign_attachment  # The normal reader remains available before any rewrite.


def test_sidecar_is_private_and_removed_with_expired_or_deleted_session(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = _session(store, _records(2))
    session = store.root / session_id
    name = json.loads((session / "meta.json").read_text())["records_file"]
    assert (session / name).stat().st_mode & 0o777 == 0o600
    store.delete_session(session_id)
    assert not session.exists()

    expired = _session(store, _records(2))
    store.sweep_expired(now=10**12)
    assert not (store.root / expired).exists()


def test_missing_or_symlinked_records_sidecar_is_rejected(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = _session(store, _records(1))
    session = store.root / session_id
    metadata = json.loads((session / "meta.json").read_text())
    sidecar = session / metadata["records_file"]
    sidecar.unlink()
    with pytest.raises(UploadError):
        store.get_session(session_id, touch=False)

    store._write_meta(session, {**metadata, "candidate_records": _records(1)})
    metadata = json.loads((session / "meta.json").read_text())
    sidecar = session / metadata["records_file"]
    sidecar.unlink()
    sidecar.symlink_to(Path("/etc/passwd"))
    with pytest.raises(UploadError):
        store.get_session(session_id, touch=False)


def test_failed_records_replacement_keeps_old_pointer_and_removes_new_file(
        tmp_path, monkeypatch):
    store = UploadStore(tmp_path / "data")
    session_id = _session(store, _records(2))
    session, meta = store.get_session(session_id, touch=False)
    original_pointer = meta["records_file"]
    meta["candidate_records"][0]["position"] = "Changed"
    monkeypatch.setattr(store_module.os, "replace",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(OSError("interrupted")))
    with pytest.raises(OSError):
        store._write_meta(session, meta)
    stored = json.loads((session / "meta.json").read_text())
    assert stored["records_file"] == original_pointer
    assert sorted(path.name for path in session.glob("records-*.json")) == [original_pointer]
    assert store.get_session(session_id, touch=False)[1]["candidate_records"][0]["position"] == "Nurse"

def test_concurrent_reassignments_keep_each_attachment(tmp_path):
    store = UploadStore(tmp_path / "data")
    session_id = _session(store, _records(10))
    items = [asyncio.run(store.store_stream(session_id, "attachment", f"old-{number}.pdf",
        _pdf_stream(), "14")) for number in range(10)]
    errors = []
    def upload_and_assign(number):
        try:
            item = asyncio.run(store.store_stream(session_id, "attachment",
                f"new-{number}.pdf", _pdf_stream(), "14"))
            store.assign_attachment(session_id, item["file_id"], f"UV-{number:05d}")
            store.assign_attachment(session_id, items[number]["file_id"], f"UV-{number:05d}")
        except Exception as error:
            errors.append(error)
    threads = [threading.Thread(target=upload_and_assign, args=(number,))
        for number in range(10)]
    for thread in threads: thread.start()
    for thread in threads: thread.join()
    assert errors == []
    _, meta = store.get_session(session_id, touch=False)
    attachments = [item for item in meta["files"].values() if item["kind"] == "attachment"]
    assert len(attachments) == 20
    assert {item.get("candidate_code") for item in attachments} == {
        f"UV-{number:05d}" for number in range(10)}
