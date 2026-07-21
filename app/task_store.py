"""In-memory task store for tracking pipeline execution state."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from core.models import TaskStatus


@dataclass
class TaskRecord:
    task_id: str
    url: str
    status: TaskStatus = TaskStatus.QUEUED
    duration_sec: float | None = None
    segments_count: int | None = None
    output_video: str | None = None
    output_srt: str | None = None
    error: str | None = None
    stage_timings: dict[str, float] = field(default_factory=dict)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)

    def update_status(self, status: TaskStatus):
        self.status = status
        self.updated_at = time.time()


class TaskStore:
    """Thread-safe in-memory task store."""

    def __init__(self):
        self._tasks: dict[str, TaskRecord] = {}
        self._lock = threading.Lock()

    def create(self, task_id: str, url: str) -> TaskRecord:
        with self._lock:
            record = TaskRecord(task_id=task_id, url=url)
            self._tasks[task_id] = record
            return record

    def get(self, task_id: str) -> TaskRecord | None:
        with self._lock:
            return self._tasks.get(task_id)

    def update(self, task_id: str, **kwargs):
        with self._lock:
            record = self._tasks.get(task_id)
            if record:
                for k, v in kwargs.items():
                    setattr(record, k, v)
                record.updated_at = time.time()

    def active_count(self) -> int:
        with self._lock:
            return sum(
                1 for r in self._tasks.values()
                if r.status not in (TaskStatus.DONE, TaskStatus.FAILED)
            )


task_store = TaskStore()
