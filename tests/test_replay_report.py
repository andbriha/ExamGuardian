"""Fast checks for replay scoring. Does not start Docker or open camera devices."""

from collections import Counter
import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
import unittest
from types import SimpleNamespace

from replay_media import face_scene, FACES, SCENES
from replay_report import check_replay, score_live, coverage_by_minute, score_recordings


class ReplayScoringTests(unittest.TestCase):
    def setUp(self):
        self.student = SimpleNamespace(sid=17, i=0, frames=[])
        self.events = []

    def event(self, name, timestamp, metadata=None):
        self.events.append(
            dict(
                examSessionId=17,
                violationType=name,
                relativeTimestampSeconds=timestamp,
                metadata=json.dumps(metadata or {}),
            )
        )

    def score(self):
        return score_live([self.student], 4, lambda _: self.events)["live"]

    def test_half_open_windows_and_duplicates(self):
        self.event("face_missing", 80)
        self.event("extra_person", 145)
        self.event("multiple_faces", 146)
        self.event("cell_phone", 220)
        rows = self.score()
        self.assertEqual(rows["absence"]["outsideWindow"], 1)
        self.assertEqual(rows["absence"]["missWithTooFewFrames"], 1)
        self.assertEqual(rows["second_person"]["hit"], 1)
        self.assertEqual(rows["front_phone"]["hit"], 1)

    def test_voice_uses_episode_start_and_counts_noisy_minutes_once(self):
        self.event("voice_activity", 39, {"episode": {"start": 15}})
        self.event("voice_activity", 145)
        self.event("voice_activity", 150)
        voice = self.score()["voice"]
        self.assertEqual(voice["expected"], 2)
        self.assertEqual(voice["hit"], 1)
        self.assertEqual(voice["miss"], 1)
        self.assertEqual(voice["falsePositiveMinutes"], 1)

    def test_rejects_cross_session_events(self):
        self.event("face_missing", 70)
        self.events[0]["examSessionId"] = 18
        with self.assertRaises(AssertionError):
            self.score()

    def test_files_and_reviews_are_checked_separately(self):
        self.student.hashes = {
            (stream, 0): hashlib.sha256(stream.encode()).hexdigest()
            for stream in ("camera", "desk", "screen")
        }

        def read(path):
            if path.startswith("/api/"):
                stream = path.split("=")[1]
                review = (
                    {"status": "pending"}
                    if stream == "desk"
                    else {"status": "clear", "samples": 60, "intervals": [], "motion": {"face": [1, 2]}}
                )
                return [dict(chunkIndex=1, url=stream, cameraReview=review)]
            return path.encode()

        with ThreadPoolExecutor(1) as pool:
            scores = score_recordings([self.student], 1, read, pool)
            self.assertEqual(scores["verified"], 3)
            self.assertEqual(scores["camera_samples"], 60)
            self.assertEqual(scores["camera_motionClips"], 1)
            self.assertEqual(scores["face_cues"], 2)
            self.assertEqual(scores["desk_motionClips"], 0)
            self.assertEqual(scores["desk_pending"], 1)
            self.assertEqual(scores["clean_clips"], 0)
            self.student.hashes["desk", 0] = self.student.hashes["camera", 0]
            with self.assertRaises(AssertionError):
                score_recordings([self.student], 1, read, pool)

    def test_pending_footage_does_not_pass_as_clean(self):
        self.student.errors = Counter()
        scores = Counter(camera_samples=60, desk_pending=1)
        with self.assertRaisesRegex(AssertionError, "desk review backlog"):
            check_replay([self.student], 1, {"live": {}}, scores, [{"matches": 1}])

    def test_reports_independent_failures_together(self):
        self.student.errors = Counter({"frame-429": 1})
        scores = Counter(camera_samples=60, desk_samples=60, phone_clips=1, shadow_paperChanges=1)
        with self.assertRaisesRegex(AssertionError, "rejected requests.*identity.*phone.*paper"):
            check_replay([self.student], 1, {"live": {}}, scores, [])

    def test_clean_replay_with_complete_coverage(self):
        self.student.errors = Counter()
        scores = Counter(camera_samples=60, desk_samples=60, writing_clips=1, writing_paperChanges=12,
                         camera_clear=1, desk_clear=1, camera_motionClips=1, desk_motionClips=1)
        check_replay([self.student], 1, {"live": {"voice": Counter(hit=1)}}, scores, [{"matches": 1}])

    def test_lost_reference_fails_even_after_a_successful_match(self):
        self.student.errors = Counter()
        with self.assertRaisesRegex(AssertionError, "identity coverage"):
            check_replay([self.student], 1, {"live": {}}, Counter(),
                         [{"matches": 1, "reference_missing": 1}])

    def test_completed_review_requires_motion_and_no_hands_in_empty_desk_scenes(self):
        self.student.errors = Counter()
        scores = Counter(camera_samples=60, desk_samples=60, camera_clear=1, desk_review=1,
                         desk_motionClips=1, handMoved_cues=2)
        with self.assertRaisesRegex(AssertionError, "camera missing paired review.*spurious hand movement"):
            check_replay([self.student], 1, {"live": {}}, scores, [{"matches": 1}])

    def test_counts_empty_seats_and_boundary_frames(self):
        self.student.frames = [0, 59, 60]
        other = SimpleNamespace(frames=[60])
        self.assertEqual(
            coverage_by_minute([self.student, other], 2),
            [
                dict(minimum=0, maximum=2, processed=2, noFrames=1),
                dict(minimum=1, maximum=1, processed=2, noFrames=0),
            ],
        )

    def test_scene_changes_at_script_boundaries(self):
        for mode, (name, start, end) in enumerate(SCENES, 1):
            self.assertEqual(face_scene(0, mode, start - 1)[0], FACES[0])
            self.assertEqual(face_scene(0, mode, start), (name, 0))
            self.assertEqual(face_scene(0, mode, end)[0], FACES[0])
