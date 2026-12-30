"""Periodic checks must never block the next frame or overwrite newer camera state."""

from concurrent.futures.process import BrokenProcessPool
import json
import os
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from core import episodes, outbox
from core.video.identity import IdentityQueue, IdentitySample
from core.video.identity_process import IdentityProcess
from core.video.storage import FrameStorage


class IdentityProcessTests(unittest.TestCase):
    def setUp(self):
        executor = self.enterContext(patch("core.video.identity_process.ProcessPoolExecutor"))
        self.worker = IdentityProcess(0.3)
        self.addCleanup(self.worker.close)
        self.submit = executor.return_value.submit

    def test_admission_keeps_spoof_check_and_periodic_matching_opts_out(self):
        self.worker.compare(b"ref", b"live")
        self.worker.compare(b"ref", b"frame", False, alignment=(21., .5, .5))
        self.assertEqual([call.args[1:] for call in self.submit.call_args_list],
                         [(b"ref", b"live", True, None), (b"ref", b"frame", False, (21., .5, .5))])

    def test_worker_exit_is_never_reported_as_a_match(self):
        self.submit.return_value.result.side_effect = BrokenProcessPool()
        self.assertEqual(self.worker.compare(b"ref", b"candidate"),
                         {"match": False, "reason": "identity_unavailable"})
        self.assertTrue(self.worker.failed)

    def test_missing_model_prevents_startup(self):
        self.submit.return_value.result.return_value = False
        with self.assertRaises(RuntimeError):
            self.worker.warmup()


class IdentityQueueTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(outbox, "STATE_PATH", self.root / "queue.db"))
        self.enterContext(patch.dict(os.environ, {"INFERENCE_IMAGES_PATH": str(self.root)}))
        self.enterContext(patch.object(FrameStorage, "read_reference", return_value=b"reference"))
        self.jpeg = cv2.imencode(".jpg", np.full((64, 64, 3), 123, np.uint8))[1].tobytes()
        self.identity = Mock()
        self.identity.compare.return_value = {"match": True}

    def sample(self, sid, tick=0):
        return IdentitySample(sid, tick, 30, "student", "ref", "2026-12-25T08:00:00Z", self.jpeg)

    def test_one_job_per_session_and_bounded_memory(self):
        queue = IdentityQueue(limit=3, max_bytes=len(self.jpeg) * 2)
        self.addCleanup(queue.close)
        entered, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        calls = []

        def hold(sample, identity):
            calls.append(sample.session_id)
            entered.set()
            release.wait(4)

        with patch.object(queue, "_check", side_effect=hold):
            self.assertTrue(queue.submit(self.sample(4), self.identity))
            self.assertTrue(entered.wait(3))
            self.assertFalse(queue.submit(self.sample(4, 1), self.identity))
            self.assertTrue(queue.submit(self.sample(5), self.identity))
            self.assertFalse(queue.submit(self.sample(6), self.identity))
            self.assertEqual(queue.snapshot()["bytes"], len(self.jpeg) * 2)
            release.set()
            queue.close()
        self.assertEqual(calls, [4, 5])
        self.assertEqual(queue.snapshot()["bytes"], 0)
        self.assertEqual(queue.snapshot()["deferred"], 1)

    def test_failed_model_releases_reservation_for_next_frame(self):
        queue = IdentityQueue(limit=1)
        self.identity.compare.side_effect = RuntimeError("model")
        with self.assertLogs("core.video.identity", level="ERROR"):
            queue.submit(self.sample(1), self.identity)
            queue.close()
        self.assertEqual(queue.snapshot()["failed"], 1)
        self.assertEqual(queue.snapshot()["outstanding"], 0)
        self.assertEqual(outbox.status()["pending"], 0)

    def test_delayed_comparison_preserves_newer_frame_and_audio(self):
        def update(state):
            state["_pose_baseline"] = {"ready": True}
            state["_identity_coverage"] = {"face_frames": 37, "non_frontal_streak": 0}

        episodes.observe(1, [], 27, state_updater=update)
        episodes.observe(1, [], 29, {"voice_activity"})
        IdentityQueue._check(self.sample(1, 10), self.identity)
        baseline, coverage = episodes.read_session_meta(1)
        self.assertTrue(baseline["ready"])
        self.assertEqual(coverage["face_frames"], 37)
        self.assertEqual(coverage["last_verified_ts"], 10)
        with outbox.connect() as db:
            state = json.loads(db.execute("SELECT state FROM episodes").fetchone()[0])
            receipt = json.loads(db.execute("SELECT payload FROM outbox").fetchone()[0])
        self.assertEqual(state["_watermarks"]["voice_activity"], 29)
        self.assertEqual(state["_watermarks"]["face_missing"], 27)
        self.assertEqual(receipt["identityChecks"], 1)
        self.assertTrue(receipt["identityVerified"])
        self.assertEqual(receipt["observedAt"], self.sample(1).observed_at)

    def test_missing_reference_does_not_emit_receipts_or_mismatches(self):
        with patch.object(FrameStorage, "read_reference", return_value=None):
            for tick in (0, 4, 8):
                with patch("core.video.identity.time.time", return_value=1000 + tick):
                    IdentityQueue._check(self.sample(12, tick), self.identity)
        self.identity.compare.assert_not_called()
        _, coverage = episodes.read_session_meta(12)
        self.assertEqual(coverage["reference_missing"], 3)
        self.assertNotIn("checks", coverage)
        self.assertNotIn("mismatches", coverage)
        with outbox.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox").fetchone()[0], 0)
        with patch("core.video.identity.time.time", return_value=1012):
            IdentityQueue._check(self.sample(12, 12), self.identity)
        _, coverage = episodes.read_session_meta(12)
        self.assertEqual(coverage["checks"], 1)
        self.assertEqual(coverage["matches"], 1)

    def test_ambiguous_detection_does_not_identify_an_impostor(self):
        self.identity.compare.return_value = {"match": False, "reason": "no_face_detected"}
        for tick in (0, 4, 8):
            with patch("core.video.identity.time.time", return_value=1000 + tick):
                IdentityQueue._check(self.sample(12, tick), self.identity)
        _, coverage = episodes.read_session_meta(12)
        self.assertEqual(self.identity.compare.call_count, 3)
        self.assertNotIn("mismatches", coverage)
        self.assertNotIn("matches", coverage)
        with outbox.connect() as db:
            rows = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox")]
        self.assertFalse(any(row.get("violationType") for row in rows))

    def test_inconclusive_then_mismatch_uses_original_evidence_and_capture_time(self):
        self.identity.compare.side_effect = [
            {"match": False, "reason": "no_face_in_frame"},
            {"match": False, "reason": "face_mismatch"},
            {"match": False, "reason": "face_mismatch"},
        ]
        for tick in (0, 1, 4, 35):
            with patch("core.video.identity.time.time", return_value=1000 + tick):
                IdentityQueue._check(self.sample(12, tick), self.identity)
        self.assertEqual(self.identity.compare.call_count, 3)
        _, coverage = episodes.read_session_meta(12)
        self.assertEqual(coverage["mismatches"], 2)
        with outbox.connect() as db:
            rows = [json.loads(row[0]) for row in db.execute("SELECT payload FROM outbox")]
        alerts = [r for r in rows if r.get("violationType") == "identity_uncertain"]
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts[0]["relativeTimestampSeconds"], 4)
        self.assertTrue((self.root / "evidence" / (alerts[0]["eventId"] + ".jpg")).exists())
