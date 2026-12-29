import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
import unittest
from unittest.mock import Mock, patch

import cv2
import numpy as np

from core.paired_motion import MotionSamples
from core.recording_review import process_job


def frame(offset):
    data = np.full((240, 320, 3), 60, np.uint8)
    cv2.rectangle(data, (40 + offset, 130), (80 + offset, 210), (210,) * 3, -1)
    return data


def face(pitch):
    return dict(face_box=[.2, .1, .6, .4], has_face=True, pitch=pitch, yaw=.04)


def page(dx=0):
    return Mock(corners=np.float32([[20, 10], [260, 10], [260, 220], [20, 220]]) + dx)


@patch("core.paired_motion.detector")
class MotionTests(unittest.TestCase):
    def test_skips_static_frames_and_load_shedding_cannot_bridge_gaps(self, detector):
        points = np.array([[.3,.6],[.7,.6]])
        detector.return_value.side_effect = [points, points + .06, points + .06]
        m = MotionSamples(False)
        for i in range(7):
            m.observe(frame(12*i), i, face(.21 if i >= 5 else .02), None, False)
        self.assertEqual(detector.return_value.call_count, 3)
        self.assertEqual(m.times["shouldersMoved"], [3])
        self.assertEqual(m.times["headMoved"], [5])
        self.assertEqual(m.times["headLowered"], [6])
        m.observe(frame(100), 9, face(.21), None, True)
        self.assertEqual(m.times["headLowered"], [6])

    def test_static_image_only_runs_each_detector_once(self, detector):
        detector.return_value.return_value = None
        for desk in (True, False):
            tracker = MotionSamples(desk)
            for i in range(12):
                tracker.observe(frame(0),i,face(.1),page(),False)
        self.assertEqual(detector.return_value.call_count, 2)

    def test_only_adjacent_consistent_palm_matches_count(self, detector):
        detector.return_value.side_effect = [[np.array([x,.5])] for x in (.3,.38,.49,.6,.75)]
        m = MotionSamples(True)
        for i in (0,1,2,4,5,6):
            m.observe(frame(14*i), i, None, page(0 if i < 2 else 20), i == 5)
        self.assertEqual(m.times["handMoved"], [1])
        self.assertNotIn(5, m.times["desk"])
        self.assertEqual(m.times["handNearPage"], [0,1,2,4,6])

    def test_occluded_border_jump_keeps_recent_clean_page_and_palm_history(self, detector):
        detector.return_value.side_effect = [[np.array([x, .5])] for x in (.30, .38, .46)]
        clean = page(0)
        clean.recovered = False
        jumped = page(30)
        jumped.recovered = True
        m = MotionSamples(True)
        m.observe(frame(0), 0, None, clean, False)
        m.observe(frame(14), 1, None, jumped, False)
        self.assertEqual(m.times.get("handMoved"), [1])
        self.assertTrue(np.array_equal(m.page[1], clean.corners))
        # Once the clean reference is older than 4s, an occluded outline can re-anchor.
        m.observe(frame(28), 6, None, jumped, False)
        self.assertTrue(np.array_equal(m.page[1], jumped.corners))
        self.assertEqual(m.times.get("handMoved"), [1])

    def test_stationary_angle_needs_a_frontal_reference(self, detector):
        m = MotionSamples(False)
        for i in range(18):
            m.observe(frame(0), i, face(.21), None, True)
        self.assertNotIn("headLowered", m.times)
        for i,pitch in enumerate([.03,.03,.167,.122],18):
            m.observe(frame(0), i, face(pitch), None, True)
        self.assertEqual(m.times["headLowered"], [21])

    def test_one_tilt_and_poor_face_are_not_sustained(self, detector):
        m = MotionSamples(False)
        for i, sample in enumerate([face(.03), face(.21), dict(face(.23), quality_reason="too_dark"), face(.24)]):
            m.observe(frame(i*8), i, sample, None, True)
        detector.assert_not_called()
        self.assertNotIn("headLowered", m.times)

    @patch("core.recording_review.cv2.VideoCapture")
    def test_optional_model_failure_does_not_change_review_or_repeat_face_inference(self, capture, detector):
        detector.side_effect = RuntimeError("Model unavailable")
        video = capture.return_value
        video.get.return_value = 1
        video.retrieve.return_value = (True, frame(0))
        analyzer = Mock()
        analyzer.analyze_continuous.side_effect = [face(.1), {"quality_reason": "no_face"}]
        with TemporaryDirectory() as tmp:
            job = Path(tmp) / "1-1.pending"
            job.write_text('{"paired":true,"duration":2}')
            with self.assertLogs("core.paired_motion", level="ERROR"):
                process_job(job, Path(tmp), analyzer, threading.Event())
            report = json.loads(job.with_suffix(".json").read_text())
        self.assertEqual(analyzer.analyze_continuous.call_count, 2)
        self.assertEqual(report["intervals"], [{"start":1, "end":2, "reason":"no_face"}])
        self.assertEqual(report["status"], "review")
