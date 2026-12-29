import asyncio
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from core.recording_review import _pending_jobs, _run_desk, inspect_clip, process_job, run_reviews
from core.recording_quality import RecordingQuality


def frame(x=0):
    image = np.full((48, 64, 3), 80, dtype=np.uint8)
    image[10:30, x:x + 16] = 210
    return image


class ReviewWorkerTests(unittest.IsolatedAsyncioTestCase):
    @patch("core.config.settings.inference_frame_workers", 4)
    @patch("core.recording_review.get_context")
    @patch("core.recording_review.review_loop")
    async def test_desk_worker_exit_falls_back_to_local_detector(self, review, context):
        child = context.return_value.Process.return_value
        child.is_alive.return_value = False
        detector, busy, stopped = Mock(), Mock(), threading.Event()
        with self.assertLogs("core.recording_review", level="ERROR"):
            await _run_desk(stopped, busy, detector)
        child.join.assert_called_once_with(10)
        child.close.assert_called_once()
        review.assert_called_once_with(None, stopped, busy, detector, True)

    @patch("core.config.settings.inference_frame_workers", 1)
    @patch.dict(os.environ, {"RECORDING_REVIEW_PATH": "test"})
    @patch("core.recording_review.review_loop")
    async def test_shutdown_signals_both_local_workers_and_waits_for_exit(self, review):
        started = [threading.Event(), threading.Event()]
        finished = [threading.Event(), threading.Event()]

        def run(analyzer, stopped, busy, detector, desk):
            started[desk].set()
            if stopped.wait(5):
                finished[desk].set()

        review.side_effect = run
        task = asyncio.create_task(run_reviews(Mock(), Mock(), Mock()))
        try:
            for event in started:
                self.assertTrue(await asyncio.to_thread(event.wait, 2))
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertTrue(all(event.is_set() for event in finished))


class CameraReviewTests(unittest.TestCase):
    def test_obstruction_does_not_bridge_a_gap_after_a_motion_match(self):
        check = RecordingQuality(desk=True)
        for second, offset in enumerate([0, 8, 16, 24] * 2):
            check.observe(frame(offset), second)
        for second in (8, 9, 12, 13, 14):
            check.observe(np.zeros_like(frame()), second)
        self.assertEqual(check.intervals[-1], {"start": 12, "end": 15, "reason": "desk_obscured"})

    @patch("core.recording_review.cv2.VideoCapture")
    def test_repeated_motion_is_a_review_hint_with_two_times(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.side_effect = [(True, frame(x)) for x in [0, 8, 16, 24, 32, 0, 8, 16, 24]]
        face = Mock()
        face.analyze_continuous.return_value = {"has_face": True}
        result = inspect_clip("face.mp4", 9, face, threading.Event())
        self.assertEqual(result["intervals"], [
            {"start": 5, "end": 9, "earlierStart": 0, "reason": "repeated_motion"}])

    @patch("core.recording_review.cv2.VideoCapture")
    def test_static_desk_and_brief_shadow_are_clear_but_sustained_cover_is_marked(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        black = np.zeros_like(frame())
        frames = [frame()] * 10 + [black] * 2 + [frame()] + [black] * 4
        video.retrieve.side_effect = [(True, image) for image in frames]
        detector = Mock()
        detector.detect.return_value = {"violations": []}
        result = inspect_clip("desk.mp4", len(frames), None, threading.Event(), desk_detector=detector)
        self.assertEqual(result["intervals"], [{"start": 13, "end": 17, "reason": "desk_obscured"}])

    @patch("core.recording_review.cv2.VideoCapture")
    def test_only_isolated_weak_edge_phones_need_confirmation(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.return_value = (True, frame())
        edge = dict(type="cell phone", bbox=[0, 0, 15, 6], confidence=.55)
        strong = dict(edge, confidence=.91)
        inside = dict(edge, bbox=[10, 7, 30, 40])
        watch = dict(edge, bbox=[1.2, 5, 18, 20])
        rows = [[edge], [], [edge], [watch], [], [strong], [], [edge, inside], [], [edge]]
        detector = Mock()
        detector.detect.side_effect = [{"violations": row} for row in rows]
        result = inspect_clip("desk.mp4", len(rows), None, threading.Event(), desk_detector=detector)
        self.assertEqual(result["intervals"], [
            {"start": 2, "end": 4, "reason": "edge_candidate"},
            {"start": 5, "end": 6, "reason": "cell_phone"},
            {"start": 7, "end": 8, "reason": "cell_phone"},
        ])
        self.assertEqual(detector.detect.call_count, len(rows))

    @patch("core.recording_review.cv2.VideoCapture")
    def test_desk_checks_phones_without_looking_for_faces(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.return_value = (True, frame())
        face, detector = Mock(), Mock()
        detector.detect.side_effect = [
            {"violations": [{"type": "book"}]},
            {"violations": [{"type": "cell phone"}]},
            {"violations": [{"type": "cell phone"}]},
            {"violations": []},
        ]
        with TemporaryDirectory() as folder:
            root = Path(folder)
            job = root / "42-desk-5.pending"
            job.write_text("4")
            process_job(job, root, face, threading.Event(), detector=detector)
            self.assertEqual(capture.call_args.args[0], str(root / "42/desk/chunk_000005.mp4"))
            report = json.loads(job.with_suffix(".json").read_text())
            self.assertEqual(report["status"], "review")
            self.assertEqual(report["intervals"], [{"start": 1, "end": 3, "reason": "cell_phone"}])
            face.analyze_continuous.assert_not_called()
            self.assertFalse(job.exists())
            self.assertFalse((root / "42-5.json").exists())

    @patch("core.recording_review.cv2.VideoCapture")
    def test_live_camera_gets_priority_without_starving_recordings(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.return_value = (True, frame())
        analyzer = Mock()
        analyzer.analyze_continuous.return_value = {"has_face": True}
        stopped = Mock()
        stopped.is_set.return_value = False
        stopped.wait.return_value = False
        report = inspect_clip("camera.mp4", 1, analyzer, stopped, review_delay_ms=lambda: 600)
        self.assertEqual(report["status"], "clear")
        stopped.wait.assert_called_once_with(.6)
        analyzer.analyze_continuous.assert_called_once()
        stopped.wait.return_value = True
        self.assertIsNone(inspect_clip("camera.mp4", 1, analyzer, stopped, review_delay_ms=lambda: 600))
        analyzer.analyze_continuous.assert_called_once()

    @patch("core.recording_review.cv2.VideoCapture")
    def test_distinguishes_absence_from_poor_visibility(self, capture):
        video = capture.return_value
        video.get.return_value = 2
        video.retrieve.return_value = (True, frame())
        analyzer = Mock()
        analyzer.analyze_continuous.side_effect = [
            {"has_face": True}, {"quality_reason": "no_face"},
            {"quality_reason": "no_face"}, {"quality_reason": "too_dark"},
            {"quality_reason": "multiple_faces"}, {"has_face": True},
        ]
        report = inspect_clip("camera.mp4", 6, analyzer, threading.Event())
        self.assertEqual(report["samples"], 6)
        self.assertEqual(report["intervals"], [
            {"start": 1, "end": 3, "reason": "no_face"},
            {"start": 3, "end": 4, "reason": "unclear"},
            {"start": 4, "end": 5, "reason": "multiple_faces"},
        ])
        video.release.assert_called_once()

    @patch("core.recording_review.cv2.VideoCapture")
    def test_shutdown_keeps_job_and_truncation_requires_review(self, capture):
        video = capture.return_value
        video.get.return_value = 5
        video.grab.return_value = False
        with TemporaryDirectory() as folder:
            job = Path(folder) / "7-2.pending"
            job.write_text("15")
            stopped = threading.Event()
            stopped.set()
            process_job(job, Path(folder), Mock(), stopped)
            self.assertTrue(job.exists())
            stopped.clear()
            with self.assertLogs("core.recording_review", level="ERROR"):
                process_job(job, Path(folder), Mock(), stopped)
            self.assertFalse(job.exists())
            self.assertEqual(json.loads(job.with_suffix(".json").read_text())["status"], "unavailable")

    @patch("core.recording_review.cv2.VideoCapture")
    def test_vfr_clip_uses_pos_msec_without_drifting_timestamps(self, capture):
        video = capture.return_value
        video.isOpened.return_value = True
        # First 5s at 30 fps (150 frames), next 5s at 15 fps (75 frames).
        timestamps = [i * (1000.0 / 30.0) for i in range(150)]
        timestamps += [5000.0 + i * (1000.0 / 15.0) for i in range(75)]
        state = {"idx": -1}

        def grab():
            state["idx"] += 1
            return state["idx"] < len(timestamps)

        def get(prop):
            if prop == cv2.CAP_PROP_FPS:
                return 30.0
            if prop == cv2.CAP_PROP_POS_MSEC:
                return timestamps[state["idx"]] if 0 <= state["idx"] < len(timestamps) else 0.0
            return 0.0

        video.grab.side_effect = grab
        video.get.side_effect = get
        video.retrieve.return_value = (True, frame())
        detector = Mock()
        detector.detect.side_effect = lambda _: {"violations": [{"type": "cell phone"}]
                                                 if 7500 <= timestamps[state["idx"]] < 9500 else []}
        report = inspect_clip("vfr.mp4", 10.0, None, threading.Event(), desk_detector=detector)
        self.assertEqual(report["status"], "review")
        self.assertEqual(report["intervals"], [{"start": 8, "end": 10, "reason": "cell_phone"}])

    def test_oldest_clip_first_in_each_lane(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for camera in ("", "desk-"):
                for idx, modified in ((1, 200), (2, 100)):
                    path = root / f"1-{camera}{idx}.pending"
                    path.write_text("5")
                    os.utime(path, (modified, modified))
                jobs = _pending_jobs(root, desk=bool(camera))
                self.assertEqual([j.name for j in jobs], [f"1-{camera}2.pending", f"1-{camera}1.pending"])

    def test_pending_jobs_are_partitioned_by_camera(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            cam_old = root / "1-1.pending"
            desk_new = root / "1-desk-1.pending"
            cam_old.write_text("5")
            desk_new.write_text("5")
            os.utime(cam_old, (100, 100))
            os.utime(desk_new, (200, 200))
            self.assertEqual(_pending_jobs(root, desk=True), [desk_new])
            self.assertEqual(_pending_jobs(root, desk=False), [cam_old])

    def test_pending_jobs_interleave_sessions_without_starving_later_cohort(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            for camera in ("", "desk-"):
                for name, modified in (
                    (f"10-{camera}1.pending", 100),
                    (f"10-{camera}2.pending", 110),
                    (f"10-{camera}3.pending", 120),
                    (f"20-{camera}1.pending", 500),
                    (f"20-{camera}2.pending", 510),
                ):
                    path = root / name
                    path.write_text("5")
                    os.utime(path, (modified, modified))
                jobs = _pending_jobs(root, desk=bool(camera))
                self.assertEqual(
                    [j.name for j in jobs],
                    [
                        f"10-{camera}1.pending",
                        f"20-{camera}1.pending",
                        f"10-{camera}2.pending",
                        f"20-{camera}2.pending",
                        f"10-{camera}3.pending",
                    ],
                )
