from pathlib import Path
import socket

import httpx

from app.filesource import LocalFileTransport


def client(tmp_path: Path):
    root = tmp_path / "attachments"
    (root / "SYN-001").mkdir(parents=True)
    (root / "SYN-001" / "cv.txt").write_bytes(b"synthetic")
    return root, httpx.Client(transport=LocalFileTransport(root, {"attachment-id": "SYN-001/cv.txt"}))


def test_serves_indexed_file(tmp_path):
    _, local = client(tmp_path)
    with local:
        response = local.get("https://local-attachments.invalid/attachment-id")
    assert response.status_code == 200 and response.content == b"synthetic"


def test_unknown_id_is_not_found(tmp_path):
    _, local = client(tmp_path)
    with local:
        assert local.get("https://local-attachments.invalid/unknown").status_code == 404


def test_rejects_other_host(tmp_path):
    _, local = client(tmp_path)
    with local:
        assert local.get("https://example.invalid/attachment-id").status_code == 404


def test_rejects_non_get_method(tmp_path):
    _, local = client(tmp_path)
    with local:
        assert local.post("https://local-attachments.invalid/attachment-id").status_code == 404


def test_rejects_encoded_traversal(tmp_path):
    _, local = client(tmp_path)
    with local:
        response = local.get("https://local-attachments.invalid/%2e%2e%2Fattachment-id")
    assert response.status_code == 404


def test_rejects_unsafe_mapped_path(tmp_path):
    root, _ = client(tmp_path)
    with httpx.Client(transport=LocalFileTransport(root, {"bad": "../outside.txt"})) as local:
        assert local.get("https://local-attachments.invalid/bad").status_code == 404


def test_rejects_symlink_escape_created_after_index(tmp_path):
    root, _ = client(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_bytes(b"outside")
    (root / "SYN-001" / "cv.txt").unlink()
    (root / "SYN-001" / "cv.txt").symlink_to(outside)
    with httpx.Client(transport=LocalFileTransport(root, {"attachment-id": "SYN-001/cv.txt"})) as local:
        assert local.get("https://local-attachments.invalid/attachment-id").status_code == 404


def test_transport_never_opens_socket(tmp_path, monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("socket attempted")
    monkeypatch.setattr(socket, "socket", blocked)
    _, local = client(tmp_path)
    with local:
        assert local.get("https://local-attachments.invalid/attachment-id").status_code == 200
