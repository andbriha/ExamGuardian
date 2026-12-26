"""Bounded admission queues; model concurrency is deliberately hardware-limited."""
import asyncio
from collections import deque
import math
from time import monotonic
from contextlib import asynccontextmanager
from fastapi import HTTPException


class CapacityGate:
    def __init__(self, name, waiting=16, timeout=5.0):
        self.name, self.waiting_limit, self.timeout = name, waiting, timeout
        self.semaphore = asyncio.Semaphore(1)
        self.pending = self.active = self.rejected = 0
        self.admitted = self.peak_waiting = self.timeouts = 0
        self.wait_ms = deque(maxlen=512)
        self.occupied_ms = deque(maxlen=512)

    @staticmethod
    def _p95(samples):
        return round(sorted(samples)[math.ceil(len(samples) * .95) - 1], 2) if samples else None

    def snapshot(self):
        return dict(active=self.active, waiting=self.pending, rejected=self.rejected,
                    admitted=self.admitted, peak_waiting=self.peak_waiting, timeouts=self.timeouts,
                    wait_p95_ms=self._p95(self.wait_ms), occupied_p95_ms=self._p95(self.occupied_ms),
                    waiting_limit=self.waiting_limit, wait_timeout_seconds=self.timeout)

    def overloaded(self):
        self.rejected += 1
        return HTTPException(429, f"{self.name} capacity reached. Retry shortly.", headers={"Retry-After": "1"})

    @asynccontextmanager
    async def slot(self):
        if self.pending >= self.waiting_limit:
            raise self.overloaded()
        start = monotonic()
        self.pending += 1
        self.peak_waiting = max(self.peak_waiting, self.pending)
        try:
            await asyncio.wait_for(self.semaphore.acquire(), timeout=self.timeout)
        except asyncio.TimeoutError:
            self.timeouts += 1
            raise self.overloaded()
        finally:
            self.pending -= 1
        entered = monotonic()
        self.wait_ms.append((entered - start) * 1000)
        self.admitted += 1
        self.active += 1
        try:
            yield self
        finally:
            self.occupied_ms.append((monotonic() - entered) * 1000)
            self.active -= 1
            self.semaphore.release()


class StudentSlotGuard:
    def __init__(self, name: str):
        self.name = name
        self._active: set[str] = set()

    @asynccontextmanager
    async def slot(self, student_id: str | None):
        if not student_id:
            yield
            return
        if student_id in self._active:
            raise HTTPException(
                429,
                f"Another {self.name} request for this student is already in progress.",
                headers={"Retry-After": "1"},
            )
        self._active.add(student_id)
        try:
            yield
        finally:
            self._active.discard(student_id)
