"""Bounded admission queues; model concurrency is deliberately hardware-limited."""
import asyncio
from collections import OrderedDict, deque
import math
from time import monotonic
from contextlib import asynccontextmanager
from fastapi import HTTPException


class CapacityGate:
    def __init__(self, name, waiting=16, timeout=5.0, workers=1):
        self.name, self.waiting_limit, self.timeout = name, waiting, timeout
        if workers < 1:
            raise ValueError("At least one worker is required")
        self.workers = workers
        self._free = workers
        self._waiting = {}
        self._last_turn = OrderedDict()
        self.pending = self.active = self.rejected = 0
        self.admitted = self.peak_waiting = self.timeouts = 0
        self.wait_ms = deque(maxlen=512)
        self.occupied_ms = deque(maxlen=512)

    @staticmethod
    def _p95(samples):
        return round(sorted(samples)[math.ceil(len(samples) * .95) - 1], 2) if samples else None

    def snapshot(self):
        return dict(workers=self.workers, active=self.active, waiting=self.pending, rejected=self.rejected,
                    admitted=self.admitted, peak_waiting=self.peak_waiting, timeouts=self.timeouts,
                    wait_p95_ms=self._p95(self.wait_ms), occupied_p95_ms=self._p95(self.occupied_ms),
                    waiting_limit=self.waiting_limit, wait_timeout_seconds=self.timeout)

    def overloaded(self):
        self.rejected += 1
        return HTTPException(429, f"{self.name} capacity reached. Retry shortly.", headers={"Retry-After": "1"})

    def served_recently(self, student, seconds=8):
        last = self._last_turn.get(student)
        return last is not None and monotonic() - last <= seconds

    def recent_students(self, seconds=8):
        # Longer than the maximum six-second camera interval. Students who
        # finish or disconnect stop influencing the suggested rate.
        cutoff = monotonic() - seconds
        count = 0
        for timestamp in reversed(self._last_turn.values()):
            if timestamp < cutoff:
                break
            count += 1
        return count

    def _release(self):
        # Reserve the freed worker for a waiter before a new request can barge in.
        while self._waiting:
            next_turn = min(self._waiting, key=self._waiting.get)
            del self._waiting[next_turn]
            if not next_turn.done():
                next_turn.set_result(None)
                return
        self._free += 1

    async def _acquire(self, student, start):
        if self._free:
            self._free -= 1
            return
        if self.pending >= self.waiting_limit:
            raise self.overloaded()
        # Give a returning student who missed a turn a head start, capped at
        # half the timeout. Equal priorities and unkeyed requests remain FIFO.
        oldest = start - self.timeout / 2
        priority = max(oldest, self._last_turn.get(student, oldest)) if student else start
        turn = asyncio.get_running_loop().create_future()
        self._waiting[turn] = priority
        self.pending += 1
        self.peak_waiting = max(self.peak_waiting, self.pending)
        try:
            async with asyncio.timeout(self.timeout):
                await turn
        except BaseException:
            if turn.done() and not turn.cancelled():
                self._release()
            raise
        finally:
            self._waiting.pop(turn, None)
            self.pending -= 1

    @asynccontextmanager
    async def slot(self, student=None):
        start = monotonic()
        try:
            await self._acquire(student, start)
        except TimeoutError:
            self.timeouts += 1
            raise self.overloaded()
        entered = monotonic()
        if student:
            self._last_turn[student] = entered
            self._last_turn.move_to_end(student)
            if len(self._last_turn) > 512:
                self._last_turn.popitem(last=False)
        self.wait_ms.append((entered - start) * 1000)
        self.admitted += 1
        self.active += 1
        try:
            yield self
        finally:
            self.occupied_ms.append((monotonic() - entered) * 1000)
            self.active -= 1
            self._release()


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
