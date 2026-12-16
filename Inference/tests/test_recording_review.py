import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

from core.recording_review import inspect_clip, process_job


class CameraReviewTests(unittest.TestCase):
    @patch("core.recording_review.cv2.VideoCapture")
    def test_desk_checks_phones_without_looking_for_faces(self, capture):
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.return_value = (True, object())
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
        video.retrieve.return_value = (True, object())
        analyzer = Mock()
        analyzer.analyze_continuous.return_value = {"has_face": True}
        stopped = Mock()
        stopped.is_set.return_value = False
        stopped.wait.return_value = False
        report = inspect_clip("camera.mp4", 1, analyzer, stopped, live_busy=lambda: True)
        self.assertEqual(report["status"], "clear")
        self.assertEqual(stopped.wait.call_count, 10)
        analyzer.analyze_continuous.assert_called_once()
        stopped.wait.return_value = True
        self.assertIsNone(inspect_clip("camera.mp4", 1, analyzer, stopped, live_busy=lambda: True))
        analyzer.analyze_continuous.assert_called_once()

    @patch("core.recording_review.cv2.VideoCapture")
    def test_distinguishes_absence_from_poor_visibility(self, capture):
        video = capture.return_value
        video.get.return_value = 2
        video.retrieve.return_value = (True, object())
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
