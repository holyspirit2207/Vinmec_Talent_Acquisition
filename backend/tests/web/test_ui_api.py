import io
import logging
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.web.jobs import Job, JobError, JobManager
from app.export.service import ExportService
from tests.filesource.xlsx_factory import make_xlsx


class Clock:
    def __init__(self): self.value = 0.0
    def __call__(self): self.value += 1.0; return self.value


def client(tmp_path, **settings):
    app = create_app(Settings(data_dir=tmp_path, **settings))
    app.state.job_manager = JobManager(app.state.settings, sleep=lambda _: None, clock=Clock())
    async def loopback(scope, receive, send):
        if scope["type"] == "http":
            scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    return TestClient(loopback, base_url="http://127.0.0.1:8000")


def wait_done(api, job_id):
    for _ in range(200):
        response = api.get(f"/api/ui/jobs/{job_id}")
        if response.json()["state"] != "running": return response.json()
        time.sleep(.01)
    raise AssertionError("job did not finish")


def start_demo(api):
    response = api.post("/api/ui/jobs", json={"source": "demo"})
    assert response.status_code == 202
    return response.json()["job_id"]


def test_sources(tmp_path):
    body = client(tmp_path).get("/api/ui/sources").json()
    assert body == {"sources": [{"id": "demo", "available": True},
        {"id": "local", "available": False, "real_data": True}], "auth": "none", "loopback_only": True}


def test_unknown_source(tmp_path):
    response = client(tmp_path).post("/api/ui/jobs", json={"source": "other"})
    assert response.status_code == 400 and response.json()["error"]["code"] == "unknown_source"


def test_invalid_body(tmp_path):
    assert client(tmp_path).post("/api/ui/jobs", json={}).status_code == 422


def test_demo_partial_then_retry_complete_and_download(tmp_path):
    api = client(tmp_path)
    job_id = start_demo(api)
    first = wait_done(api, job_id)
    assert first["state"] == "partial"
    assert first["counts"] == {"candidates": 5, "complete": 3, "partial": 1, "failed": 1}
    response = api.post(f"/api/ui/jobs/{job_id}/retry", json={})
    assert response.status_code == 202 and response.json()["attempt"] == 2
    second = wait_done(api, job_id)
    assert second["state"] == "complete"
    assert second["counts"] == {"candidates": 5, "complete": 5, "partial": 0, "failed": 0}
    download = api.get(f"/api/ui/jobs/{job_id}/download")
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
    assert download.headers["content-disposition"] == f'attachment; filename="export-{job_id}.zip"'
    assert "manifest.json" in zipfile.ZipFile(io.BytesIO(download.content)).namelist()


def test_candidates(tmp_path):
    api = client(tmp_path); job_id = start_demo(api); wait_done(api, job_id)
    values = api.get(f"/api/ui/jobs/{job_id}/candidates").json()["candidates"]
    assert len(values) == 5 and values[3] == {"candidate_code": "DEMO-004", "attachment_count": 2, "status": "partial"}


def test_second_start_while_running(tmp_path):
    api = client(tmp_path); start_demo(api)
    response = api.post("/api/ui/jobs", json={"source": "demo"})
    assert response.status_code == 409 and response.json()["error"]["code"] == "job_running"


def test_unknown_and_malformed_ids(tmp_path):
    api = client(tmp_path)
    for value in ("0" * 32, "bad"):
        response = api.get(f"/api/ui/jobs/{value}")
        assert response.status_code == 404 and response.json()["error"]["code"] == "job_not_found"


def test_download_before_finished(tmp_path):
    api = client(tmp_path); job_id = start_demo(api)
    response = api.get(f"/api/ui/jobs/{job_id}/download")
    assert response.status_code == 409 and response.json()["error"]["code"] == "job_not_finished"


def test_traversal_is_not_a_job(tmp_path):
    assert client(tmp_path).get("/api/ui/jobs/..%2F..%2Fetc/download").status_code == 404


def test_nothing_to_retry(tmp_path):
    api = client(tmp_path); job_id = start_demo(api); wait_done(api, job_id)
    api.post(f"/api/ui/jobs/{job_id}/retry", json={}); wait_done(api, job_id)
    response = api.post(f"/api/ui/jobs/{job_id}/retry", json={})
    assert response.status_code == 409 and response.json()["error"]["code"] == "nothing_to_retry"


def test_local_source_unavailable(tmp_path):
    response = client(tmp_path).post("/api/ui/jobs", json={"source": "local"})
    assert response.status_code == 409 and response.json()["error"]["code"] == "source_unavailable"


def test_local_source_exports_synthetic_xlsx(tmp_path):
    xlsx = make_xlsx(tmp_path / "source.xlsx", [[("inlineStr", "Code")], [("inlineStr", "SYN-001")]])
    attachments = tmp_path / "attachments"; (attachments / "SYN-001").mkdir(parents=True)
    (attachments / "SYN-001" / "synthetic.txt").write_text("synthetic")
    api = client(tmp_path / "data", ui_real_data_enabled=True,
        source_xlsx_path=xlsx, attachments_dir=attachments)
    sources = api.get("/api/ui/sources").json(); assert sources["sources"][1]["available"] is True
    response = api.post("/api/ui/jobs", json={"source": "local"}); assert response.status_code == 202
    done = wait_done(api, response.json()["job_id"])
    assert done["real_data"] is True and done["state"] == "complete"


def test_responses_and_logs_do_not_leak_markers(tmp_path, caplog):
    caplog.set_level(logging.INFO)
    api = client(tmp_path); job_id = start_demo(api); body = wait_done(api, job_id)
    text = str(body) + caplog.text
    for marker in (str(tmp_path), "file-1.txt", "local-attachments.invalid", "row-1", "Synthetic Demo"):
        assert marker not in text


def test_retry_rejects_job_evicted_after_lookup(tmp_path, monkeypatch):
    manager = JobManager(Settings(data_dir=tmp_path), sleep=lambda _: None, clock=Clock())
    job = Job("a" * 32, "demo", False, state="partial")
    manager.jobs[job.job_id] = job
    looked_up = manager.get(job.job_id)
    manager.jobs.pop(job.job_id)
    started = []
    monkeypatch.setattr("app.web.jobs.threading.Thread", lambda **kwargs: started.append(kwargs))
    with pytest.raises(JobError, match="job_not_found"):
        manager.retry(looked_up)
    assert started == []


def test_retry_passes_previous_resume_manifest(tmp_path, monkeypatch):
    seen = []
    original = ExportService.run
    def recording_run(self, snapshot, options):
        seen.append(options.resume_manifest)
        return original(self, snapshot, options)
    monkeypatch.setattr(ExportService, "run", recording_run)
    api = client(tmp_path); job_id = start_demo(api); wait_done(api, job_id)
    api.post(f"/api/ui/jobs/{job_id}/retry", json={}); wait_done(api, job_id)
    assert seen[0] is None
    assert seen[1] is not None and seen[1].name == "manifest.json"


def test_retry_failure_clears_previous_result(tmp_path, monkeypatch):
    api = client(tmp_path); job_id = start_demo(api); wait_done(api, job_id)
    monkeypatch.setattr(ExportService, "run", lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("marker")))
    api.post(f"/api/ui/jobs/{job_id}/retry", json={})
    failed = wait_done(api, job_id)
    assert failed["state"] == "failed" and failed["error_code"] == "internal_error"
    assert failed["counts"] is None and failed["download_available"] is False
    assert api.get(f"/api/ui/jobs/{job_id}/download").json()["error"]["code"] == "download_unavailable"


def test_settings_hide_real_data_paths(tmp_path):
    settings = Settings(source_xlsx_path=tmp_path / "secret.xlsx", attachments_dir=tmp_path / "private")
    marker = str(tmp_path)
    assert marker not in repr(settings)
    assert marker not in str(settings.model_dump())
    assert marker not in settings.model_dump_json()


def test_unhandled_ui_error_is_sanitized(tmp_path):
    app = create_app(Settings(data_dir=tmp_path))
    @app.get("/api/ui/test-internal-error")
    def explode():
        raise RuntimeError("private marker")
    async def loopback(scope, receive, send):
        if scope["type"] == "http": scope = {**scope, "client": ("127.0.0.1", 50000)}
        await app(scope, receive, send)
    api = TestClient(loopback, base_url="http://127.0.0.1:8000", raise_server_exceptions=False)
    response = api.get("/api/ui/test-internal-error")
    assert response.status_code == 500
    assert response.json() == {"error": {"code": "internal_error"}}
