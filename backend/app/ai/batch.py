"""Process-local AI batch orchestration for one upload session."""

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
import threading
import time
from typing import Final
from uuid import uuid4

from app.upload.store import UploadError, UploadStore


SCAN_CONCURRENCY: Final = 4


@dataclass
class BatchJob:
    job_id: str
    session_id: str
    codes: tuple[str, ...]
    running: bool = True
    cancel_requested: bool = False
    statuses: dict[str, dict[str, str]] = field(default_factory=dict)
    results: dict[str, dict] = field(default_factory=dict)
    collect_results: bool = False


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

    def start(self, session_id: str, codes: tuple[str, ...], analyze, store: UploadStore,
            *, collect_results: bool = False, on_complete=None, concurrency: int = 1) -> BatchJob:
        with self.lock:
            self.jobs = {key: value for key, value in self.jobs.items() if value.running}
            if any(job.running and job.session_id == session_id for job in self.jobs.values()):
                raise BatchError("batch_running")
            job = BatchJob(uuid4().hex, session_id, codes, collect_results=collect_results)
            self.jobs[job.job_id] = job
        threading.Thread(target=self._run, args=(job, analyze, store, on_complete, concurrency),
            daemon=True).start()
        return job

    def refused(self, session_id: str, codes: tuple[str, ...], reason: str) -> BatchJob:
        """Create the same completed batch view without per-candidate preparation."""
        with self.lock:
            self.jobs = {key: value for key, value in self.jobs.items() if value.running}
            if any(job.running and job.session_id == session_id for job in self.jobs.values()):
                raise BatchError("batch_running")
            job = BatchJob(uuid4().hex, session_id, codes, running=False,
                statuses={code: {"status": "failed", "reason": reason} for code in codes})
            self.jobs[job.job_id] = job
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

    def _record(self, job: BatchJob, code: str, status) -> None:
        with self.lock:
            if job.collect_results:
                result = status if type(status) is dict else {
                    "verdict": "unknown", "reason": status, "quotes": []}
                job.results[code] = result
                status = ("ok" if result.get("verdict") in
                    {"match", "no_match", "unknown"} else "internal_error")
            job.statuses[code] = ({"status": "ok"} if status == "ok" else
                {"status": "failed", "reason": status})

    def _call(self, job: BatchJob, code: str, analyze, store: UploadStore):
        try:
            store.get_session(job.session_id, touch=False)
            status = analyze(code)
            store.get_session(job.session_id, touch=False)
            return status
        except UploadError:
            return "upload_not_found"
        except Exception:
            return "provider_error" if job.collect_results else "internal_error"

    def _run(self, job: BatchJob, analyze, store: UploadStore, on_complete=None,
            concurrency: int = 1) -> None:
        if concurrency > 1:
            self._run_parallel(job, analyze, store, concurrency)
        else:
            self._run_sequential(job, analyze, store)
        with self.lock:
            job.running = False
        if on_complete is not None:
            try:
                on_complete(job)
            except Exception:
                pass

    def _run_sequential(self, job: BatchJob, analyze, store: UploadStore) -> None:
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
                status = "provider_error" if job.collect_results else "internal_error"
            self._record(job, code, status)
            with self.lock:
                cancelled = job.cancel_requested
            if cancelled:
                break
            if index + 1 < len(job.codes):
                self.pause(self.pause_seconds)
    def _run_parallel(self, job: BatchJob, analyze, store: UploadStore,
            concurrency: int) -> None:
        codes = iter(job.codes)
        with ThreadPoolExecutor(max_workers=concurrency) as executor:
            pending = {}
            while True:
                with self.lock:
                    cancelled = job.cancel_requested
                while not cancelled and len(pending) < concurrency:
                    code = next(codes, None)
                    if code is None:
                        break
                    pending[executor.submit(self._call, job, code, analyze, store)] = code
                    with self.lock:
                        cancelled = job.cancel_requested
                if not pending:
                    break
                done, _remaining = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    code = pending.pop(future)
                    self._record(job, code, future.result())

    @staticmethod
    def view(job: BatchJob) -> dict:
        statuses = dict(job.statuses)
        ok = sum(item["status"] == "ok" for item in statuses.values())
        view = {"job_id": job.job_id, "total": len(job.codes), "done": len(statuses),
            "ok": ok, "failed": len(statuses) - ok, "running": job.running,
            "statuses": statuses}
        if job.collect_results:
            results = dict(job.results)
            if not job.running:
                results.update({code: {"verdict": "unknown", "reason": "cancelled", "quotes": []}
                    for code in job.codes if code not in results})
            view["results"] = results
        return view
