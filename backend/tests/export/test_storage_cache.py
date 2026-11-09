import hashlib
from app.export.storage import AttachmentCache
from tests.export.fakes import attachment


def test_cache_verifies_version_and_hash(tmp_path):
    cache, item = AttachmentCache(tmp_path), attachment(1, "r")
    source = tmp_path / "source"; source.write_bytes(b"abc")
    digest = hashlib.sha256(b"abc").hexdigest()
    stored = cache.store("s", "r", item, source, 3, digest)
    assert cache.lookup("s", "r", item)[1:] == (3, digest)
    stored.write_bytes(b"tamper")
    assert cache.lookup("s", "r", item) is None
    assert cache.lookup("s", "r", item.model_copy(update={"version": "2"})) is None
