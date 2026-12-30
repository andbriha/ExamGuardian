import unittest

from tests.ai_realism.acceptance import qt_media_passed, ravdess_passed


class MediaAcceptance(unittest.TestCase):
    def test_wrong_or_unavailable_identity_cannot_pass_as_rejected(self):
        actors = []
        for index in range(12):
            count = 4 if index >= 10 else 3
            actors.append(dict(actor=index, split="development" if index < 4 else "holdout",
                               match=count, samples=count, mismatch=0, inconclusive=0))
        matrices = {key: dict(pairs=n, rejected=n, false_accept=0, inconclusive=0)
                    for key, n in (("all_12_actors", 132), ("holdout_only", 56))}
        rolls = {key: dict(with_roll_alignment=dict(match=8, mismatch=0)) for key in ("0", "28", "40")}
        rolls["58"] = dict(with_roll_alignment=dict(match=0, mismatch=0), deferred_before_compare=8)
        tilted = {name: {angle: dict(match=8) for angle in ("28", "40")} for name in ("current", "reference")}

        def passes():
            return ravdess_passed(actors, matrices, rolls, tilted)

        self.assertTrue(passes())
        matrices["all_12_actors"].update(rejected=0, inconclusive=132)
        self.assertFalse(passes())
        matrices["all_12_actors"].update(rejected=132, inconclusive=0)
        tilted["reference"]["28"]["match"] = 7
        self.assertFalse(passes())
        tilted["reference"]["28"]["match"] = 8
        rolls["58"]["deferred_before_compare"] = 7
        self.assertFalse(passes())

    def test_qt_requires_telemetry_and_complete_recordings(self):
        def session(score, match, events, phones):
            streams = {name: dict(chunks=1, statuses=["clear"]) for name in ("camera", "desk", "screen")}
            streams["desk"].update(phone_flagged_clips=phones, paper_changes=1)
            return dict(score=score, expected_score=score, identity_checks=1, last_identity_verified_at=match,
                        evidence_status="Delivered", live_violation_types=events,
                        streams=streams, decoded_first_frame_rgb_bytes=640 * 360 * 3)

        pair = [session(100, "2026-01-01T10:00:00Z", [], 0),
                session(0, None, ["identity_uncertain", "voice_activity"], 1)]
        self.assertTrue(qt_media_passed(pair, 1, 0))
        self.assertFalse(qt_media_passed(pair, 1, 1))
        for row, key, value in (
            (pair[0], "identity_checks", 0),
            (pair[0], "last_identity_verified_at", None),
            (pair[1], "last_identity_verified_at", "2026-01-01T10:00:00Z"),
            (pair[0]["streams"]["desk"], "statuses", ["pending"]),
            (pair[0]["streams"]["screen"], "chunks", 0),
            (pair[0]["streams"]["desk"], "paper_changes", 0),
        ):
            with self.subTest(field=key):
                original, row[key] = row[key], value
                self.assertFalse(qt_media_passed(pair, 1, 0))
                row[key] = original
