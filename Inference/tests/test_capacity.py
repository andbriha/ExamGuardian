import asyncio
import unittest
from fastapi import HTTPException
from core.capacity import CapacityGate


class Capacity(unittest.IsolatedAsyncioTestCase):
    async def test_second_student_waits_and_succeeds(self):
        gate = CapacityGate('test', waiting=2, timeout=1)
        order = []
        async def second():
            async with gate.slot(): order.append('second')
        async with gate.slot():
            task = asyncio.create_task(second())
            await asyncio.sleep(.02)
            self.assertEqual(gate.pending, 1)
            self.assertEqual(order, [])
        await task
        self.assertEqual(order, ['second'])
        stats = gate.snapshot()
        self.assertEqual(stats["admitted"], 2)
        self.assertEqual(stats["peak_waiting"], 1)
        self.assertGreater(stats["wait_p95_ms"], 0)
        self.assertGreater(stats["occupied_p95_ms"], 0)
        self.assertEqual(gate.active, 0)

    async def test_queue_is_bounded_and_cancel_does_not_leak(self):
        gate = CapacityGate('test', waiting=1, timeout=1)
        async def waiter():
            async with gate.slot(): pass
        async with gate.slot():
            task = asyncio.create_task(waiter())
            await asyncio.sleep(.02)
            with self.assertRaises(HTTPException) as caught: await waiter()
            self.assertEqual(caught.exception.status_code, 429)
            self.assertEqual(caught.exception.headers['Retry-After'], '1')
            task.cancel()
            with self.assertRaises(asyncio.CancelledError): await task
            self.assertEqual(gate.pending, 0)
        self.assertEqual(gate.snapshot()["rejected"], 1)
        self.assertEqual(gate.snapshot()["timeouts"], 0)
        await waiter()
        self.assertEqual(gate.active, 0)

    async def test_timeout_releases_waiter_and_model_exception_releases_slot(self):
        gate = CapacityGate('test', timeout=.01)
        async with gate.slot():
            with self.assertRaises(HTTPException):
                async with gate.slot(): self.fail('must not enter')
        with self.assertRaises(ValueError):
            async with gate.slot(): raise ValueError('model failure')
        async with gate.slot(): self.assertEqual(gate.active, 1)
        self.assertEqual(gate.pending, 0)

        self.assertEqual(gate.snapshot()["timeouts"], 1)
        self.assertEqual(gate.snapshot()["admitted"], 3)

    async def test_latency_history_has_a_fixed_size(self):
        gate = CapacityGate("test")
        self.assertIsNone(gate.snapshot()["wait_p95_ms"])
        for _ in range(513):
            async with gate.slot():
                pass
        self.assertEqual(gate.snapshot()["admitted"], 513)
        self.assertEqual(len(gate.wait_ms), 512)
        self.assertEqual(len(gate.occupied_ms), 512)

    async def test_longest_unserved_student_precedes_repeat_request(self):
        gate = CapacityGate("analysis", workers=2)
        order = []

        async def request(student):
            async with gate.slot(student):
                order.append(student)

        async with gate.slot("first"), gate.slot("second"):
            tasks = []
            for student in ("first", "new", "another"):
                tasks.append(asyncio.create_task(request(student)))
                await asyncio.sleep(0)
            self.assertEqual(gate.pending, 3)
        await asyncio.gather(*tasks)
        self.assertEqual(order, ["new", "another", "first"])
        self.assertEqual(gate.active, 0)

    async def test_cancel_during_handoff_transfers_reserved_worker(self):
        gate = CapacityGate("audio")
        async def run():
            async with gate.slot("waiting"):
                return True

        async with gate.slot():
            first = asyncio.create_task(run())
            second = asyncio.create_task(run())
            await asyncio.sleep(0)
        first.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await first
        self.assertTrue(await asyncio.wait_for(second, .5))
        self.assertEqual(gate.pending, 0)
        self.assertEqual(gate.active, 0)

    async def test_recent_service_is_per_student(self):
        gate = CapacityGate("analysis")
        self.assertFalse(gate.served_recently("a"))
        async with gate.slot("a"):
            self.assertTrue(gate.served_recently("a"))
            self.assertFalse(gate.served_recently("b"))
        self.assertTrue(gate.served_recently("a"))

    async def test_turn_history_is_bounded_and_private(self):
        gate = CapacityGate("analysis")
        for i in range(600):
            async with gate.slot(f"user-{i}"):
                pass
        self.assertEqual(len(gate._last_turn), 512)
        self.assertNotIn("user-", str(gate.snapshot()))
