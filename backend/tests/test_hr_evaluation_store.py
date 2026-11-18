from datetime import datetime
import json
import stat
from unicodedata import normalize

import pytest

from app.upload import evaluation_store
from app.upload.evaluation_store import EvaluationError, EvaluationStore


APPLICANT = {"full_name": "Ứng viên Mẫu", "submitted_date": "2026-01-02",
    "position": "Bác sĩ", "hospital": "Bệnh viện Mẫu", "candidate_code": "UV-00001",
    "phone": "987654321", "cv_evaluation": "Giá trị gốc"}


def test_private_atomic_store_and_normalized_identity(tmp_path, monkeypatch):
    store = EvaluationStore(tmp_path)
    original_replace = evaluation_store.os.replace
    names = []

    def replace(source, target, *, src_dir_fd, dst_dir_fd):
        assert source.endswith(".tmp") and source != target
        assert stat.S_IMODE((tmp_path / source).stat().st_mode) == 0o600
        names.append(target)
        original_replace(source, target, src_dir_fd=src_dir_fd, dst_dir_fd=dst_dir_fd)

    monkeypatch.setattr(evaluation_store.os, "replace", replace)
    assert store.update(APPLICANT, "  Phu\u0300 hợp\x00  ") == ("Phù hợp", "saved")
    data = tmp_path / store.filename
    key = tmp_path / store.keyname
    assert stat.S_IMODE(data.stat().st_mode) == stat.S_IMODE(key.stat().st_mode) == 0o600
    initial_key_inode = key.stat().st_ino
    assert key.stat().st_size == 32
    raw = data.read_bytes()
    for field in APPLICANT.values():
        assert field.encode() not in raw
    (digest, entry), = json.loads(raw).items()
    assert len(bytes.fromhex(digest)) == 32
    assert set(entry) == {"evaluation", "updated_at"}
    assert datetime.fromisoformat(entry["updated_at"]).utcoffset().total_seconds() == 0

    normalized = {**APPLICANT, "full_name": normalize("NFD", "  ỨNG  VIÊN MẪU "),
        "candidate_code": "UV-00002"}
    assert store.effective(normalized, store.snapshot()) == ("Phù hợp", "saved")
    assert store.effective({**APPLICANT, "position": "Điều dưỡng"}, store.snapshot()) == ("Giá trị gốc", "sheet")
    long = "a" * 59 + " "
    assert store.update(normalized, long + "x") == (long, "saved")
    assert store.effective(APPLICANT, store.snapshot()) == (long, "saved")
    assert key.stat().st_ino == initial_key_inode
    assert store.update(normalized, None) == ("Giá trị gốc", "sheet")
    assert json.loads(data.read_bytes()) == {}
    assert names == [store.keyname, store.filename, store.filename, store.filename]
    assert sorted(p.name for p in tmp_path.iterdir()) == sorted([store.keyname, store.filename])


@pytest.mark.parametrize("field", ["full_name", "submitted_date"])
def test_missing_identity_does_not_write(tmp_path, field):
    store = EvaluationStore(tmp_path)
    for evaluation in ("Phù hợp", None):
        with pytest.raises(EvaluationError, match="^identity_incomplete$"):
            store.update({**APPLICANT, field: "  "}, evaluation)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("content", [b"{", b'{"unsafe":"record"}', b"{}"])
def test_corrupt_data_or_missing_key_is_never_overwritten(tmp_path, content):
    store = EvaluationStore(tmp_path)
    target = tmp_path / store.filename
    target.write_bytes(content)
    assert store.effective(APPLICANT, store.snapshot()) == ("Giá trị gốc", "sheet")
    for value in ("Phù hợp", None):
        with pytest.raises(EvaluationError, match="^evaluation_store_corrupt$"):
            store.update(APPLICANT, value)
    assert target.read_bytes() == content
    assert not (tmp_path / store.keyname).exists()


def test_failed_replace_preserves_previous_value(tmp_path, monkeypatch):
    store = EvaluationStore(tmp_path)
    store.update(APPLICANT, "Phù hợp")

    def failed_replace(*args, **kwargs):
        raise OSError

    monkeypatch.setattr(evaluation_store.os, "replace", failed_replace)
    with pytest.raises(EvaluationError, match="^evaluation_store_corrupt$"):
        store.update(APPLICANT, "Không phù hợp")
    assert store.effective(APPLICANT, store.snapshot()) == ("Phù hợp", "saved")
    assert not list(tmp_path.glob("*.tmp"))


def test_sheet_reads_remain_available_without_posix_lock(tmp_path, monkeypatch):
    monkeypatch.setattr(evaluation_store, "fcntl", None)
    store = EvaluationStore(tmp_path)
    assert store.effective(APPLICANT, store.snapshot()) == ("Giá trị gốc", "sheet")
    with pytest.raises(EvaluationError, match="^evaluation_store_unavailable$"):
        store.update(APPLICANT, "Phù hợp")
    assert not list(tmp_path.iterdir())
