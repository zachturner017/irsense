"""Background jobs (parameter sweeps) with progress, cancellation and a concurrency cap."""
from __future__ import annotations

import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor

from irsense.engine import Cancelled


class TooManyJobs(RuntimeError):
    pass


class Job:
    def __init__(self):
        self.id = uuid.uuid4().hex
        self.status = "queued"          # queued | running | done | error | cancelled
        self.progress = 0.0
        self.result = None
        self.error: str | None = None
        self.cancelled = False
        self.created = time.time()
        self.finished: float | None = None

    def cancel(self) -> None:
        self.cancelled = True

    @property
    def active(self) -> bool:
        return self.status in ("queued", "running")

    def to_dict(self) -> dict:
        return dict(job_id=self.id, status=self.status, progress=round(self.progress, 4), result=self.result,
                    error=self.error, elapsed_s=round((self.finished or time.time()) - self.created, 3))


class JobManager:
    """Runs at most ``max_running`` jobs at once and refuses more; remembers the last ``keep`` jobs."""

    def __init__(self, max_running: int = 2, keep: int = 32):
        self.max_running, self.keep = max_running, keep
        self._pool = ThreadPoolExecutor(max_workers=max_running, thread_name_prefix="irsense-job")
        self._jobs: OrderedDict[str, Job] = OrderedDict()
        self._lock = threading.Lock()

    def submit(self, fn) -> Job:
        with self._lock:
            if sum(j.active for j in self._jobs.values()) >= self.max_running:
                raise TooManyJobs(f"at most {self.max_running} sweeps may run at once; wait or cancel one")
            job = Job()
            self._jobs[job.id] = job
            while len(self._jobs) > self.keep:
                oldest = next((k for k, j in self._jobs.items() if not j.active), None)
                if oldest is None:
                    break
                self._jobs.pop(oldest)
        self._pool.submit(self._run, job, fn)
        return job

    def _run(self, job: Job, fn) -> None:
        job.status = "running"
        try:
            job.result = fn(job)
            job.status = "done"
        except Cancelled:
            job.status = "cancelled"
        except Exception as e:      # reported to the client through the job status
            job.status, job.error = "error", str(e)
        finally:
            job.finished = time.time()

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(job_id)
