import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import cv2 as cv
import numpy as np

from core.paper_review import PaperReview
from core.recording_review import process_job


def desk(written=False, shift=0, covered=False):
    frame = np.full((540, 720, 3), 65, np.uint8)
    cv.rectangle(frame, (180 + shift, 30), (530 + shift, 490), (230,) * 3, -1)
    cv.putText(frame, "Q1", (220 + shift, 100), cv.FONT_HERSHEY_SIMPLEX, 1, (40,) * 3, 2)
    if written:
        cv.putText(frame, "x = 3", (240 + shift, 180), cv.FONT_HERSHEY_SIMPLEX, 1, (40,) * 3, 2)
    if covered:
        cv.circle(frame, (340, 240), 80, (90,) * 3, -1)
    return frame


class PaperTests(unittest.TestCase):
    def test_desk_disturbances(self):
        base, written = desk(), desk(True)
        shadow = base.copy()
        shadow[200:310, 220:470] = 178
        soft = base.copy()
        soft[140:400, 200:510] = cv.GaussianBlur(shadow, (41, 41), 10)[140:400, 200:510]
        # A hard shadow can make part of the page look like the desktop.
        clipped = base.copy()
        clipped[:, 415:] //= 2
        hands = []
        for offset in (0, 3, 12):
            hand = base.copy()
            cv.ellipse(hand, (340 + offset, 250), (65, 52), 0, 0, 360, (145, 175, 209), -1)
            for y in range(210, 290, 18):
                cv.line(hand, (350 + offset, y), (450 + offset, y), (145, 175, 209), 14)
            hands.append(hand)
        moved = cv.warpAffine(base, cv.getRotationMatrix2D((355, 260), 6, .91), (720, 540))
        turning = base.copy()
        turning[:, 310:] = 65
        replaced = written.copy()
        replaced[50:120, 200:300] = 230
        cv.putText(replaced, "Q2", (290, 100), cv.FONT_HERSHEY_SIMPLEX, 1, (40,) * 3, 2)
        for name, frames in {
            "hard shadow": [shadow] * 3,
            "soft shadow": [soft] * 3,
            "partial shadow": [clipped] * 2,
            "moving hand": hands,
            "shift and rotation": [desk(shift=70), moved, moved],
            "different page": [replaced] * 2,
            "page turn": [turning, written, written],
            "folded page": [turning, turning, written, written],
            "hand at rest": [hands[0]] * 3,
            "global dimming": [cv.convertScaleAbs(base, alpha=.78)] * 3,
            "single bad frame": [base],
        }.items():
            for compressed in (False, True):
                with self.subTest(name=name, compressed=compressed):
                    self.check_disturbance(name, frames, compressed, base, written)

    def check_disturbance(self, name, frames, compressed, base, written):
        review = PaperReview()
        initial = written if name == "single bad frame" else base
        sequence = [initial, *frames, initial, initial]
        for i, frame in enumerate(sequence):
            if compressed:
                _, data = cv.imencode(".jpg", frame, [cv.IMWRITE_JPEG_QUALITY, 65])
                frame = cv.imdecode(data, cv.IMREAD_COLOR)
            review.observe(frame, i)
        self.assertEqual(review.changes, [])
    def test_writing_after_turn_and_in_dim_light(self):
        for intensity in (40, 120, 165):
            with self.subTest(intensity=intensity):
                blank = desk()
                folded = blank.copy()
                folded[:, 310:] = 65
                marked = blank.copy()
                cv.putText(marked, "x = 3", (240, 180), cv.FONT_HERSHEY_SIMPLEX, 1, (intensity,) * 3, 2)
                review = PaperReview()
                for i, frame in enumerate([desk(True), folded, blank, blank, marked, marked]):
                    review.observe(cv.convertScaleAbs(frame, alpha=.85), i)
                self.assertEqual(review.changes, [{"before": 3, "after": 4}])

    def test_new_writing_after_hand_or_shift(self):
        for before, disturbance in enumerate([desk(covered=True), desk(shift=60)]):
            review = PaperReview()
            for i, frame in enumerate([desk(), disturbance, desk(True, 60), desk(True, 62)]):
                review.observe(frame, i)
            self.assertEqual(review.changes, [{"before": before, "after": 2}])

    def test_brief_change_motion_and_obstruction(self):
        paper = PaperReview()
        for i, frame in enumerate([desk(), desk(shift=16), desk(True), desk(),
                                   desk(covered=True), desk(shift=260), desk()]):
            paper.observe(frame, i)
        self.assertEqual(paper.report(), {"visibleSamples": 5, "comparisons": 4, "changes": []})

    def test_loss_of_view_resets_reference(self):
        paper = PaperReview()
        for i, frame in enumerate([desk()] + [desk(covered=True)] * 5 + [desk(True)] * 2):
            paper.observe(frame, i)
        self.assertEqual(paper.report()["changes"], [])

    def test_recorded_clip_and_phone_review_are_independent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            folder = root / "42" / "desk"
            folder.mkdir(parents=True)
            clip = folder / "chunk_000001.mp4"
            writer = cv.VideoWriter(str(clip), cv.VideoWriter_fourcc(*"mp4v"), 10, (720, 540))
            self.assertTrue(writer.isOpened())
            try:
                for i in range(50):
                    writer.write(desk(written=i >= 20, shift=i // 10))
            finally:
                writer.release()

            def review(phone):
                job = root / "42-desk-1.pending"
                job.write_text("5")
                detector = Mock()
                detector.detect.return_value = {"violations": [{"type": "cell phone"}] if phone else []}
                process_job(job, root, None, threading.Event(), detector=detector)
                self.assertEqual(detector.detect.call_count, 5)
                return json.loads(job.with_suffix(".json").read_text())

            result = review(False)
            self.assertEqual(result["status"], "clear")
            self.assertEqual(result["intervals"], [])
            self.assertEqual(result["paper"]["changes"], [{"before": 1, "after": 2}])
            with patch("core.recording_review.PaperReview.observe", side_effect=RuntimeError):
                with self.assertLogs("core.recording_review", level="ERROR"):
                    result = review(True)
            self.assertEqual(result["status"], "review")
            self.assertNotIn("paper", result)
            self.assertEqual(result["intervals"], [{"start": 0, "end": 5, "reason": "cell_phone"}])

    def test_thick_strokes_and_narrow_fingers_on_a_partly_hidden_page(self):
        base = desk()
        cv.ellipse(base, (180, 260), (48, 34), 0, 0, 360, (120, 165, 220), -1)
        # Draw the strokes directly so the test is independent of font rasterization.
        marked = base.copy()
        fingers = base.copy()
        for x in (310, 346, 382):
            cv.line(marked, (x, 285), (x, 310), (35,) * 3, 6)
            cv.line(marked, (x - 12, 297), (x + 12, 297), (35,) * 3, 6)
            cv.line(fingers, (x, 285), (x, 350), (120, 165, 220), 6)

        for name, frame, expected in (
            ("ink", marked, [{"before": 0, "after": 1}]),
            ("fingers", fingers, []),
        ):
            with self.subTest(name=name):
                review = PaperReview()
                for second, image in enumerate([base, frame, frame]):
                    review.observe(image, second)
                    self.assertTrue(review.recovered)
                self.assertEqual(review.compared, 2)
                self.assertEqual(review.changes, expected)

    def test_tilted_and_edge_occluded_sheet_recovers_outline_without_false_marks(self):
        def tilted_sheet(old_ink=False, new_ink=False, hand_shift=None):
            img = np.full((540, 720, 3), (55, 80, 115), np.uint8)
            pts = np.int32([[210, 45], [520, 75], [545, 470], [175, 450]])
            cv.fillConvexPoly(img, pts, (235, 235, 235))
            cv.putText(img, "Q1", (260, 130), cv.FONT_HERSHEY_SIMPLEX, 1, (35, 35, 35), 2)
            if old_ink:
                cv.putText(img, "a=1", (215, 265), cv.FONT_HERSHEY_SIMPLEX, 0.9, (35, 35, 35), 2)
            if new_ink:
                cv.putText(img, "y = 7", (330, 340), cv.FONT_HERSHEY_SIMPLEX, 1, (30, 30, 30), 2)
            if hand_shift is not None:
                cv.ellipse(img, (195 + hand_shift, 260), (48, 34), 0, 0, 360, (120, 165, 220), -1)
            return img

        review = PaperReview()
        # Frame 0: clear tilted sheet with existing ink; frames 1-2: hand covers left border & old ink;
        # frames 3-4: hand lifts away, uncovering old ink -> must NOT trigger a new-writing change.
        for sec, frame in enumerate([
            tilted_sheet(old_ink=True),
            tilted_sheet(old_ink=True, hand_shift=0),
            tilted_sheet(old_ink=True, hand_shift=6),
            tilted_sheet(old_ink=True),
            tilted_sheet(old_ink=True),
        ]):
            review.observe(frame, sec)
            self.assertIsNotNone(review.corners, f"Expected outline at {sec}s")
        self.assertFalse(review.recovered)
        self.assertEqual(review.changes, [])

        # Frames 5-6: new ink appears on the uncovered region while the hand rests on the left border.
        review.observe(tilted_sheet(old_ink=True, new_ink=True, hand_shift=0), 5)
        self.assertTrue(review.recovered)
        review.observe(tilted_sheet(old_ink=True, new_ink=True, hand_shift=0), 6)
        self.assertEqual(review.changes, [{"before": 4, "after": 5}])
