"""Fast-forward offline AI benchmark runner executing production Inference pipelines."""
from __future__ import annotations

import argparse
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
import time
from unittest.mock import patch

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
INFERENCE_DIR = REPO_ROOT / "Inference"
if str(INFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(INFERENCE_DIR))

from core import outbox  # noqa: E402
from core.audio.pipeline import process_audio  # noqa: E402
from core.recording_review import inspect_clip  # noqa: E402
from core.video.pipeline import InvalidFrame, process_frame  # noqa: E402
from models.audio_analyzer import AudioAnalyzer  # noqa: E402
from models.frame_quality import quality_reason  # noqa: E402

from .composer import ComposedScenario, ScenarioSpec, TimelineComposer  # noqa: E402
from .fetcher import AssetFetcher  # noqa: E402
from .registry import AssetRegistry  # noqa: E402
from .report import build_benchmark_report, write_reports  # noqa: E402
from .scenarios import (  # noqa: E402
    build_adversarial_scenarios,
    build_structured_scenarios,
    generate_random_scenarios,
)
from .scenarios.realistic_load import run_biometric_load_benchmark  # noqa: E402


class _HeuristicLivenessAdapter:
    """Fast Tier-0 deterministic visual adapter using real `frame_quality.quality_reason()`."""
    def __init__(self):
        self._hint: str = ""

    def set_hint(self, asset_id: str) -> None:
        self._hint = asset_id

    def analyze_continuous(self, image: np.ndarray) -> dict:
        q_reason = quality_reason(image)
        if q_reason is not None:
            return {"has_face": False, "quality_reason": q_reason, "violations": [], "yaw": 0.0, "pitch": 0.0}

        hint = self._hint
        if "missing" in hint or "empty" in hint:
            return {
                "has_face": False,
                "quality_reason": "no_face",
                "violations": [{"type": "face_missing", "confidence": 1.0}],
                "yaw": 0.0,
                "pitch": 0.0,
            }
        if "second_person" in hint:
            return {
                "has_face": False,
                "quality_reason": "multiple_faces",
                "violations": [{"type": "multiple_faces", "confidence": 1.0}],
                "yaw": 0.0,
                "pitch": 0.0,
            }
        yaw = 0.34 if "side_camera" in hint else (0.48 if "looking_away" in hint else 0.03)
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


class _HeuristicObjectAdapter:
    def __init__(self):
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
        if "second_person" in hint:
            persons = 2
            violations.append({"type": "extra_person", "confidence": 1.0})
        return {"violations": violations, "person_count": persons}


class _HeuristicIdentityAdapter:
    def __init__(self):
        self._hint: str = ""

    def set_hint(self, asset_id: str) -> None:
        self._hint = asset_id

    def compare(self, reference_bytes: bytes, current_bytes: bytes | np.ndarray, check_spoof: bool = True) -> dict:
        hint = self._hint
        if check_spoof and ("photo_spoof" in hint or "screen_replay" in hint):
            return {"match": False, "distance": None, "threshold": 0.40, "reason": "spoof_suspected"}
        if "p02" in hint or "impostor" in hint:
            return {"match": False, "distance": 0.68, "threshold": 0.40, "reason": "face_mismatch"}
        ref_hash = hashlib.sha256(reference_bytes).hexdigest()[:8]
        return {"match": bool(ref_hash), "distance": 0.14, "threshold": 0.40, "reason": None}


class _SpeechStub:
    available = False


class BenchmarkModels:
    def __init__(self, backend: str = "heuristic"):
        if backend not in ("heuristic", "real"):
            raise ValueError("backend must be 'heuristic' or 'real'")
        self.backend = backend
        self.audio = AudioAnalyzer(aggressiveness=2, threshold_seconds=3.0)
        self.faces_pool = concurrent.futures.ThreadPoolExecutor(max_workers=2)
        if backend == "real":
            from api.deps import get_identity_analyzer, get_liveness_analyzer, get_object_detector

            prev_cwd = Path.cwd()
            try:
                os.chdir(INFERENCE_DIR)
                self.liveness = get_liveness_analyzer()
                self.detector = get_object_detector()
                self.identity = get_identity_analyzer()
            finally:
                os.chdir(prev_cwd)
        else:
            self.liveness = _HeuristicLivenessAdapter()
            self.detector = _HeuristicObjectAdapter()
            self.identity = _HeuristicIdentityAdapter()

    def set_hint(self, asset_id: str) -> None:
        if self.backend == "heuristic":
            self.liveness.set_hint(asset_id)
            self.detector.set_hint(asset_id)
            self.identity.set_hint(asset_id)

    def close(self) -> None:
        self.faces_pool.shutdown(wait=True)


def _read_outbox_episodes(session_id: int) -> list[dict]:
    with outbox.connect() as db:
        rows = db.execute("SELECT payload FROM outbox").fetchall()
    parsed = []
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


def evaluate_scenario(
    composed: ComposedScenario,
    models: BenchmarkModels,
    session_id: int,
    images_dir: Path,
) -> dict:
    spec = composed.spec
    ref_id = f"ref_{session_id}_{spec.id}"
    ref_path = images_dir / "references" / f"{ref_id}.jpg"
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    ref_path.write_bytes(composed.reference_bytes)

    session_ctx = {
        **spec.policy,
        "referenceId": ref_id,
    }

    emitted_by_id: dict[str, dict] = {}
    revision_history: dict[str, int] = {}
    failures: list[str] = []
    latencies_ms: list[float] = []
    identity_checks = 0

    # Merge video & audio events chronologically so virtual clock advances monotonically.
    events: list[tuple[float, str, object]] = []
    for f in composed.frames:
        events.append((float(f.relative_ts), "video", f))
    for a in composed.audio_chunks:
        events.append((float(a.relative_ts), "audio", a))
    events.sort(key=lambda item: (item[0], 0 if item[1] == "video" else 1))

    for ts, kind, payload in events:
        if kind == "video":
            frame_item = payload
            models.set_hint(frame_item.asset_id)
            t0 = time.perf_counter()
            res = process_frame(
                frame_item.jpeg_bytes,
                session_ctx,
                session_id,
                frame_item.relative_ts,
                models.liveness,
                models.detector,
                models.identity,
                models.faces_pool,
                sample_interval=frame_item.sample_interval,
                virtual_now=1_000_000.0 + float(frame_item.relative_ts),
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if res.get("identity_checked"):
                identity_checks += 1
        else:
            audio_item = payload
            process_audio(
                session_id,
                session_ctx,
                audio_item.pcm_bytes,
                audio_item.sample_rate,
                audio_item.relative_ts,
                models.audio,
                _SpeechStub,
            )

        # Snapshot current outbox episodes to capture first_emitted_ts and check revision invariants.
        for ep in _read_outbox_episodes(session_id):
            eid = ep["event_id"]
            prev_rev = revision_history.get(eid, 0)
            if ep["revision"] < prev_rev:
                failures.append(f"Non-monotonic episode revision for {eid}: {ep['revision']} < {prev_rev}")
            revision_history[eid] = ep["revision"]
            if ep["last_observed"] + 1e-6 < ep["start"]:
                failures.append(f"Invalid episode bounds for {eid}: {ep['start']}..{ep['last_observed']}")

            if eid not in emitted_by_id:
                emitted_by_id[eid] = {
                    "event_id": eid,
                    "session": spec.id,
                    "type": ep["type"],
                    "start": ep["start"],
                    "end": ep["last_observed"],
                    "first_emitted_ts": ts,
                    "status": ep["status"],
                }
            else:
                emitted_by_id[eid]["end"] = max(emitted_by_id[eid]["end"], ep["last_observed"])
                emitted_by_id[eid]["status"] = ep["status"]

    desk_review = None
    if composed.desk_clip_path is not None:
        cap = cv2.VideoCapture(str(composed.desk_clip_path))
        fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
        count = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 150.0
        cap.release()
        clip_dur = max(1.0, count / max(fps, 1.0))
        models.set_hint(composed.desk_clip_path.stem)
        desk_review = inspect_clip(
            composed.desk_clip_path,
            clip_dur,
            models.liveness,
            threading.Event(),
            desk_detector=models.detector,
        )

    emitted_cards = list(emitted_by_id.values())
    emitted_types = [c["type"] for c in emitted_cards]
    assertions = spec.expected_assertions

    if "max_emitted_cards" in assertions and len(emitted_cards) > int(assertions["max_emitted_cards"]):
        failures.append(
            f"Expected <= {assertions['max_emitted_cards']} cards, got {len(emitted_cards)} ({emitted_types})"
        )
    if "max_camera_off_center_cards" in assertions:
        coc = sum(1 for t in emitted_types if t == "camera_off_center")
        if coc > int(assertions["max_camera_off_center_cards"]):
            failures.append(f"Expected <= {assertions['max_camera_off_center_cards']} camera_off_center, got {coc}")
    for req_type in assertions.get("require_types", []):
        if req_type not in emitted_types:
            failures.append(f"Missing required observation type '{req_type}' (emitted={emitted_types})")
    for group in assertions.get("require_any_of", []):
        if not any(t in emitted_types for t in group):
            failures.append(f"Missing any of {group} (emitted={emitted_types})")
    for bad_type in assertions.get("forbidden_types", []):
        if bad_type in emitted_types:
            failures.append(f"Forbidden observation type '{bad_type}' was emitted")
    for kind_key, max_cnt in assertions.get("max_cards_for_type", {}).items():
        actual_cnt = sum(1 for t in emitted_types if t == kind_key)
        if actual_cnt > int(max_cnt):
            failures.append(f"Expected <= {max_cnt} card(s) of '{kind_key}', got {actual_cnt}")
    if "max_total_person_cards" in assertions:
        p_cnt = sum(1 for t in emitted_types if t in ("multiple_faces", "extra_person"))
        if p_cnt > int(assertions["max_total_person_cards"]):
            failures.append(f"Expected <= {assertions['max_total_person_cards']} person cards, got {p_cnt}")
    if "expect_paper_changes_min" in assertions:
        changes = len((desk_review or {}).get("paper", {}).get("changes", []))
        if changes < int(assertions["expect_paper_changes_min"]):
            failures.append(f"Expected >= {assertions['expect_paper_changes_min']} paper change(s), got {changes}")
    if "expect_paper_changes_max" in assertions:
        changes = len((desk_review or {}).get("paper", {}).get("changes", []))
        if changes > int(assertions["expect_paper_changes_max"]):
            failures.append(f"Expected <= {assertions['expect_paper_changes_max']} paper change(s), got {changes}")

    return {
        "id": spec.id,
        "category": spec.category,
        "description": spec.description,
        "duration_sec": spec.total_duration_sec,
        "frames_processed": len(composed.frames),
        "audio_chunks_processed": len(composed.audio_chunks),
        "identity_checks": identity_checks,
        "origins_used": sorted(composed.origins_used),
        "schemes_used": sorted(composed.schemes_used),
        "emitted_cards": emitted_cards,
        "truth_intervals": [
            {"session": t.session, "start": t.start, "end": t.end, "type": t.type}
            for t in composed.truth_intervals
        ],
        "desk_review": desk_review,
        "passed": len(failures) == 0,
        "failures": failures,
        "frame_latencies_ms": latencies_ms,
    }


def run_corrupt_input_checks(models: BenchmarkModels, images_dir: Path) -> None:
    """Verify malformed inputs raise InvalidFrame cleanly without wedging workers or SQLite."""
    session_ctx = {"allowSpeech": False, "flagHeadMovement": True, "allowedObjects": [], "referenceId": "none"}
    for bad_bytes in (b"", b"not-a-jpeg", b"\xff\xd8\xff\x00corrupt"):
        try:
            process_frame(
                bad_bytes,
                session_ctx,
                88888,
                0,
                models.liveness,
                models.detector,
                models.identity,
                models.faces_pool,
            )
        except InvalidFrame:
            continue
        raise AssertionError("Corrupt image bytes must raise InvalidFrame")


def run_suite(
    *,
    backend: str = "heuristic",
    suite: str = "all",
    random_sessions: int = 6,
    seed: int = 2026,
    offline_only: bool = False,
    force_synthetic: bool = False,
    include_load: bool = True,
    load_students: int = 4,
    allowed_origins: list[str] | None = None,
    allow_consented_pii: bool = True,
    output_json: Path | None = None,
    output_md: Path | None = None,
) -> dict:
    registry = AssetRegistry.from_file(
        allowed_origins=allowed_origins,
        allow_consented_pii=allow_consented_pii,
    )
    fetcher = AssetFetcher(offline_only=offline_only, force_synthetic=force_synthetic)
    composer = TimelineComposer(registry, fetcher)

    specs: list[ScenarioSpec] = []
    if suite in ("all", "structured"):
        specs.extend(build_structured_scenarios())
    if suite in ("all", "adversarial"):
        specs.extend(build_adversarial_scenarios())
    if suite in ("all", "chaos"):
        specs.extend(generate_random_scenarios(count=random_sessions, seed=seed))

    models = BenchmarkModels(backend=backend)
    try:
        with tempfile.TemporaryDirectory() as tmp_root:
            tmp_path = Path(tmp_root)
            state_db = tmp_path / "observations.sqlite3"
            images_dir = tmp_path / "images"
            images_dir.mkdir(parents=True, exist_ok=True)
            prev_images = os.environ.get("INFERENCE_IMAGES_PATH")
            os.environ["INFERENCE_IMAGES_PATH"] = str(images_dir)
            try:
                with patch.object(outbox, "STATE_PATH", state_db):
                    run_corrupt_input_checks(models, images_dir)
                    results: list[dict] = []
                    for idx, spec in enumerate(specs, start=1):
                        composed = composer.compose(spec, seed=seed + idx)
                        results.append(evaluate_scenario(composed, models, 10000 + idx, images_dir))

                    load_res = None
                    if include_load:
                        base_ref = composer.compose(build_structured_scenarios()[0], seed=seed).reference_bytes
                        for i in range(load_students):
                            rp = images_dir / "references" / f"bench_ref_{90000 + i}.jpg"
                            rp.parent.mkdir(parents=True, exist_ok=True)
                            rp.write_bytes(base_ref)

                        def _run_one(sid: int, ctx: dict, jpg: bytes, ts: int, step: int, vnow: float) -> dict:
                            return process_frame(
                                jpg, ctx, sid, ts,
                                models.liveness, models.detector, models.identity, models.faces_pool,
                                sample_interval=step, virtual_now=vnow,
                            )

                        load_res = run_biometric_load_benchmark(
                            composer, _run_one, students=load_students, duration_sec=15, seed=seed
                        )
            finally:
                if prev_images is None:
                    os.environ.pop("INFERENCE_IMAGES_PATH", None)
                else:
                    os.environ["INFERENCE_IMAGES_PATH"] = prev_images
    finally:
        models.close()

    report = build_benchmark_report(
        backend=backend,
        catalog_sha256=registry.catalog_sha256,
        seed=seed,
        scenario_results=results,
        load_benchmark=load_res,
    )
    if output_json is not None:
        write_reports(report, output_json, output_md)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("heuristic", "real"), default="heuristic")
    parser.add_argument("--suite", choices=("all", "structured", "adversarial", "chaos"), default="all")
    parser.add_argument("--random-sessions", type=int, default=6)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--offline-only", action="store_true")
    parser.add_argument("--force-synthetic", action="store_true")
    parser.add_argument("--no-load", action="store_true")
    parser.add_argument("--load-students", type=int, default=4)
    parser.add_argument("--only-origin", type=str, default="")
    parser.add_argument("--exclude-consented-pii", action="store_true")
    parser.add_argument(
        "--output-json",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "latest_report.json",
    )
    parser.add_argument(
        "--output-md",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "latest_report.md",
    )
    args = parser.parse_args()
    origins = [o.strip() for o in args.only_origin.split(",") if o.strip()] or None

    report = run_suite(
        backend=args.backend,
        suite=args.suite,
        random_sessions=args.random_sessions,
        seed=args.seed,
        offline_only=args.offline_only,
        force_synthetic=args.force_synthetic,
        include_load=not args.no_load,
        load_students=args.load_students,
        allowed_origins=origins,
        allow_consented_pii=not args.exclude_consented_pii,
        output_json=args.output_json,
        output_md=args.output_md,
    )
    print(
        f"[ai_realism] backend={report['backend']} passed={report['scenarios_passed']}/{report['scenarios_total']} "
        f"recall={report['episode_metrics']['overall']['episode_recall']} "
        f"false_cards={report['episode_metrics']['overall']['false_cards']} -> {args.output_md}"
    )


if __name__ == "__main__":
    main()
