import hashlib
import json
from app.export.storage import AttachmentCache
from tests.export.fakes import attachment, snapshot


def test_cache_verifies_version_and_hash(tmp_path):
    cache, item = AttachmentCache(tmp_path), attachment(1, "r")
    source = tmp_path / "source"; source.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    stored = cache.store("s", "r", item, source, 3, digest)
    assert cache.lookup("s", "r", item)[1:] == (3, digest)
    stored.write_bytes(b"tamper")
    assert cache.lookup("s", "r", item) is None
    assert cache.lookup("s", "r", item.model_copy(update={"version": "2"})) is None


def test_cache_sidecar_filename_is_contained(tmp_path):
    cache, item = AttachmentCache(tmp_path), attachment(1, "r")
    source = tmp_path / "source"; source.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    cache.store("s", "r", item, source, 3, digest)
    sidecar = cache.directory("s", "r", item) / "metadata.json"
    raw = json.loads(sidecar.read_text()); raw["filename"] = str(source.resolve())
    sidecar.write_text(json.dumps(raw))
    assert cache.lookup("s", "r", item) is None


def test_reexport_reuses_verified_cache_and_version_change_redownloads(service_factory):
    service, source = service_factory()
    snap = snapshot(1, (1,))
    service.run(snap)
    assert len(source.calls) == 1
    service.run(snap)
    assert len(source.calls) == 1
    row = snap.rows[0]
    changed_item = row.attachment_listing.attachments[0].model_copy(update={"version": "2"})
    changed_row = row.model_copy(update={"attachment_listing": row.attachment_listing.model_copy(
        update={"attachments": [changed_item]})})
    changed = snap.model_copy(update={"rows": [changed_row, snap.rows[1]]})
    service.run(changed)
    assert len(source.calls) == 2
