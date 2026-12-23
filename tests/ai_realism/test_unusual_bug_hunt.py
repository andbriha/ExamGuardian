"""Unusual & adversarial edge-case scenarios that hunt real state-machine bugs in Inference."""
from __future__ import annotations

import concurrent.futures
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
INFERENCE_DIR = REPO_ROOT / "Inference"
if str(INFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(INFERENCE_DIR))

from core import outbox  # noqa: E402
from core.audio.pipeline import process_audio  # noqa: E402
from core.pose_coordinates import evaluate_baseline_pose, update_pose_baseline  # noqa: E402
from core.recording_review import sample_reason  # noqa: E402
from core.video.pipeline import process_frame  # noqa: E402
from models.audio_analyzer import AudioAnalyzer  # noqa: E402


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


class UnusualScenarioBugHuntTests(unittest.TestCase):
    def test_u01_lap_phone_downward_pitch_calibration_poisoning(self):
        """Cheater stares straight down into lap (pitch=+0.34) from t=0..90s right after Gate.
        Must NOT silently calibrate pitch0=+0.34 and emit zero alerts!
        """
        state = {}
        emitted_types: set[str] = set()
        for t in range(90):
            state = update_pose_baseline(state, yaw=0.01, pitch=0.34, capture_time=t)
            for v in evaluate_baseline_pose(0.01, 0.34, state):
                emitted_types.add(v["type"])
        self.assertTrue(
            "looking_down" in emitted_types or "camera_off_center" in emitted_types,
            f"Blind spot! Downward lap stare from t=0 poisoned baseline without any alert: {state}",
        )

    def test_u02_head_sway_warmup_mad_threshold_inflation_attack(self):
        """Cheater sways head ±0.18 during first 60s (under 0.19 threshold) to inflate MAD,
        then turns sharply sideways (yaw=+0.36) to read a second screen. Must still flag looking_away_right!
        """
        state = {}
        for t in range(60):
            yaw = -0.18 if (t % 3 == 0) else (0.18 if (t % 3 == 1) else 0.0)
            state = update_pose_baseline(state, yaw=yaw, pitch=0.0, capture_time=t)
        later = evaluate_baseline_pose(yaw=0.36, pitch=0.0, summary=state)
        self.assertIn(
            "looking_away_right",
            [v["type"] for v in later],
            f"MAD threshold inflation let yaw=0.36 slip through! Frozen baseline: {state}",
        )

    def test_u03_non_frontal_deadzone_impostor_starvation(self):
        """Impostor swaps in at t=20s and keeps head at yaw=0.175 (dead-zone: >=0.16 skips frontal_relative,
        <0.19 avoids looking_away) and chews gum (mouth=0.45) for 130s. Must NOT starve Facenet512 forever!
        """
        jpg = _sharp_test_jpeg()
        cur_ts = [0]
        is_impostor = [False]

        def pose_fn():
            if not is_impostor[0]:
                return {"has_face": True, "quality_reason": None, "yaw": 0.0, "pitch": 0.0, "mouth": 0.05, "eyes_closed": 0.05, "violations": []}
            # Dead-zone yaw=0.175 + gum chewing mouth=0.45
            return {"has_face": True, "quality_reason": None, "yaw": 0.175, "pitch": 0.02, "mouth": 0.45, "eyes_closed": 0.05, "violations": []}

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
                        cur_ts[0] = ts
                        is_impostor[0] = ts >= 20
                        process_frame(
                            jpg, session_ctx, 9003, ts, liveness, detector, identity, pool,
                            sample_interval=1, virtual_now=5_000_000.0 + float(ts),
                        )

                    with outbox.connect() as db:
                        rows = [json.loads(r[0]) for r in db.execute("SELECT payload FROM outbox").fetchall()]
                    types_emitted = [r["violationType"] for r in rows]
                    self.assertIn(
                        "identity_uncertain",
                        types_emitted,
                        f"Impostor evaded periodic identity verification for 140s in non-frontal dead-zone! Alerts: {types_emitted}",
                    )
            finally:
                if prev_img is None:
                    os.environ.pop("INFERENCE_IMAGES_PATH", None)
                else:
                    os.environ["INFERENCE_IMAGES_PATH"] = prev_img

    def test_u04_30ms_framed_integer_ts_audio_jitter_does_not_blind_vad(self):
        """Client sends WebRTC 30ms-aligned ~2s chunks (66*30ms = 1.98s or 67*30ms = 2.01s) with integer
        relative_ts = 0, 2, 4, 6, 8, 10 while student talks nonstop. Must emit voice_activity!
        """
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
                    self.assertIn(
                        "voice_activity",
                        types_emitted,
                        f"Nonstop speech completely missed for chunk_sec={chunk_sec}s with integer relative_ts!",
                    )

    def test_u05_desk_recording_review_accepts_normalized_cell_phone_label(self):
        """Desk clip reviewer must flag both 'cell phone' and normalized 'cell_phone' labels."""
        class _NormPhoneDetector:
            def detect(self, _img):
                return {"violations": [{"type": "cell_phone", "confidence": 0.91}]}

        self.assertEqual(sample_reason(np.zeros((64, 64, 3), np.uint8), None, _NormPhoneDetector()), "cell_phone")


if __name__ == "__main__":
    unittest.main(verbosity=2)
