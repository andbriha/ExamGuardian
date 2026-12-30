"""Shared hermetic Inference runtime, sandbox, model adapters, and outbox tracker for AI benchmarks."""
from __future__ import annotations

import concurrent.futures
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from typing import Iterator
from unittest.mock import patch

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
INFERENCE_DIR = REPO_ROOT / "Inference"
if str(INFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(INFERENCE_DIR))

# Ensure import-time SQLite path constants inside Inference never create `./state/` in repo root
_BOOT_TMP = Path(tempfile.gettempdir())
os.environ.setdefault("OBSERVATION_STATE_PATH", str(_BOOT_TMP / "examguardian_ai_realism_obs_boot.sqlite3"))
os.environ.setdefault("VERIFICATION_STATE_PATH", str(_BOOT_TMP / "examguardian_ai_realism_ver_boot.sqlite3"))

from core.verification_store import state_connection  # noqa: E402
from core import outbox  # noqa: E402
from core.recording_review import inspect_clip  # noqa: E402
from core.verification import challenges as ver_challenges  # noqa: E402
from core.verification import visual as ver_visual  # noqa: E402
from models.audio_analyzer import AudioAnalyzer  # noqa: E402
from models.frame_quality import quality_reason  # noqa: E402


# All offline pipelines use the same clock for check-in, retention and frame timestamps.
REPLAY_START = 1_000_000.0


class NoTranscriptSpeechStub:
    """Offline zero-cost speech-to-text stub when evaluating pure WebRTC VAD episodes."""
    available = False


class HeuristicLivenessAdapter:
    """Fast Tier-0 deterministic visual adapter using production `frame_quality.quality_reason()`."""
    def __init__(self) -> None:
        self._hint: str = ""

    def set_hint(self, asset_id: str) -> None:
        self._hint = asset_id

    def analyze_continuous(self, image: np.ndarray) -> dict:
        q_reason = quality_reason(image)
        if q_reason is not None:
            return {"has_face": False, "quality_reason": q_reason, "violations": [], "yaw": 0.0, "pitch": 0.0}

        hint = self._hint
        if "missing" in hint or "empty" in hint or "pen_drop" in hint:
            return {
                "has_face": False,
                "quality_reason": "no_face",
                "violations": [{"type": "face_missing", "confidence": 1.0}],
                "yaw": 0.0,
                "pitch": 0.0,
            }
        if "second_person" in hint or "two_people" in hint:
            return {
                "has_face": False,
                "quality_reason": "multiple_faces",
                "violations": [{"type": "multiple_faces", "confidence": 1.0}],
                "yaw": 0.0,
                "pitch": 0.0,
            }
        yaw = 0.34 if "side_camera" in hint else (0.48 if ("looking_away" in hint or "head_turn" in hint) else 0.03)
        pitch = 0.38 if "looking_down" in hint else 0.02
        return {
            "has_face": True,
            "quality_reason": None,
            "violations": [],
            "yaw": yaw,
            "pitch": pitch,
            "eyes_closed": 0.05,
            "mouth": 0.05,
        }


class HeuristicObjectAdapter:
    def __init__(self) -> None:
        self._hint: str = ""

    def set_hint(self, asset_id: str) -> None:
        self._hint = asset_id

    def detect(self, image_bytes: bytes | np.ndarray) -> dict:
        hint = self._hint
        violations: list[dict] = []
        persons = 1 if "missing" not in hint else 0
        if "phone" in hint:
            violations.append({"type": "cell phone", "confidence": 0.88, "bbox": [438.0, 248.0, 516.0, 396.0]})
        if "book" in hint:
            violations.append({"type": "book", "confidence": 0.82, "bbox": [130.0, 325.0, 300.0, 450.0]})
        if "laptop" in hint:
            violations.append({"type": "laptop", "confidence": 0.86, "bbox": [120.0, 210.0, 420.0, 430.0]})
        if "second_person" in hint or "two_people" in hint:
            persons = 2
            violations.append({"type": "extra_person", "confidence": 1.0})
        return {"violations": violations, "person_count": persons}


class HeuristicIdentityAdapter:
    def __init__(self) -> None:
        self._hint: str = ""

    def set_hint(self, asset_id: str) -> None:
        self._hint = asset_id

    def compare(self, reference_bytes: bytes, current_bytes: bytes | np.ndarray, check_spoof: bool = True, *, alignment=None) -> dict:
        hint = self._hint
        if check_spoof and ("photo_spoof" in hint or "screen_replay" in hint):
            return {"match": False, "distance": None, "threshold": 0.40, "reason": "spoof_suspected"}
        if "p02" in hint or "impostor" in hint:
            return {"match": False, "distance": 0.68, "threshold": 0.40, "reason": "face_mismatch"}
        ref_hash = hashlib.sha256(reference_bytes).hexdigest()[:8]
        return {"match": bool(ref_hash), "distance": 0.14, "threshold": 0.40, "reason": None}


class BenchmarkModels:
    """Unified model bundle switching cleanly between Tier-0 heuristic adapters and live neural weights."""
    def __init__(self, backend: str = "heuristic") -> None:
        if backend not in ("heuristic", "real"):
            raise ValueError("backend must be 'heuristic' or 'real'")
        self.backend = backend
        self.audio = AudioAnalyzer(aggressiveness=2, threshold_seconds=3.0)
        self.faces_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        if backend == "real":
            from api.deps import get_audio_analyzer, get_identity_analyzer, get_liveness_analyzer, get_object_detector
            self.audio = get_audio_analyzer()

            prev_cwd = Path.cwd()
            try:
                os.chdir(INFERENCE_DIR)
                self.liveness = get_liveness_analyzer()
                self.detector = get_object_detector()
                self.identity = get_identity_analyzer()
            finally:
                os.chdir(prev_cwd)
        else:
            self.liveness = HeuristicLivenessAdapter()
            self.detector = HeuristicObjectAdapter()
            self.identity = HeuristicIdentityAdapter()

    def set_hint(self, asset_id: str) -> None:
        if self.backend == "heuristic":
            self.liveness.set_hint(asset_id)
            self.detector.set_hint(asset_id)
            self.identity.set_hint(asset_id)

    def close(self) -> None:
        self.faces_pool.shutdown(wait=True)

    def __enter__(self) -> "BenchmarkModels":
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()


@dataclass(frozen=True)
class InferenceSandboxPaths:
    root: Path
    images_dir: Path
    references_dir: Path
    observations_db: Path
    verification_db: Path

    def register_reference(self, key: str, data: bytes) -> None:
        """Seed the same short-lived retention record as a completed check-in."""
        with state_connection(self.verification_db, timeout=5) as db:
            db.execute("INSERT OR REPLACE INTO reference_cleanup(id, delete_after) VALUES (?, ?)",
                       (key, REPLAY_START + 9 * 3600))
        (self.references_dir / f"{key}.jpg").write_bytes(data)


@contextmanager
def inference_sandbox() -> Iterator[InferenceSandboxPaths]:
    """Hermetic temporary SQLite + reference-image environment for Inference pipeline runs."""
    with tempfile.TemporaryDirectory(prefix="eg_ai_realism_") as tmp_dir:
        root = Path(tmp_dir)
        images_dir = root / "images"
        references_dir = images_dir / "references"
        references_dir.mkdir(parents=True, exist_ok=True)
        observations_db = root / "observations.sqlite3"
        verification_db = root / "verification.sqlite3"

        ver_challenges.initialize_state(verification_db)
        prev_images = os.environ.get("INFERENCE_IMAGES_PATH")
        os.environ["INFERENCE_IMAGES_PATH"] = str(images_dir)
        try:
            with patch.object(outbox, "STATE_PATH", observations_db), \
                 patch.object(ver_challenges, "STATE_PATH", verification_db), \
                 patch.object(ver_visual, "STATE_PATH", verification_db):
                yield InferenceSandboxPaths(
                    root=root,
                    images_dir=images_dir,
                    references_dir=references_dir,
                    observations_db=observations_db,
                    verification_db=verification_db,
                )
        finally:
            if prev_images is None:
                os.environ.pop("INFERENCE_IMAGES_PATH", None)
            else:
                os.environ["INFERENCE_IMAGES_PATH"] = prev_images


def read_outbox_episodes(session_id: int) -> list[dict]:
    """Read all durable observation episodes queued in SQLite outbox for `session_id`."""
    with outbox.connect() as db:
        rows = db.execute("SELECT payload FROM outbox").fetchall()
    parsed: list[dict] = []
    for (raw,) in rows:
        payload = json.loads(raw)
        if int(payload.get("examSessionId", -1)) != session_id:
            continue
        meta = json.loads(payload.get("metadata") or "{}")
        ep = meta.get("episode") or {}
        parsed.append({
            "event_id": payload["eventId"],
            "type": payload["violationType"],
            "relative_ts": payload["relativeTimestampSeconds"],
            "revision": int(ep.get("revision", 1)),
            "start": float(ep.get("start", payload["relativeTimestampSeconds"])),
            "last_observed": float(ep.get("last_observed", payload["relativeTimestampSeconds"])),
            "status": ep.get("status", "observed"),
        })
    return parsed


class OutboxEpisodeTracker:
    """Tracks episode cards across virtual ticks and verifies monotonic revision & timestamp bounds."""
    def __init__(self, session_id: int, session_label: str) -> None:
        self.session_id = session_id
        self.session_label = session_label
        self.emitted_by_id: dict[str, dict] = {}
        self.revision_history: dict[str, int] = {}
        self.invariant_failures: list[str] = []

    def poll(self, current_ts: float) -> None:
        for ep in read_outbox_episodes(self.session_id):
            eid = ep["event_id"]
            prev_rev = self.revision_history.get(eid, 0)
            if ep["revision"] < prev_rev:
                self.invariant_failures.append(
                    f"Non-monotonic episode revision for {eid}: {ep['revision']} < {prev_rev}"
                )
            self.revision_history[eid] = ep["revision"]
            if ep["last_observed"] + 1e-6 < ep["start"]:
                self.invariant_failures.append(
                    f"Invalid episode bounds for {eid}: {ep['start']}..{ep['last_observed']}"
                )

            if eid not in self.emitted_by_id:
                self.emitted_by_id[eid] = {
                    "event_id": eid,
                    "session": self.session_label,
                    "type": ep["type"],
                    "start": ep["start"],
                    "end": ep["last_observed"],
                    "first_emitted_ts": float(current_ts),
                    "status": ep["status"],
                }
            else:
                self.emitted_by_id[eid]["end"] = max(self.emitted_by_id[eid]["end"], ep["last_observed"])
                self.emitted_by_id[eid]["status"] = ep["status"]

    def cards(self) -> list[dict]:
        return list(self.emitted_by_id.values())


def inspect_desk_clip(clip_path: Path, models: BenchmarkModels) -> dict:
    """Run post-exam `inspect_clip` + `PaperReview` on a recorded second-camera MP4 chunk."""
    cap = cv2.VideoCapture(str(clip_path))
    fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
    count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 150.0
    cap.release()
    clip_dur = max(1.0, count / max(fps, 1.0))
    models.set_hint(clip_path.stem)
    return inspect_clip(
        clip_path,
        clip_dur,
        models.liveness,
        threading.Event(),
        desk_detector=models.detector,
    )
