"""Process-local, sequential AI batch orchestration for one upload session."""

from dataclasses import dataclass, field
import threading
import time
from uuid import uuid4

from app.upload.store import UploadError, UploadStore


@dataclass
class BatchJob:
    job_id: str
    session_id: str
    codes: tuple[str, ...]
    running: bool = True
    cancel_requested: bool = False
    statuses: dict[str, dict[str, str]] = field(default_factory=dict)


class BatchError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


class BatchManager:
    def __init__(self, *, pause=time.sleep, pause_seconds: float = 1.0):
        self.pause = pause
        self.pause_seconds = pause_seconds
        self.lock = threading.Lock()
        self.jobs: dict[str, BatchJob] = {}

    def start(self, session_id: str, codes: tuple[str, ...], analyze, store: UploadStore) -> BatchJob:
        with self.lock:
            self.jobs = {key: value for key, value in self.jobs.items() if value.running}
            if any(job.running and job.session_id == session_id for job in self.jobs.values()):
                raise BatchError("batch_running")
            job = BatchJob(uuid4().hex, session_id, codes)
            self.jobs[job.job_id] = job
        threading.Thread(target=self._run, args=(job, analyze, store), daemon=True).start()
        return job

    def get(self, job_id: str, store: UploadStore) -> BatchJob:
        with self.lock:
            job = self.jobs.get(job_id)
        if job is None:
            raise BatchError("batch_not_found")
        try:
            store.get_session(job.session_id, touch=False)
        except UploadError:
            with self.lock:
                self.jobs.pop(job_id, None)
            raise BatchError("batch_not_found") from None
        return job

    def active(self, session_id: str, store: UploadStore) -> BatchJob:
        with self.lock:
            job = next((value for value in self.jobs.values()
                if value.running and value.session_id == session_id), None)
        if job is None:
            raise BatchError("batch_not_found")
        return self.get(job.job_id, store)

    def cancel(self, job_id: str, store: UploadStore) -> BatchJob:
        job = self.get(job_id, store)
        with self.lock:
            job.cancel_requested = True
        return job

    def _run(self, job: BatchJob, analyze, store: UploadStore) -> None:
        for index, code in enumerate(job.codes):
            with self.lock:
                if job.cancel_requested:
                    break
            try:
                store.get_session(job.session_id, touch=False)
            except UploadError:
                break
            try:
                status = "rate_limited"
                for attempt in range(3):
                    status = analyze(code)
                    if status != "rate_limited":
                        break
                    if attempt < 2:
                        self.pause(self.pause_seconds * (attempt + 1))
                store.get_session(job.session_id, touch=False)
            except UploadError:
                break
            except Exception:
                status = "internal_error"
            with self.lock:
                job.statuses[code] = ({"status": "ok"} if status == "ok" else
                    {"status": "failed", "reason": status})
                cancelled = job.cancel_requested
            if cancelled:
                break
            if index + 1 < len(job.codes):
                self.pause(self.pause_seconds)
        with self.lock:
            job.running = False

    @staticmethod
    def view(job: BatchJob) -> dict:
        statuses = dict(job.statuses)
        ok = sum(item["status"] == "ok" for item in statuses.values())
        return {"job_id": job.job_id, "total": len(job.codes), "done": len(statuses),
            "ok": ok, "failed": len(statuses) - ok, "running": job.running,
            "statuses": statuses}
