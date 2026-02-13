from __future__ import annotations

import json
import queue
import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class JobEvent:
    event: str
    data: dict[str, Any]
    ts: float = field(default_factory=time.time)

    def as_sse(self) -> dict[str, str]:
        payload = {"ts": self.ts, **self.data}
        return {"event": self.event, "data": json.dumps(payload, ensure_ascii=False)}


class EventBroker:
    def __init__(self) -> None:
        self._channels: dict[str, list[queue.Queue[JobEvent]]] = {}
        self._lock = threading.Lock()

    def publish(self, job_id: str, event: str, data: dict[str, Any]) -> None:
        item = JobEvent(event=event, data=data)
        with self._lock:
            channels = list(self._channels.get(job_id, []))
        for ch in channels:
            ch.put(item)

    def subscribe(self, job_id: str) -> queue.Queue[JobEvent]:
        ch: queue.Queue[JobEvent] = queue.Queue()
        with self._lock:
            self._channels.setdefault(job_id, []).append(ch)
        return ch

    def unsubscribe(self, job_id: str, ch: queue.Queue[JobEvent]) -> None:
        with self._lock:
            current = self._channels.get(job_id, [])
            if ch in current:
                current.remove(ch)
            if not current and job_id in self._channels:
                del self._channels[job_id]