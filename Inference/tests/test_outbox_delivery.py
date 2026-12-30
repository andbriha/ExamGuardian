import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import AsyncMock, patch

import httpx
from core import outbox


class OutboxDelivery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.object(outbox, "STATE_PATH", Path(directory) / "queue.db"))
        self.client = AsyncMock(spec=httpx.AsyncClient)
        self.client.post.return_value = httpx.Response(204)

    async def test_disconnect_and_new_worker_retry_the_same_event(self):
        payload = {"eventId": "a", "examSessionId": 12}
        outbox.enqueue("a", payload)
        self.client.post.side_effect = httpx.ConnectError("offline")
        with self.assertLogs("core.outbox", level="WARNING"):
            await outbox.deliver_batch(self.client)
        with outbox.connect() as db:
            attempts, retry, dead = db.execute("SELECT attempts,next_try,dead FROM outbox").fetchone()
        self.assertEqual((attempts, dead), (1, 0))
        fresh = AsyncMock(spec=httpx.AsyncClient)
        fresh.post.return_value = httpx.Response(200)
        with patch.object(outbox.time, "time", return_value=retry - 0.5):
            await outbox.deliver_batch(fresh)
        fresh.post.assert_not_awaited()
        with patch.object(outbox.time, "time", return_value=retry + 1):
            await outbox.deliver_batch(fresh)
        self.assertEqual(fresh.post.await_args.kwargs["json"], payload)
        self.assertEqual(outbox.status(), {"pending": 0, "failed": 0})

    async def test_old_acknowledgement_cannot_remove_a_newer_episode(self):
        outbox.enqueue("a", {"version": 1})
        async def update(*args, **kwargs):
            outbox.enqueue("a", {"version": 2})
            return httpx.Response(204)
        self.client.post.side_effect = update
        await outbox.deliver_batch(self.client)
        with outbox.connect() as db:
            row = db.execute("SELECT payload FROM outbox WHERE id='a'").fetchone()
        self.assertEqual(json.loads(row[0]), {"version": 2})

    async def test_bad_row_does_not_stop_another_session(self):
        with outbox.connect() as db:
            db.execute("INSERT INTO outbox(id,payload) VALUES ('broken','{')")
        outbox.enqueue("valid", {"examSessionId": 3})
        with self.assertLogs("core.outbox", level="WARNING"):
            await outbox.deliver_batch(self.client)
        self.client.post.assert_awaited_once()
        self.assertEqual(outbox.status(), {"pending": 0, "failed": 1})

    async def test_identity_receipt_retries_separately_from_violation_delivery(self):
        body = {"channel": "identity", "examSessionId": 9, "identityChecks": 1}
        outbox.enqueue("identity:9:1", body)
        self.client.post.return_value = httpx.Response(503)
        with self.assertLogs("core.outbox", level="WARNING"):
            await outbox.deliver_batch(self.client)
        self.assertTrue(self.client.post.await_args.args[0].endswith("/internal/sessions/9/observed"))
        self.assertEqual(self.client.post.await_args.kwargs["json"], body)
        with outbox.connect() as db:
            db.execute("UPDATE outbox SET next_try=0")
        self.client.post.return_value = httpx.Response(204)
        await outbox.deliver_batch(self.client)
        self.assertEqual(outbox.status(), {"pending": 0, "failed": 0})

    async def test_worker_recovers_after_sqlite_busy(self):
        outbox.enqueue("a", {"eventId": "a"})
        event_loop_thread = threading.get_ident()
        threads = []
        read = outbox._pending
        def busy_once():
            threads.append(threading.get_ident())
            if len(threads) == 1:
                raise sqlite3.OperationalError("database is locked")
            return read()
        self.client.__aenter__.return_value = self.client
        with patch.object(outbox, "_pending", busy_once), \
             patch.object(outbox.httpx, "AsyncClient", return_value=self.client), \
             patch.object(outbox.asyncio, "sleep", side_effect=[None, asyncio.CancelledError()]), \
             self.assertLogs("core.outbox", level="ERROR"), self.assertRaises(asyncio.CancelledError):
            await outbox.delivery_loop()
        self.assertEqual(len(threads), 2)
        self.assertNotIn(event_loop_thread, threads)
        self.client.post.assert_awaited_once()
        self.assertEqual(outbox.status(), {"pending": 0, "failed": 0})

    def test_connect_sets_busy_timeout_and_gates_wal_on_sqlite_version(self):
        with outbox.connect() as db:
            timeout_ms = db.execute("PRAGMA busy_timeout").fetchone()[0]
            mode = db.execute("PRAGMA journal_mode").fetchone()[0].lower()
        self.assertEqual(timeout_ms, 10000)
        if outbox._wal_supported():
            self.assertEqual(mode, "wal")
        else:
            self.assertNotEqual(mode, "wal")
        self.assertFalse(outbox._wal_supported((3, 51, 0)))
        self.assertTrue(outbox._wal_supported((3, 51, 3)))

    def test_should_emit_supports_virtual_clock_from_zero(self):
        self.assertTrue(outbox.should_emit(77, "identity_check", min_interval=30.0, now=0.0))
        self.assertFalse(outbox.should_emit(77, "identity_check", min_interval=30.0, now=15.0))
        self.assertFalse(outbox.should_emit(77, "identity_check", min_interval=30.0, now=30.0))
        self.assertTrue(outbox.should_emit(77, "identity_check", min_interval=30.0, now=31.0))

    def test_batch_isolates_failed_operation_and_survives_reopen(self):
        def put(key):
            def persist(db):
                db.execute("INSERT INTO outbox(id,payload) VALUES (?,?)", (key, "{}"))
                if key == "bad":
                    raise ValueError("invalid row")
                return key
            return persist

        first, invalid, last = Future(), Future(), Future()
        outbox._commit([(put("a"), first), (put("bad"), invalid), (put("b"), last)])
        self.assertEqual(first.result(), "a")
        with self.assertRaises(ValueError):
            invalid.result()
        self.assertEqual(last.result(), "b")
        with outbox.connect() as db:
            self.assertEqual(db.execute("SELECT id FROM outbox ORDER BY id").fetchall(), [("a",), ("b",)])

    def test_nested_write_fails_without_blocking_following_writers(self):
        with self.assertRaisesRegex(RuntimeError, "Nested observation writes"):
            outbox.write(lambda db: outbox.write(lambda inner: 1))
        self.assertEqual(outbox.write(lambda db: 2), 2)

    def test_parallel_writes_do_not_lose_results(self):
        def put(i):
            def persist(db):
                db.execute("INSERT INTO outbox(id,payload) VALUES (?,?)", (str(i), "{}"))
                return i
            return outbox.write(persist)

        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(list(pool.map(put, range(80))), list(range(80)))
        self.assertEqual(outbox.status()["pending"], 80)
        self.assertFalse(outbox._writes)

    def test_expired_dead_outbox_rows_are_pruned_after_seven_days(self):
        now = 1_800_000_000.0
        with outbox.connect() as db:
            db.execute(
                "INSERT INTO outbox(id,payload,attempts,next_try,error,dead) VALUES (?,?,?,?,?,1)",
                ("old-dead", "{}", 3, now - 8 * 86400, "HTTP 404"),
            )
            db.execute(
                "INSERT INTO outbox(id,payload,attempts,next_try,error,dead) VALUES (?,?,?,?,?,1)",
                ("recent-dead", "{}", 3, now - 2 * 86400, "HTTP 404"),
            )
        with patch.object(outbox.time, "time", return_value=now):
            self.assertEqual(outbox._pending(), [])
        with outbox.connect() as db:
            remaining = [r[0] for r in db.execute("SELECT id FROM outbox ORDER BY id").fetchall()]
        self.assertEqual(remaining, ["recent-dead"])
