import hashlib
import json
import os
import stat
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.upload.rules_store import MAX_RULES_BYTES, RulesStore, RulesStoreError
from app.upload.store import UploadStore


def payload():
    return {"blocks": {"Hỗ trợ": ["cv"]}, "positions": {"Điều dưỡng": {
        "required": ["cv"], "optional": ["health_certificate"],
        "min_experience_years": 2, "min_education": "college"}},
        "aliases": {"Y tá": "Điều dưỡng"}}


def client(tmp_path):
    data = tmp_path / "data"
    app = create_app(Settings(data_dir=data, ui_real_data_enabled=True))
    async def local(scope, receive, send):
        if scope["type"] == "http": scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(local, base_url="http://127.0.0.1:8000"), data


def digest(path): return hashlib.sha256(path.read_bytes()).hexdigest()


def encoded_payload(): return json.dumps(payload()).encode()


def existing_store(tmp_path):
    data = tmp_path / "data"; store = RulesStore(data)
    store.replace(encoded_payload())
    return store, data / "completeness_rules.json"


def test_put_then_get_effective_rules_and_mode(tmp_path):
    api, data = client(tmp_path)
    response = api.put("/api/rules", json=payload())
    assert response.status_code == 200
    path = data / "completeness_rules.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    body = api.get("/api/rules").json()
    assert body["rules"]["positions"]["Điều dưỡng"]["min_experience_years"] == 2
    assert body["aliases"] == {"y ta": "Điều dưỡng"}


def test_get_returns_positions_seen_in_loaded_data(tmp_path):
    api, data = client(tmp_path)
    store = UploadStore(data); session_id = store.create_session()["session_id"]
    session, meta = store.get_session(session_id, touch=False)
    meta["candidate_records"] = [{"position": "Bác sĩ"}, {"position": "Điều dưỡng"}, {"position": "Bác sĩ"}]
    store._write_meta(session, meta)
    assert api.get("/api/rules").json()["positions"] == ["Bác sĩ", "Điều dưỡng"]


@pytest.mark.parametrize("bad", [
    {},
    {"blocks": {}, "positions": {}, "aliases": {}, "extra": 1},
    {"blocks": {}, "positions": {"X": ["bad"]}, "aliases": {}},
    {"blocks": {}, "positions": {"X": ["cv"]}, "aliases": {"Y": "Z"}},
])
def test_prewrite_validation_failures_leave_existing_bytes_unchanged(tmp_path, bad):
    api, data = client(tmp_path); assert api.put("/api/rules", json=payload()).status_code == 200
    path = data / "completeness_rules.json"; before = digest(path)
    response = api.put("/api/rules", json=bad)
    assert response.status_code == 400 and response.json() == {"error": {"code": "rules_invalid"}}
    assert digest(path) == before


def test_oversize_content_length_refusal_is_content_free_and_unchanged(tmp_path):
    api, data = client(tmp_path); api.put("/api/rules", json=payload())
    path = data / "completeness_rules.json"; before = digest(path)
    response = api.put("/api/rules", content=b"x" * (MAX_RULES_BYTES + 1), headers={"content-type": "application/json"})
    assert response.status_code == 413 and response.json() == {"error": {"code": "rules_too_large"}}
    assert digest(path) == before and b"x" not in response.content


def test_symlink_target_is_refused_without_touching_referent(tmp_path):
    api, data = client(tmp_path); data.mkdir(exist_ok=True)
    referent = tmp_path / "referent"; referent.write_bytes(b"UNCHANGED")
    (data / "completeness_rules.json").symlink_to(referent)
    response = api.put("/api/rules", json=payload())
    assert response.status_code == 409 and response.json() == {"error": {"code": "rules_target_unsafe"}}
    assert referent.read_bytes() == b"UNCHANGED" and (data / "completeness_rules.json").is_symlink()


def test_temp_write_failure_preserves_existing_hash(tmp_path, monkeypatch):
    store, path = existing_store(tmp_path); before = digest(path)
    original = os.fdopen
    class FailedWrite:
        def __init__(self, descriptor, *args, **kwargs):
            self.handle = original(descriptor, *args, **kwargs)
        def __enter__(self): return self
        def __exit__(self, *args): self.handle.close()
        def write(self, _value): raise OSError
    monkeypatch.setattr(os, "fdopen", FailedWrite)
    with pytest.raises(RulesStoreError, match="rules_write_failed"):
        store.replace(encoded_payload())
    assert digest(path) == before


@pytest.mark.parametrize("operation", ["fsync", "fchmod", "mode_check"])
def test_temp_preparation_failure_preserves_existing_hash(tmp_path, monkeypatch, operation):
    store, path = existing_store(tmp_path); before = digest(path)
    if operation == "fsync":
        monkeypatch.setattr(os, "fsync", lambda _fd: (_ for _ in ()).throw(OSError()))
    elif operation == "fchmod":
        monkeypatch.setattr(os, "fchmod", lambda _fd, _mode: (_ for _ in ()).throw(OSError()))
    else:
        monkeypatch.setattr(os, "fstat", lambda _fd: SimpleNamespace(st_mode=0o640))
    with pytest.raises(RulesStoreError, match="rules_write_failed"):
        store.replace(encoded_payload())
    assert digest(path) == before


def test_rename_failure_preserves_existing_hash(tmp_path, monkeypatch):
    store, path = existing_store(tmp_path); before = digest(path)
    monkeypatch.setattr(os, "replace", lambda *args, **kwargs: (_ for _ in ()).throw(OSError()))
    with pytest.raises(RulesStoreError, match="rules_write_failed"):
        store.replace(encoded_payload())
    assert digest(path) == before


def test_directory_sync_failure_after_commit_returns_success(tmp_path, monkeypatch, caplog):
    api, data = client(tmp_path); api.put("/api/rules", json=payload())
    path = data / "completeness_rules.json"; before = digest(path)
    original, calls = os.fsync, 0
    def fail_directory_sync(descriptor):
        nonlocal calls
        calls += 1
        if calls == 2: raise OSError
        return original(descriptor)
    monkeypatch.setattr(os, "fsync", fail_directory_sync)
    changed = payload(); changed["positions"]["Điều dưỡng"]["min_experience_years"] = 3
    response = api.put("/api/rules", json=changed)
    assert response.status_code == 200 and digest(path) != before
    assert "error_code=rules_directory_sync_failed" in caplog.text
    assert "Điều dưỡng" not in caplog.text


def test_replacement_race_never_chmods_or_follows_referent(tmp_path, monkeypatch):
    store, path = existing_store(tmp_path)
    referent = tmp_path / "referent"; referent.write_bytes(b"UNCHANGED")
    original = os.replace
    def replace_then_swap(*args, **kwargs):
        original(*args, **kwargs)
        path.unlink(); path.symlink_to(referent)
    monkeypatch.setattr(os, "replace", replace_then_swap)
    monkeypatch.setattr(os, "chmod", lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("pathname chmod")))
    store.replace(encoded_payload())
    assert path.is_symlink() and referent.read_bytes() == b"UNCHANGED"


@pytest.mark.parametrize(("headers", "code"), [
    ({"host": "evil.invalid:8000"}, "forbidden_host"),
    ({"origin": "https://evil.invalid"}, "forbidden_origin"),
])
def test_loopback_guard_matches_ui_codes(tmp_path, headers, code):
    api, _ = client(tmp_path); response = api.get("/api/rules", headers=headers)
    assert response.status_code == 403 and response.json() == {"error": {"code": code}}


def test_non_loopback_peer_is_rejected(tmp_path):
    app = create_app(Settings(data_dir=tmp_path / "data"))
    response = TestClient(app, base_url="http://127.0.0.1:8000").get("/api/rules")
    assert response.status_code == 403 and response.json() == {"error": {"code": "forbidden_client"}}


def test_put_requires_json_and_does_not_create_file(tmp_path):
    api, data = client(tmp_path); response = api.put("/api/rules", content=b"private")
    assert response.status_code == 415 and response.json() == {"error": {"code": "unsupported_media_type"}}
    assert not (data / "completeness_rules.json").exists() and b"private" not in response.content


def test_media_type_refusal_leaves_existing_bytes_unchanged(tmp_path):
    api, data = client(tmp_path); api.put("/api/rules", json=payload())
    path = data / "completeness_rules.json"; before = digest(path)
    response = api.put("/api/rules", content=b"private")
    assert response.status_code == 415 and digest(path) == before


def test_corrupt_file_get_fails_closed_without_echo(tmp_path):
    api, data = client(tmp_path); data.mkdir(exist_ok=True)
    (data / "completeness_rules.json").write_text("PRIVATE-RULE")
    response = api.get("/api/rules")
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "completeness_config_invalid"}}
    assert b"PRIVATE-RULE" not in response.content
