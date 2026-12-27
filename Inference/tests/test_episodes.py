import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from core import outbox
from core.episodes import advance, observe, face_observations
from core.audio.window import append_audio


class Episodes(unittest.TestCase):
    def candidate(self, kind='cell_phone'):
        return {kind: {'type': kind, 'confidence': .8}}

    def test_sliding_window_opens_objects_at_three_of_six_and_tolerates_blink(self):
        state = {}
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 0), [])
        self.assertEqual(advance(state, {}, {'cell_phone'}, 1), [])
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 2), [])
        self.assertEqual(advance(state, {}, {'cell_phone'}, 3), [])
        first = advance(state, self.candidate(), {'cell_phone'}, 4)[0]
        self.assertEqual(first['metadata']['episode']['samples'], 3)
        self.assertEqual(first['metadata']['episode']['start'], 0)
        self.assertEqual(first['metadata']['episode']['status'], 'observed')

    def test_face_rules_require_four_of_six_and_hysteresis_prevents_fragmentation(self):
        state = {}
        self.assertEqual(advance(state, self.candidate('face_missing'), {'face_missing'}, 0), [])
        self.assertEqual(advance(state, self.candidate('face_missing'), {'face_missing'}, 1), [])
        self.assertEqual(advance(state, {}, {'face_missing'}, 2), [])
        self.assertEqual(advance(state, self.candidate('face_missing'), {'face_missing'}, 3), [])
        first = advance(state, self.candidate('face_missing'), {'face_missing'}, 4)[0]
        self.assertEqual(first['metadata']['episode']['samples'], 4)
        # Brief clear frames inside 10s hysteresis keep the same episode open.
        for tick in range(5, 10):
            self.assertEqual(advance(state, {}, {'face_missing'}, tick), [])
        self.assertEqual(advance(state, self.candidate('face_missing'), {'face_missing'}, 10), [])
        # Ten quiet seconds close the single episode as ended.
        for tick in range(11, 20):
            self.assertEqual(advance(state, {}, {'face_missing'}, tick), [])
        closed = advance(state, {}, {'face_missing'}, 20)[0]
        self.assertEqual(closed['event_id'], first['event_id'])
        self.assertEqual(closed['metadata']['episode']['status'], 'ended')
        self.assertEqual(closed['metadata']['episode']['last_observed'], 10)
        self.assertEqual(closed['metadata']['episode']['samples'], 5)

    def test_sparse_samples_and_closure_keep_one_event(self):
        state = {}
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 0, sample_interval=4), [])
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 4, sample_interval=4), [])
        first = advance(state, self.candidate(), {'cell_phone'}, 8, sample_interval=4)[0]
        self.assertEqual(first['metadata']['episode']['samples'], 3)
        for tick in (12, 16, 20):
            self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, tick, sample_interval=4), [])
        update = advance(state, self.candidate(), {'cell_phone'}, 24, sample_interval=4)[0]
        # With sample_interval=4, close_quiet=10 so ticks 28, 32 stay open, tick 36 closes.
        self.assertEqual(advance(state, {}, {'cell_phone'}, 28, sample_interval=4), [])
        self.assertEqual(advance(state, {}, {'cell_phone'}, 32, sample_interval=4), [])
        closed = advance(state, {}, {'cell_phone'}, 36, sample_interval=4)[0]
        self.assertEqual(first['event_id'], update['event_id'])
        self.assertEqual(first['event_id'], closed['event_id'])
        self.assertEqual(closed['metadata']['episode']['status'], 'ended')
        self.assertGreater(closed['metadata']['episode']['revision'], update['metadata']['episode']['revision'])

    def test_adaptive_six_second_interval_does_not_trigger_coverage_gap(self):
        state = {}
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 0, sample_interval=6), [])
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 6, sample_interval=6), [])
        first = advance(state, self.candidate(), {'cell_phone'}, 12, sample_interval=6)[0]
        self.assertEqual(first['metadata']['episode']['status'], 'observed')
        self.assertEqual(advance(state, {}, {'cell_phone'}, 18, sample_interval=6), [])
        closed = advance(state, {}, {'cell_phone'}, 24, sample_interval=6)[0]
        self.assertEqual(closed['metadata']['episode']['status'], 'ended')

    def test_voice_activity_requires_two_windows_and_camera_off_center_emits_once(self):
        state = {}
        self.assertEqual(advance(state, self.candidate('voice_activity'), {'voice_activity'}, 4), [])
        opened = advance(state, self.candidate('voice_activity'), {'voice_activity'}, 8)[0]
        self.assertEqual(opened['type'], 'voice_activity')
        self.assertEqual(opened['metadata']['episode']['samples'], 2)

        off_center = {'camera_off_center': {'type': 'camera_off_center', 'confidence': 0.0, 'metadata': {'yaw0': -0.3}}}
        first = advance(state, off_center, {'camera_off_center'}, 10)
        self.assertEqual(len(first), 1)
        self.assertEqual(first[0]['type'], 'camera_off_center')
        self.assertEqual(advance(state, off_center, {'camera_off_center'}, 11), [])
        self.assertEqual(advance(state, {}, {'camera_off_center'}, 12), [])
        self.assertEqual(advance(state, off_center, {'camera_off_center'}, 40), [])

    def test_identity_uncertain_uses_identity_interval_window(self):
        state = {}
        self.assertEqual(advance(state, self.candidate('identity_uncertain'), {'identity_uncertain'}, 30, identity_interval=60), [])
        opened = advance(state, self.candidate('identity_uncertain'), {'identity_uncertain'}, 90, identity_interval=60)[0]
        self.assertEqual(opened['type'], 'identity_uncertain')
        self.assertEqual(opened['metadata']['episode']['samples'], 2)

    def test_quality_and_gaps_are_unknown_not_behavior(self):
        bad = face_observations({'quality_reason': 'too_dark', 'violations': [{'type': 'face_missing'}]})
        self.assertEqual([x['type'] for x in bad], ['analysis_unavailable'])
        state = {}
        for tick in (0, 1):
            advance(state, self.candidate(), {'cell_phone'}, tick)
        advance(state, {}, set(), 2, {'cell_phone'})
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 3), [])
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 20), [])

    def test_duplicate_and_out_of_order_frames_do_not_restart_event(self):
        state = {}
        for tick in (0, 1, 2):
            advance(state, self.candidate(), {'cell_phone'}, tick)
        for tick in range(3, 13):
            advance(state, {}, {'cell_phone'}, tick)
        self.assertEqual(advance(state, self.candidate(), {'cell_phone'}, 2), [])
        self.assertNotIn('cell_phone', state)

    def test_technical_quality_needs_ten_seconds(self):
        state = {}
        for tick in range(10):
            self.assertEqual(advance(state, self.candidate('analysis_unavailable'), {'analysis_unavailable'}, tick), [])
        self.assertEqual(len(advance(state, self.candidate('analysis_unavailable'), {'analysis_unavailable'}, 10)), 1)

    def test_state_and_delivery_are_atomic_and_coalesced(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(outbox, 'STATE_PATH', Path(folder) / 'state.db'):
            for tick in (0, 1):
                observe(1, list(self.candidate().values()), tick, {'cell_phone'})

            def fail(_):
                raise OSError('disk full')

            with self.assertRaises(OSError):
                observe(1, list(self.candidate().values()), 2, {'cell_phone'}, evidence_writer=fail)
            event = observe(1, list(self.candidate().values()), 2, {'cell_phone'})[0]
            for tick in range(3, 13):
                observe(1, [], tick, {'cell_phone'})
            with outbox.connect() as db:
                rows = db.execute('SELECT payload FROM outbox').fetchall()
            self.assertEqual(len(rows), 1)
            value = json.loads(rows[0][0])
            self.assertEqual(value['eventId'], event['event_id'])
            self.assertEqual(json.loads(value['metadata'])['episode']['status'], 'ended')


class AudioWindow(unittest.TestCase):
    def test_boundaries_gaps_overlap_and_student_isolation(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(outbox, 'STATE_PATH', Path(folder) / 'state.db'):
            pcm = b'\x01\x00' * 32000
            self.assertEqual(len(append_audio(1, pcm, 16000, 0)[0]), 64000)
            merged = append_audio(1, pcm, 16000, 2)
            self.assertEqual(len(merged[0]), 128000) # 2 + 2 seconds exceed the 3s speech threshold
            self.assertTrue(merged[3])
            self.assertIsNone(append_audio(1, pcm, 16000, 2))
            self.assertEqual(len(append_audio(2, pcm, 16000, 2)[0]), 64000)
            after_gap = append_audio(1, pcm, 16000, 8)
            self.assertFalse(after_gap[3]); self.assertEqual(len(after_gap[0]), 64000)
            for tick in range(10, 26, 2):
                result = append_audio(1, pcm, 16000, tick)
            self.assertEqual(len(result[0]), 320000)

    def test_existing_pcm_survives_cursor_migration(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as folder, patch.object(outbox, "STATE_PATH", Path(folder) / "legacy.db"):
            original = bytes(range(250)) * 640
            db = sqlite3.connect(outbox.STATE_PATH)
            with db:
                db.execute("CREATE TABLE audio_windows(session INTEGER PRIMARY KEY, pcm BLOB, "
                           "rate INTEGER, end REAL, touched REAL)")
                db.execute("INSERT INTO audio_windows VALUES(1, ?, 8000, 10, unixepoch())", (original,))
            db.close()
            incoming = bytes(16000)
            self.assertEqual(append_audio(1, incoming, 8000, 10),
                             (original[16000:] + incoming, 1, 11, True))

    def test_ring_wrap_reopen_gap_and_rate_change(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(outbox, "STATE_PATH", Path(folder) / "state.db"):
            rate = 8000
            expected = b""
            tick = 0
            for i, seconds in enumerate((6, 4, 7, 4, 3, 9, 1, 10, 2)):
                pcm = bytes([i + 1]) * (rate * seconds * 2)
                expected = (expected + pcm)[-rate * 20:]
                actual, start, end, continuous = append_audio(1, pcm, rate, tick)
                tick += seconds
                self.assertEqual(actual, expected)
                self.assertEqual((start, end), (max(0, tick - 10), tick))
                self.assertEqual(continuous, i != 0)
                self.assertIsNone(append_audio(1, pcm, rate, tick - seconds))
            self.assertEqual(append_audio(1, b"x" * 32000, 16000, tick),
                             (b"x" * 32000, tick, tick + 1, False))
            self.assertEqual(append_audio(1, b"y" * 32000, 16000, tick + 3),
                             (b"y" * 32000, tick + 3, tick + 4, False))
