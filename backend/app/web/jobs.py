"""Thread-safe, process-local export job orchestration."""

from dataclasses import dataclass
import logging
from pathlib import Path
import threading
from uuid import uuid4

from app.export.service import ExportOptions, ExportService
from .demo import DemoSource
from .sources import local_available, local_source

log = logging.getLogger(__name__)


@dataclass
class Job:
    job_id: str
    source: str
    real_data: bool
    state: str = "running"
    attempt: int = 1
    result: object | None = None
    snapshot: object | None = None
    error_code: str | None = None


class JobError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class JobManager:
    def __init__(self, settings, *, sleep=None, clock=None):
        self.settings, self.sleep, self.clock = settings, sleep, clock
        logging.getLogger("httpx").setLevel(logging.WARNING)
        self.lock = threading.Lock()
        self.jobs: dict[str, Job] = {}

    def _running(self):
        return any(job.state == "running" for job in self.jobs.values())

    def start(self, source: str) -> Job:
        if source not in {"demo", "local"}: raise JobError("unknown_source")
        if source == "local" and not local_available(self.settings): raise JobError("source_unavailable")
        with self.lock:
            if self._running(): raise JobError("job_running")
            finished = [job for job in self.jobs.values() if job.state != "running"]
            if len(self.jobs) >= 20 and finished: self.jobs.pop(finished[0].job_id)
            job = Job(uuid4().hex, source, source == "local")
            self.jobs[job.job_id] = job
            threading.Thread(target=self._run, args=(job, None), daemon=True).start()
            return job

    def retry(self, job: Job) -> Job:
        with self.lock:
            if self.jobs.get(job.job_id) is not job: raise JobError("job_not_found")
            if self._running(): raise JobError("job_running")
            if job.state not in {"partial", "failed"}: raise JobError("nothing_to_retry")
            resume_manifest = job.result.export_dir / "manifest.json" if job.result else None
            job.state, job.attempt, job.error_code = "running", job.attempt + 1, None
            job.result = None
            threading.Thread(target=self._run, args=(job, resume_manifest), daemon=True).start()
            return job

    def get(self, job_id: str) -> Job:
        job = self.jobs.get(job_id)
        if not job: raise JobError("job_not_found")
        return job

    def _run(self, job: Job, resume_manifest: Path | None) -> None:
        try:
            root = self.settings.data_dir / "ui"
            if job.source == "demo":
                source = DemoSource(root / "demo" / "attachments", job.job_id)
                source.seed(job.attempt > 1)
                snapshot = source.snapshot()
                options = ExportOptions(requests_per_minute=120, resume_manifest=resume_manifest)
            else:
                source = local_source(self.settings)
                snapshot = source.fetch_snapshot("")
                options = ExportOptions(resume_manifest=resume_manifest)
            kwargs = {"transport": source.transport}
            if self.sleep is not None: kwargs["sleep"] = self.sleep
            if self.clock is not None: kwargs["clock"] = self.clock
            result = ExportService(source, data_dir=root, output_dir=root / "exports", **kwargs).run(snapshot, options)
            with self.lock:
                job.result, job.snapshot = result, snapshot
                job.state = result.manifest.status.value
            log.info("UI export finished state=%s candidates=%d complete=%d partial=%d failed=%d",
                job.state, len(result.manifest.dossiers), result.progress.complete,
                result.progress.partial, result.progress.failed)
        except Exception:
            with self.lock: job.state, job.error_code = "failed", "internal_error"
            log.error("UI export failed state=failed error_code=internal_error")

    @staticmethod
    def view(job: Job):
        result = job.result
        counts = None if job.state == "running" or result is None else {"candidates": len(result.manifest.dossiers),
            "complete": result.progress.complete, "partial": result.progress.partial, "failed": result.progress.failed}
        return {"job_id": job.job_id, "source": job.source, "real_data": job.real_data,
            "state": job.state, "attempt": job.attempt, "counts": counts,
            "retry_available": job.state in {"partial", "failed"},
            "download_available": bool(result and result.zip_path and job.state != "running"),
            "error_code": job.error_code}
