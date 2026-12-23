"""Pre-exam Gate (identity + pose/expression liveness) simulator driving real `challenges` & `visual.check_frame`."""
from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
from unittest.mock import patch

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
INFERENCE_DIR = REPO_ROOT / "Inference"
if str(INFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(INFERENCE_DIR))

# Prevent `core.verification.challenges` import-time bootstrap from creating `./state/` in repo root
os.environ.setdefault(
    "VERIFICATION_STATE_PATH",
    str(Path(tempfile.gettempdir()) / "examguardian_ai_realism_boot.sqlite3"),
)

from core.config import settings  # noqa: E402
from core.verification import challenges as ver_challenges  # noqa: E402
from core.verification import visual as ver_visual  # noqa: E402
from core.verification_store import state_connection  # noqa: E402
from models.frame_quality import quality_reason  # noqa: E402

from .camera_optics import CameraRig, apply_camera_rig  # noqa: E402
from .perturbations import FramePerturbation, apply_frame_perturbation, encode_jpeg_bytes  # noqa: E402


# Expected server diagnostic reasons for each simulated human failure mode
EXPECTED_GUIDANCE_REASONS: dict[str, set[str]] = {
    "too_dark": {"too_dark"},
    "too_bright": {"too_bright"},
    "too_blurry": {"too_blurry", "quality_paused"},
    "bad_angle": {"look_forward_first"},
    "wrong_direction": {"opposite_direction"},
    "too_quick_flick": {"perform_action", "hold_pose"},
    "frozen_frame": {"fresh_frame_required"},
    "photo_spoof": {"spoof_suspected", "face_mismatch"},
    "screen_replay": {"spoof_suspected", "face_mismatch"},
    "impostor": {"face_mismatch"},
}


@dataclass(frozen=True)
class GateTrySpec:
    try_number: int
    outcome: str  # "pass" or one of EXPECTED_GUIDANCE_REASONS keys
    adjusted_rig: CameraRig | None = None


@dataclass
class GateRunResult:
    student_name: str
    admitted: bool
    attempts_used: int
    time_spent_sec: float
    admission_token: str | None
    rejection_reasons: list[str] = field(default_factory=list)
    guidance_matches: int = 0
    guidance_total: int = 0


class _GateLivenessAdapter:
    """Drives `visual.check_frame` with real `frame_quality` + controlled pose/expression trajectories."""
    def __init__(self, real_liveness=None):
        self._real = real_liveness
        self._pose_override: dict | None = None

    def set_pose_override(self, pose: dict | None) -> None:
        self._pose_override = pose

    def analyze_continuous(self, cur_bytes: bytes | np.ndarray) -> dict:
        img = (
            cur_bytes
            if isinstance(cur_bytes, np.ndarray)
            else cv2.imdecode(np.frombuffer(cur_bytes, np.uint8), cv2.IMREAD_COLOR)
        )
        if img is None:
            return {"has_face": False, "quality_reason": "no_face"}
        q = quality_reason(img)
        if q is not None:
            return {"has_face": False, "quality_reason": q}
        if self._pose_override is not None:
            return {"has_face": True, "quality_reason": None, **self._pose_override}
        if self._real is not None:
            return self._real.analyze_continuous(img)
        return {
            "has_face": True,
            "quality_reason": None,
            "yaw": 0.0,
            "gesture_pitch": 0.0,
            "smile": 0.05,
            "mouth": 0.05,
            "eyes_closed": 0.05,
        }


class _GateIdentityAdapter:
    def __init__(self, real_identity=None):
        self._real = real_identity
        self._mode: str = "genuine"

    def set_mode(self, mode: str) -> None:
        self._mode = mode

    def compare(self, ref_bytes: bytes, cur_bytes: bytes | np.ndarray, check_spoof: bool = True) -> dict:
        if self._mode in ("photo_spoof", "screen_replay") and check_spoof:
            return {"match": False, "distance": None, "threshold": 0.40, "reason": "spoof_suspected"}
        if self._mode == "impostor":
            return {"match": False, "distance": 0.71, "threshold": 0.40, "reason": "face_mismatch"}
        if self._real is not None:
            return self._real.compare(ref_bytes, cur_bytes, check_spoof=check_spoof)
        _ = hashlib.sha256(ref_bytes).digest()
        return {"match": True, "distance": 0.11, "threshold": 0.40, "reason": None}


def _neutral_pose() -> dict:
    return {"yaw": 0.01, "gesture_pitch": 0.01, "smile": 0.05, "mouth": 0.04, "eyes_closed": 0.04}


def _target_pose_for(task: str, wrong_direction: bool = False) -> dict:
    p = _neutral_pose()
    if task == "turn_left":
        p["yaw"] = 0.19 if wrong_direction else -0.20
    elif task == "turn_right":
        p["yaw"] = -0.19 if wrong_direction else 0.20
    elif task == "nod":
        p["gesture_pitch"] = 0.15
    elif task == "look_up":
        p["gesture_pitch"] = -0.15
    elif task == "smile":
        p["smile"] = 0.72
    elif task == "open_mouth":
        p["mouth"] = 0.58
    elif task == "close_eyes":
        p["eyes_closed"] = 0.82
    return p


def _init_verification_db(db_path: Path) -> None:
    with state_connection(db_path, timeout=5) as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS challenges (id TEXT PRIMARY KEY, student TEXT, exam INTEGER, "
            "task TEXT, expires REAL, baseline_yaw REAL, baseline_pitch REAL, last_hash TEXT, "
            "target_since REAL, used INTEGER DEFAULT 0, lobby_start REAL, login_session TEXT, "
            "sequence TEXT, step INTEGER DEFAULT 0, motion TEXT DEFAULT '{}', phrase TEXT, "
            "speech_passed INTEGER DEFAULT 0, audio_buffer BLOB, audio_at REAL DEFAULT 0)"
        )
        db.execute(
            "CREATE TABLE IF NOT EXISTS challenge_frames (challenge TEXT, hash TEXT, PRIMARY KEY(challenge, hash))"
        )


def _unique_jpeg(base_frame: np.ndarray, salt: int) -> bytes:
    # Smooth low-frequency sensor drift shifts 8x8 JPEG DC coefficients without adding high-frequency edges
    # (so `too_blurry`, `too_dark`, and `too_bright` thresholds in `frame_quality.py` remain unaffected).
    h, w = base_frame.shape[:2]
    xs = np.linspace(0.0, 6.283, w, dtype=np.float32)[None, :]
    ys = np.linspace(0.0, 6.283, h, dtype=np.float32)[:, None]
    wave = 4.5 * np.sin(xs + salt * 1.61803) + 3.5 * np.cos(ys + salt * 2.23606)
    f = np.clip(base_frame.astype(np.float32) + wave[:, :, None], 0.0, 255.0).astype(np.uint8)
    return encode_jpeg_bytes(f, quality=85)


def run_student_gate_story(
    *,
    student_id: str,
    student_name: str,
    exam_id: int,
    sequence: list[str],
    tries: list[GateTrySpec],
    base_frame: np.ndarray,
    reference_bytes: bytes,
    initial_rig: CameraRig,
    images_dir: Path,
    verification_db: Path,
    clock_base: float = 2_000_000.0,
) -> GateRunResult:
    _init_verification_db(verification_db)
    (images_dir / f"{student_id}.jpg").write_bytes(reference_bytes)

    prev_key = settings.ai_api_key
    if len(prev_key or "") < 32:
        settings.ai_api_key = "examguardian-realism-gate-signing-key-2026"

    vclock = [clock_base]

    def fake_time() -> float:
        return vclock[0]

    live_adapter = _GateLivenessAdapter()
    id_adapter = _GateIdentityAdapter()
    rig = initial_rig
    reasons: list[str] = []
    guidance_matches = 0
    guidance_total = 0
    admitted = False
    admission_token: str | None = None
    attempts_used = 0
    salt = 1

    try:
        with patch.object(ver_challenges, "STATE_PATH", verification_db), \
             patch.object(ver_visual, "STATE_PATH", verification_db), \
             patch.object(ver_challenges.time, "time", fake_time), \
             patch.object(ver_visual.time, "time", fake_time):

            for try_spec in tries:
                attempts_used += 1
                if try_spec.adjusted_rig is not None:
                    rig = try_spec.adjusted_rig

                challenge_id, _ = ver_challenges.create(student_id, exam_id, sequence, phrase=None)
                rigged_frame = apply_camera_rig(base_frame, rig)
                outcome = try_spec.outcome

                if outcome != "pass":
                    guidance_total += 1
                    id_adapter.set_mode("genuine")
                    live_adapter.set_pose_override(_neutral_pose())

                    if outcome == "too_dark":
                        bad = apply_frame_perturbation(rigged_frame, FramePerturbation("too_dark", 1.3))
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(bad, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 3.2
                    elif outcome == "too_bright":
                        bad = apply_frame_perturbation(rigged_frame, FramePerturbation("too_bright", 1.3))
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(bad, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 3.0
                    elif outcome == "too_blurry":
                        bad = apply_frame_perturbation(rigged_frame, FramePerturbation("motion_blur", 1.5))
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(bad, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 2.8
                    elif outcome == "bad_angle":
                        # Tilted/off-center webcam fails frontal neutral check (|yaw| >= 0.16)
                        angled_yaw = max(0.24, abs(rig.yaw_deg) / 60.0 + abs(rig.pitch_deg) / 80.0)
                        live_adapter.set_pose_override({**_neutral_pose(), "yaw": angled_yaw})
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 3.5
                    elif outcome == "wrong_direction":
                        # 3 neutral frames -> 1 opposite-direction head turn
                        for _ in range(3):
                            row = ver_challenges.active(challenge_id, student_id, sequence[0])
                            ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                            salt += 1
                            vclock[0] += 0.16
                        live_adapter.set_pose_override(_target_pose_for(sequence[0], wrong_direction=True))
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 2.5
                    elif outcome == "too_quick_flick":
                        # 3 neutral frames -> single 0.05s flick (< 0.25s required hold) -> premature return
                        for _ in range(3):
                            row = ver_challenges.active(challenge_id, student_id, sequence[0])
                            ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                            salt += 1
                            vclock[0] += 0.15
                        live_adapter.set_pose_override(_target_pose_for(sequence[0]))
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 0.05
                        live_adapter.set_pose_override(_neutral_pose())
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 2.2
                    elif outcome == "frozen_frame":
                        dup_jpg = _unique_jpeg(rigged_frame, salt)
                        salt += 1
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        ver_visual.check_frame(row, dup_jpg, id_adapter, live_adapter, 0.0)
                        vclock[0] += 0.2
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, dup_jpg, id_adapter, live_adapter, 0.0)
                        vclock[0] += 2.0
                    elif outcome in ("photo_spoof", "screen_replay", "impostor"):
                        id_adapter.set_mode(outcome)
                        row = ver_challenges.active(challenge_id, student_id, sequence[0])
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 3.0
                    else:
                        raise ValueError(f"Unknown gate fail outcome: {outcome}")

                    got_reason = str(res.get("reason") or "")
                    reasons.append(got_reason)
                    if got_reason in EXPECTED_GUIDANCE_REASONS.get(outcome, set()):
                        guidance_matches += 1
                    continue

                # Full passing 3-step liveness sequence (neutral x3 -> hold >=0.25s x4 -> return >=0.25s x4)
                id_adapter.set_mode("genuine")
                res = {}
                for task in sequence:
                    live_adapter.set_pose_override(_neutral_pose())
                    for _ in range(3):
                        row = ver_challenges.active(challenge_id, student_id, task)
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 0.16
                    live_adapter.set_pose_override(_target_pose_for(task))
                    for _ in range(4):
                        row = ver_challenges.active(challenge_id, student_id, task)
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 0.16
                        if res.get("reason") == "return_neutral":
                            break
                    live_adapter.set_pose_override(_neutral_pose())
                    step_done = False
                    for _ in range(4):
                        row = ver_challenges.active(challenge_id, student_id, task)
                        res = ver_visual.check_frame(row, _unique_jpeg(rigged_frame, salt), id_adapter, live_adapter, 0.0)
                        salt += 1
                        vclock[0] += 0.16
                        if res.get("reason") in ("next_action", "Passed"):
                            step_done = True
                            break
                    if not step_done:
                        break

                if res.get("verified") and res.get("admission_token"):
                    admitted = True
                    admission_token = str(res["admission_token"])
                    break
                reasons.append(str(res.get("reason") or "incomplete"))
    finally:
        settings.ai_api_key = prev_key

    return GateRunResult(
        student_name=student_name,
        admitted=admitted,
        attempts_used=attempts_used,
        time_spent_sec=round(vclock[0] - clock_base, 2),
        admission_token=admission_token,
        rejection_reasons=reasons,
        guidance_matches=guidance_matches,
        guidance_total=guidance_total,
    )
