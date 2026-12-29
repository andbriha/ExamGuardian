"""Unit regressions for adversarial pose calibration, biometric scheduling, audio jitter, and desk labels."""
from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

# Ensure import-time SQLite path bootstrap stays in OS temp when running individual test files
os.environ.setdefault(
    "OBSERVATION_STATE_PATH",
    str(Path(tempfile.gettempdir()) / "examguardian_inference_unit_obs.sqlite3"),
)

from core import outbox
from core.audio.pipeline import process_audio
from core.pose_coordinates import evaluate_baseline_pose, update_pose_baseline
from core.recording_review import sample_reason
from core.video.pipeline import process_frame
from models.audio_analyzer import AudioAnalyzer


def _sharp_test_jpeg() -> bytes:
    img = np.full((240, 320, 3), 148, dtype=np.uint8)
    cv2.rectangle(img, (40, 30), (280, 210), (95, 110, 125), 2)
    cv2.circle(img, (160, 110), 45, (165, 185, 215), -1)
    cv2.circle(img, (145, 100), 5, (30, 35, 40), -1)
    cv2.circle(img, (175, 100), 5, (30, 35, 40), -1)
    ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    assert ok
    return buf.tobytes()


class _ScriptedPoseLiveness:
    def __init__(self, fn):
        self._fn = fn

    def analyze_continuous(self, _decoded):
        return self._fn()


class _EmptyDetector:
    def detect(self, _decoded):
        return {"violations": [], "person_count": 1}


class _SpeechStub:
    available = False


def _voiced_pcm_chunk(duration_sec: float, rate: int = 16000) -> bytes:
    """Deterministic harmonic voice signal accepted as speech by WebRTC VAD (mode 2)."""
    n = int(round(duration_sec * rate))
    t = np.arange(n, dtype=np.float64) / rate
    sig = (
        0.38 * np.sin(2 * np.pi * 175.0 * t)
        + 0.26 * np.sin(2 * np.pi * 350.0 * t)
        + 0.16 * np.sin(2 * np.pi * 525.0 * t)
        + 0.09 * np.sin(2 * np.pi * 880.0 * t)
    )
    env = 0.72 + 0.28 * np.sin(2 * np.pi * 4.2 * t)
    pcm = np.clip(sig * env * 15000.0, -32000, 32000).astype(np.int16)
    return pcm.tobytes()


class AdversarialPipelineRegressionTests(unittest.TestCase):
    def test_only_sustained_candidates_need_neural_confirmation(self):
        with patch("models.speech_confirmation.SpeechConfirmation") as confirm:
            analyzer = AudioAnalyzer(confirmation=confirm)
            self.assertFalse(analyzer.analyze(bytes(320000))["violation"])
            confirm.confirms.assert_not_called()
            pcm = _voiced_pcm_chunk(6)
            confirm.confirms.return_value = False
            self.assertIsNone(analyzer.analyze(pcm)["type"])
            confirm.confirms.assert_called_once_with(pcm, 16000, 3.0)
            confirm.confirms.return_value = True
            self.assertEqual(analyzer.analyze(pcm)["type"], "voice_activity")

    def test_permitted_speech_keeps_receipt_without_running_a_detector(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(outbox, "STATE_PATH", Path(tmp) / "speech.db"):
            result = process_audio(252, {"allowSpeech": True}, bytes(64000), 16000, 0, None, None)
            self.assertFalse(result["violation"])
            self.assertEqual(result["window_end"], 2)
            with outbox.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM outbox").fetchone()[0], 0)

    def test_downward_lap_stare_does_not_poison_pitch_baseline(self):
        state = {}
        emitted_types: set[str] = set()
        for t in range(90):
            state = update_pose_baseline(state, yaw=0.01, pitch=0.34, capture_time=t)
            for v in evaluate_baseline_pose(0.01, 0.34, state):
                emitted_types.add(v["type"])
        self.assertTrue(
            "looking_down" in emitted_types or "camera_off_center" in emitted_types,
            f"Downward lap stare from t=0 poisoned baseline without any alert: {state}",
        )

    def test_head_sway_warmup_cannot_inflate_mad_threshold_past_cap(self):
        state = {}
        for t in range(60):
            yaw = -0.18 if (t % 3 == 0) else (0.18 if (t % 3 == 1) else 0.0)
            state = update_pose_baseline(state, yaw=yaw, pitch=0.0, capture_time=t)
        later = evaluate_baseline_pose(yaw=0.36, pitch=0.0, summary=state)
        self.assertIn(
            "looking_away_right",
            [v["type"] for v in later],
            f"MAD threshold inflation let yaw=0.36 slip through: {state}",
        )

    def test_non_frontal_deadzone_does_not_starve_periodic_identity_check(self):
        jpg = _sharp_test_jpeg()
        is_impostor = [False]

        def pose_fn():
            if not is_impostor[0]:
                return {
                    "has_face": True,
                    "quality_reason": None,
                    "yaw": 0.0,
                    "pitch": 0.0,
                    "mouth": 0.05,
                    "eyes_closed": 0.05,
                    "violations": [],
                }
            return {
                "has_face": True,
                "quality_reason": None,
                "yaw": 0.175,
                "pitch": 0.02,
                "mouth": 0.45,
                "eyes_closed": 0.05,
                "violations": [],
            }

        class _IdentityStub:
            def compare(self, _ref, _cur, check_spoof=False):
                if is_impostor[0]:
                    return {"match": False, "distance": 0.68, "reason": "face_mismatch"}
                return {"match": True, "distance": 0.09, "reason": None}

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ref_dir = tmp_path / "references"
            ref_dir.mkdir(parents=True, exist_ok=True)
            (ref_dir / "ref_u03.jpg").write_bytes(jpg)
            prev_img = os.environ.get("INFERENCE_IMAGES_PATH")
            os.environ["INFERENCE_IMAGES_PATH"] = str(tmp_path)
            try:
                with patch.object(outbox, "STATE_PATH", tmp_path / "obs.sqlite3"), \
                     concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                    liveness = _ScriptedPoseLiveness(pose_fn)
                    detector = _EmptyDetector()
                    identity = _IdentityStub()
                    session_ctx = {"flagHeadMovement": True, "allowedObjects": [], "referenceId": "ref_u03"}

                    for ts in range(0, 160):
                        is_impostor[0] = ts >= 20
                        process_frame(
                            jpg,
                            session_ctx,
                            9003,
                            ts,
                            liveness,
                            detector,
                            identity,
                            pool,
                            sample_interval=1,
                            virtual_now=5_000_000.0 + float(ts),
                        )

                    with outbox.connect() as db:
                        rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM outbox").fetchall()]
                    types_emitted = [r["violationType"] for r in rows]
                    self.assertIn("identity_uncertain", types_emitted)
            finally:
                if prev_img is None:
                    os.environ.pop("INFERENCE_IMAGES_PATH", None)
                else:
                    os.environ["INFERENCE_IMAGES_PATH"] = prev_img

    def test_30ms_framed_integer_ts_audio_jitter_does_not_blind_vad(self):
        analyzer = AudioAnalyzer(aggressiveness=2, threshold_seconds=3.0)
        for chunk_sec, sid in ((1.98, 9041), (2.01, 9042)):
            pcm = _voiced_pcm_chunk(chunk_sec, rate=16000)
            with tempfile.TemporaryDirectory() as tmp:
                with patch.object(outbox, "STATE_PATH", Path(tmp) / "audio_obs.sqlite3"):
                    for tick in (0, 2, 4, 6, 8, 10, 12):
                        process_audio(sid, {"allowSpeech": False}, pcm, 16000, tick, analyzer, _SpeechStub)
                    with outbox.connect() as db:
                        rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM outbox").fetchall()]
                    types_emitted = [r["violationType"] for r in rows]
                    self.assertIn("voice_activity", types_emitted)

    def test_desk_recording_review_accepts_normalized_cell_phone_label(self):
        class _NormPhoneDetector:
            def detect(self, _img):
                return {"violations": [{"type": "cell_phone", "confidence": 0.91}]}

        self.assertEqual(sample_reason(np.zeros((64, 64, 3), np.uint8), None, _NormPhoneDetector()), "cell_phone")


if __name__ == "__main__":
    unittest.main(verbosity=2)
