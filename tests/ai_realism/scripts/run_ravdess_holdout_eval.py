"""Fixed 12-actor biometric & head-roll evaluation on RAVDESS speech videos.

Splits actors strictly into `development` (01..04) and regression `holdout` (05..12).
Media clips stay in `.cache/ai_realism/ravdess_speech/` outside Git (RAVDESS CC BY-NC-SA 4.0,
speech-only video without audio, local non-commercial evaluation).
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
INFERENCE_DIR = REPO_ROOT / "Inference"
for _p in (str(REPO_ROOT), str(INFERENCE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from core.face_alignment import alignment_for, compare_frame  # noqa: E402
from core.pose_coordinates import identity_pose_ready  # noqa: E402
from models.identity_analyzer import IdentityAnalyzer  # noqa: E402
from models.liveness_analyzer import LivenessAnalyzer  # noqa: E402
from tests.ai_realism.acceptance import ravdess_passed
from tests.ai_realism.video_samples import encode_jpeg, sample_video_1fps
from tests.ai_realism.ravdess import DEFAULT_CACHE_DIR, MANIFEST_PATH, ensure_ravdess_clip

DEFAULT_OUT_DIR = REPO_ROOT / "tests" / "ai_realism" / "results" / "ravdess_holdout"


def rotate_frame(frame, degrees):
    if not degrees:
        return frame
    h, w = frame.shape[:2]
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), degrees, 1.0)
    return cv2.warpAffine(frame, matrix, (w, h), borderMode=cv2.BORDER_REPLICATE)


def evaluate_ravdess(
    cache_dir: Path = DEFAULT_CACHE_DIR,
    output_dir: Path | None = DEFAULT_OUT_DIR,
    *,
    allow_download: bool = True,
) -> dict:
    cv2.setNumThreads(1)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    liveness = LivenessAnalyzer()
    identity = IdentityAnalyzer(liveness=liveness)

    references: dict[str, tuple[str, bytes]] = {}
    reference_frames = {}
    probes: dict[str, list[np.ndarray]] = {}
    for entry in manifest:
        actor = entry["actor"]
        split = entry["split"]
        ref_path = ensure_ravdess_clip(cache_dir, actor, entry["reference"], allow_download=allow_download)
        probe_path = ensure_ravdess_clip(cache_dir, actor, entry["probe"], allow_download=allow_download)
        ref_frames = sample_video_1fps(ref_path)
        ref_mid = ref_frames[min(1, len(ref_frames) - 1)]
        reference_frames[actor] = ref_mid
        references[actor] = (split, encode_jpeg(ref_mid, quality=90))
        probes[actor] = sample_video_1fps(probe_path)

    # Warm up TensorFlow / MiniFASNet graphs before timing
    first_ref = next(iter(references.values()))[1]
    identity.compare(first_ref, first_ref, True)

    splits = {
        name: {
            "actors": 0,
            "samples": 0,
            "eligible": 0,
            "match": 0,
            "mismatch": 0,
            "inconclusive": 0,
            "max_genuine_distance": 0.0,
        }
        for name in ("development", "holdout")
    }
    per_actor: list[dict] = []
    upright_wall_ms: list[float] = []
    upright_cpu_ms: list[float] = []

    for entry in manifest:
        actor = entry["actor"]
        split, ref_bytes = references[actor]
        splits[split]["actors"] += 1
        a_stats = {"actor": actor, "split": split, "samples": 0, "eligible": 0, "match": 0, "mismatch": 0, "inconclusive": 0}
        for frame in probes[actor]:
            jpg = encode_jpeg(frame, quality=85)
            t0, c0 = time.perf_counter(), time.process_time()
            pose = liveness.analyze_continuous(jpg)
            ready = bool(pose.get("has_face")) and not pose.get("quality_reason") and identity_pose_ready(pose)
            a_stats["samples"] += 1
            splits[split]["samples"] += 1
            if not ready:
                a_stats["inconclusive"] += 1
                splits[split]["inconclusive"] += 1
                continue
            a_stats["eligible"] += 1
            splits[split]["eligible"] += 1
            res = compare_frame(identity, ref_bytes, jpg, True, alignment_for(pose))
            upright_wall_ms.append((time.perf_counter() - t0) * 1000.0)
            upright_cpu_ms.append((time.process_time() - c0) * 1000.0)
            dist = res.get("distance")
            if res.get("match"):
                a_stats["match"] += 1
                splits[split]["match"] += 1
                if dist is not None:
                    splits[split]["max_genuine_distance"] = round(
                        max(splits[split]["max_genuine_distance"], float(dist)), 4
                    )
            elif res.get("reason") == "face_mismatch" and dist is not None:
                a_stats["mismatch"] += 1
                splits[split]["mismatch"] += 1
            else:
                a_stats["inconclusive"] += 1
                splits[split]["inconclusive"] += 1
        per_actor.append(a_stats)

    # Cross-actor impostor matrix (full 12x11 = 132 pairs + isolated holdout 8x7 = 56 pairs)
    impostor_summary = {
        scope: {"pairs": 0, "rejected": 0, "false_accept": 0, "inconclusive": 0, "min_distance": None}
        for scope in ("holdout_only", "all_12_actors")
    }
    all_actors = [e["actor"] for e in manifest]
    for a in all_actors:
        split_a, ref_a = references[a]
        for b in all_actors:
            if a == b:
                continue
            split_b, _ = references[b]
            mid_frame = probes[b][len(probes[b]) // 2]
            jpg = encode_jpeg(mid_frame, quality=85)
            pose = liveness.analyze_continuous(jpg)
            res = compare_frame(identity, ref_a, jpg, True, alignment_for(pose))
            dist = res.get("distance")
            scopes = ["all_12_actors"]
            if split_a == "holdout" and split_b == "holdout":
                scopes.append("holdout_only")
            for sc in scopes:
                st = impostor_summary[sc]
                st["pairs"] += 1
                if dist is not None:
                    st["min_distance"] = (
                        round(float(dist), 4)
                        if st["min_distance"] is None
                        else round(min(st["min_distance"], float(dist)), 4)
                    )
                if res.get("match"):
                    st["false_accept"] += 1
                elif res.get("reason") == "face_mismatch" and dist is not None:
                    st["rejected"] += 1
                else:
                    st["inconclusive"] += 1

    # Keep the periodic comparison separate from the admission model with PAD.
    holdout_actors = [e["actor"] for e in manifest if e["split"] == "holdout"]
    roll_stress: dict[str, dict] = {}
    aligned_wall_ms: list[float] = []
    tilted = {"current": {}, "reference": {}}
    for deg in (0, 28, 40, 58):
        deferred = 0
        if deg in (28, 40):
            for direction in tilted:
                tilted[direction][str(deg)] = {"match": 0, "mismatch": 0, "inconclusive": 0}
        unaligned = {"match": 0, "mismatch": 0, "missed_detection": 0}
        aligned = {"match": 0, "mismatch": 0, "deferred_or_inconclusive": 0}
        for actor in holdout_actors:
            _, ref_a = references[actor]
            src = probes[actor][len(probes[actor]) // 2]
            rotated = rotate_frame(src, deg)
            jpg = encode_jpeg(rotated, quality=85)
            pose = liveness.analyze_continuous(jpg)

            if deg in (28, 40):
                for direction in tilted:
                    ref, probe, landmarks = ref_a, jpg, pose
                    if direction == "reference":
                        ref = encode_jpeg(rotate_frame(reference_frames[actor], deg), quality=90)
                        probe = encode_jpeg(src, quality=85)
                        landmarks = liveness.analyze_continuous(probe)
                    outcome = "inconclusive"
                    if landmarks.get("has_face") and not landmarks.get("quality_reason") and identity_pose_ready(landmarks):
                        result = compare_frame(identity, ref, probe, True, alignment_for(landmarks))
                        if result.get("match"):
                            outcome = "match"
                        elif result.get("reason") == "face_mismatch":
                            outcome = "mismatch"
                    tilted[direction][str(deg)][outcome] += 1

            old_res = compare_frame(identity, ref_a, jpg, False, None)
            if old_res.get("match"):
                unaligned["match"] += 1
            elif old_res.get("reason") == "face_mismatch" and old_res.get("distance") is not None:
                unaligned["mismatch"] += 1
            else:
                unaligned["missed_detection"] += 1

            t0 = time.perf_counter()
            if not pose.get("has_face") or pose.get("quality_reason") or not identity_pose_ready(pose):
                deferred += 1
                aligned["deferred_or_inconclusive"] += 1
            else:
                new_res = compare_frame(identity, ref_a, jpg, False, alignment_for(pose))
                aligned_wall_ms.append((time.perf_counter() - t0) * 1000.0)
                if new_res.get("match"):
                    aligned["match"] += 1
                elif new_res.get("reason") == "face_mismatch" and new_res.get("distance") is not None:
                    aligned["mismatch"] += 1
                else:
                    aligned["deferred_or_inconclusive"] += 1
        roll_stress[str(deg)] = {"deferred_before_compare": deferred, "without_roll_alignment": unaligned, "with_roll_alignment": aligned}

    passed = ravdess_passed(per_actor, impostor_summary, roll_stress, tilted)

    report = {
        "dataset": "ravdess_speech_12_actors",
        "license_note": "RAVDESS CC BY-NC-SA 4.0 (local non-commercial cache outside Git, speech video without audio)",
        "passed": passed,
        "splits": splits,
        "per_actor": per_actor,
        "impostor_matrix": impostor_summary,
        "holdout_roll_stress": roll_stress,
        "tilt_with_anti_spoofing": tilted,
        "latency_ms": {
            "upright_check_spoof_p50": round(float(np.percentile(upright_wall_ms, 50)), 1),
            "upright_check_spoof_p95": round(float(np.percentile(upright_wall_ms, 95)), 1),
            "upright_cpu_mean": round(float(np.mean(upright_cpu_ms)), 1),
            "periodic_aligned_p50": round(float(np.percentile(aligned_wall_ms, 50)), 1),
            "periodic_aligned_p95": round(float(np.percentile(aligned_wall_ms, 95)), 1),
        },
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "ravdess_holdout_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        md = [
            "# RAVDESS 12-Actor Regression Biometric & Head-Roll Report",
            "",
            "- **Dataset:** `ravdess_speech_12_actors` (`0 MB` in Git, SHA-256 verified against `tests/ai_realism/ravdess_speech.json`)",
            "- **Splits:** `development` (`Actors 01–04`) · `holdout` (`Actors 05–12`, previously used for debugging)",
            "- **Scope limitation:** Studio lighting speech videos without physical print/screen PAD attacks; local non-commercial evaluation (`CC BY-NC-SA 4.0`).",
            f"- **Overall Result:** **{'PASS' if passed else 'FAIL'}** · **Frame Comparison Latency (`Facenet512 + MiniFASNet`):** `p50 = {report['latency_ms']['upright_check_spoof_p50']} ms`, `p95 = {report['latency_ms']['upright_check_spoof_p95']} ms` · **Periodic Match Latency:** `p50 = {report['latency_ms']['periodic_aligned_p50']} ms`",
            "",
            "## 1. Genuine 1-FPS Coverage (`anti_spoofing=True`)",
            "",
            "| Split | Actors | Eligible / Sampled | Matches | False Mismatches | Inconclusive | Max Genuine Distance (`< 0.40`) |",
            "| --- | --- | --- | --- | --- | --- | --- |",
            *[
                f"| `{name}` | `{st['actors']}` | `{st['eligible']} / {st['samples']}` | **`{st['match']}`** | **`{st['mismatch']}`** | `{st['inconclusive']}` | `{st['max_genuine_distance']}` |"
                for name, st in splits.items()
            ],
            "",
            "## 2. Cross-Actor Impostor Matrix (`anti_spoofing=True`)",
            "",
            "| Matrix | Pairs | Rejected (`>= 0.40`) | False Accepts (`< 0.40`) | Inconclusive | Min Impostor Distance |",
            "| --- | --- | --- | --- | --- | --- |",
            *[
                f"| `{name}` | `{st['pairs']}` | **`{st['rejected']}`** | **`{st['false_accept']}`** | `{st['inconclusive']}` | `{st['min_distance']}` |"
                for name, st in impostor_summary.items()
            ],
            "",
            "## 3. Periodic head roll (8 actors, anti-spoofing off)",
            "",
            "| Head Roll | Without Roll Alignment (`match / mismatch / miss`) | With MediaPipe Roll Alignment (`match / mismatch / deferred`) |",
            "| --- | --- | --- |",
            *[
                f"| `{deg}°` | `{row['without_roll_alignment']['match']} / {row['without_roll_alignment']['mismatch']} / {row['without_roll_alignment']['missed_detection']}` | **`{row['with_roll_alignment']['match']} / {row['with_roll_alignment']['mismatch']} / {row['with_roll_alignment']['deferred_or_inconclusive']}`** |"
                for deg, row in roll_stress.items()
            ],
            "",
            "## 4. Tilted portrait or live frame with anti-spoofing enabled",
            "",
            "| Rotated image | Angle | Matches | Mismatches | Inconclusive |",
            "| --- | --- | --- | --- | --- |",
            *[
                f"| {direction} | {deg}° | {row['match']}/8 | {row['mismatch']} | {row['inconclusive']} |"
                for direction, values in tilted.items() for deg, row in values.items()
            ],
        ]
        (output_dir / "ravdess_holdout_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--offline", action="store_true", help="Require pre-cached RAVDESS clips without network downloads")
    args = parser.parse_args()
    rep = evaluate_ravdess(args.cache_dir, args.output_dir, allow_download=not args.offline)
    print(
        f"[RavdessHoldoutEval] passed={rep['passed']} "
        f"dev={rep['splits']['development']['match']}/{rep['splits']['development']['eligible']} "
        f"holdout={rep['splits']['holdout']['match']}/{rep['splits']['holdout']['eligible']} "
        f"impostor_false_accept={rep['impostor_matrix']['all_12_actors']['false_accept']}/{rep['impostor_matrix']['all_12_actors']['pairs']} "
        f"roll40={rep['holdout_roll_stress']['40']['with_roll_alignment']}"
    )
    if not rep["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
