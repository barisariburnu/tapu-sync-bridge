from __future__ import annotations

import os
import shutil
import threading
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

from app.config import settings
from app.events import EventBroker
from app.sync import run_sync


@dataclass
class JobState:
    job_id: str
    file_name: str
    file_path: str
    status: str = "queued"
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    started_at: str | None = None
    finished_at: str | None = None
    error: str | None = None
    stats: list[dict[str, Any]] = field(default_factory=list)


class JobManager:
    def __init__(self, broker: EventBroker) -> None:
        self._broker = broker
        self._jobs: dict[str, JobState] = {}
        self._lock = threading.Lock()

    def create_job(self, file_name: str, tmp_file_path: str) -> JobState:
        job_id = uuid.uuid4().hex
        os.makedirs(settings.upload_dir, exist_ok=True)
        dest = os.path.join(settings.upload_dir, f"{job_id}.mdb")
        shutil.move(tmp_file_path, dest)

        state = JobState(job_id=job_id, file_name=file_name, file_path=dest)
        with self._lock:
            self._jobs[job_id] = state

        t = threading.Thread(target=self._run_job, args=(job_id,), daemon=True)
        t.start()
        return state

    def get(self, job_id: str) -> JobState | None:
        with self._lock:
            return self._jobs.get(job_id)

    def _set_status(self, job_id: str, **kwargs) -> None:
        with self._lock:
            state = self._jobs[job_id]
            for k, v in kwargs.items():
                setattr(state, k, v)

    def _run_job(self, job_id: str) -> None:
        self._set_status(job_id, status="running", started_at=datetime.now(timezone.utc).isoformat())
        self._broker.publish(job_id, "job", {"status": "running"})

        state = self.get(job_id)
        assert state is not None

        def emit(event: str, data: dict[str, Any]) -> None:
            self._broker.publish(job_id, event, data)

        try:
            result = run_sync(state.file_path, emit=emit)
            stats = [s.__dict__ for s in result]
            self._set_status(
                job_id,
                status="done",
                stats=stats,
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            self._broker.publish(job_id, "job", {"status": "done", "stats": stats})
        except Exception as ex:
            self._set_status(
                job_id,
                status="failed",
                error=str(ex),
                finished_at=datetime.now(timezone.utc).isoformat(),
            )
            self._broker.publish(job_id, "job", {"status": "failed", "error": str(ex)})
        finally:
            try:
                os.remove(state.file_path)
            except OSError:
                pass