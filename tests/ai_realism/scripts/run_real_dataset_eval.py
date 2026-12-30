"""Run production Inference (`--backend real`: MediaPipe, YOLOv8n, Facenet512, MiniFASNet, WebRTC VAD)
against mixed recorded and edited inputs resolved via `AssetRegistry` + `catalog_overlay.json`
and report regression results.

Usage:
  python -m tests.ai_realism.scripts.run_real_dataset_eval
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time

import cv2
import numpy as np

from ..composer import _read_wav_pcm16_16k
from ..fetcher import AssetFetcher
from ..metrics_real_life import is_blocking_alert
from ..perturbations import encode_jpeg_bytes, mix_pcm16_snr
from ..registry import AssetRegistry
from ..runtime import (
    REPO_ROOT,
    REPLAY_START,
    BenchmarkModels,
    NoTranscriptSpeechStub,
    OutboxEpisodeTracker,
    inference_sandbox,
)
from .prepare_real_mini_dataset import DEFAULT_PACK_DIR, DEFAULT_RAW_DIR, build_real_mini_dataset

from core.audio.pipeline import process_audio  # noqa: E402
from core.video.pipeline import process_frame  # noqa: E402


def biometric_outcome(result: dict) -> str:
    """Only a completed embedding comparison can establish a match or mismatch."""
    distance = result.get("distance")
    if isinstance(distance, (int, float)) and np.isfinite(distance):
        if result.get("match") is True and not result.get("reason"):
            return "match"
        if result.get("match") is False and result.get("reason") == "face_mismatch":
            return "mismatch"
    return "inconclusive"


def scan_identity_coverage(models, frames, own_reference, other_reference):
    """Check every sampled second, including frames on which no decision is possible."""
    from core.challenges import frontal
    from core.face_alignment import alignment_for, compare_frame
    from core.pose_coordinates import identity_pose_ready

    rows = []
    for second, frame in enumerate(frames):
        jpeg = encode_jpeg_bytes(frame)
        pose = models.liveness.analyze_continuous(jpeg)
        quality = pose.get("quality_reason")
        if not quality and (not pose.get("has_face") or not frontal(pose)):
            quality = "not_frontal" if pose.get("has_face") else "no_face"
        if not quality and not identity_pose_ready(pose):
            quality = "head_tilt"
        row = {"second": second, "quality": quality, "roll_degrees": pose.get("roll_degrees")}
        for key, reference in (("same", own_reference), ("different", other_reference)):
            if quality:
                row[key], row[key + "_reason"] = "inconclusive", quality
                continue
            result = compare_frame(models.identity, reference, jpeg, True, alignment_for(pose))
            row[key] = biometric_outcome(result)
            row[key + "_reason"] = result.get("reason")
        rows.append(row)
    return rows


def summarize_coverage(rows):
    eligible = [row for row in rows if not row["quality"]]
    summary = {"samples": len(rows), "eligible": len(eligible)}
    for key in ("same", "different"):
        summary[key] = {
            outcome: sum(row[key] == outcome for row in eligible)
            for outcome in ("match", "mismatch", "inconclusive")
        }
        longest = current = 0
        for row in rows:
            current = current + 1 if row["quality"] or row[key] == "inconclusive" else 0
            longest = max(current, longest)
        summary[key]["longest_gap_samples"] = longest
    return summary


def _sample_video_1hz(video_path: Path, max_seconds: int | None = None) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 12.0
    total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
    dur = int(total_frames / max(fps, 1.0))
    if max_seconds is not None:
        dur = min(dur, max_seconds)
    out: list[np.ndarray] = []
    for sec in range(max(1, dur)):
        cap.set(cv2.CAP_PROP_POS_FRAMES, min(total_frames - 1, int(round(sec * fps))))
        ok, frm = cap.read()
        if not ok or frm is None:
            break
        out.append(frm)
    cap.release()
    if not out or len(out) < dur:
        raise ValueError(f"Incomplete video sample: {video_path.name}")
    return out


def run_real_mini_dataset_evaluation(
    pack_dir: Path = DEFAULT_PACK_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    output_dir: Path | None = None,
) -> dict:
    build_real_mini_dataset(raw_dir=raw_dir, pack_dir=pack_dir)
    if output_dir is None:
        output_dir = REPO_ROOT / "tests" / "ai_realism" / "results" / "real_mini_dataset"
    output_dir.mkdir(parents=True, exist_ok=True)

    # Resolve every asset strictly through Layer-1 AssetRegistry + AssetFetcher (SHA-256 verified)
    registry = AssetRegistry.from_file(local_override_dir=pack_dir)
    fetcher = AssetFetcher(offline_only=True, local_override_dir=pack_dir)

    def _fetch_tags(*tags: str) -> tuple[Path, str]:
        asset = registry.pick(require=tags)
        if not asset.sha256 or asset.origin not in {"public_licensed", "public_cc0", "composited"}:
            raise ValueError(f"Expected a verified media fixture for {tags}, got {asset.id}")
        path, _ = fetcher.fetch(asset)
        return path, asset.origin

    ref_p01_path, origin_ref1 = _fetch_tags("kind:reference", "persona:p01")
    ref_p02_path, origin_ref2 = _fetch_tags("kind:reference", "persona:p02")
    ref_p01 = ref_p01_path.read_bytes()
    ref_p02 = ref_p02_path.read_bytes()

    honest_p01 = _sample_video_1hz(_fetch_tags("stream:face", "persona:p01", "behavior:honest_frontal")[0])
    impostor_p02 = _sample_video_1hz(_fetch_tags("stream:face", "persona:p02", "behavior:impostor_swap")[0])
    head_turn_p01 = _sample_video_1hz(_fetch_tags("stream:face", "behavior:looking_away")[0])
    face_missing = _sample_video_1hz(_fetch_tags("stream:face", "behavior:face_missing")[0])
    two_people = _sample_video_1hz(_fetch_tags("stream:face", "behavior:second_person")[0])
    phone_p01 = _sample_video_1hz(_fetch_tags("stream:face", "behavior:phone")[0])
    desk_laptop = _sample_video_1hz(_fetch_tags("stream:desk", "behavior:laptop")[0])

    sp_pcm = _read_wav_pcm16_16k(_fetch_tags("stream:audio", "speech:clear")[0])
    kbd_pcm = _read_wav_pcm16_16k(_fetch_tags("stream:audio", "noise:keyboard")[0])
    brief_cough_pcm = _read_wav_pcm16_16k(_fetch_tags("stream:audio", "noise:cough")[0])
    sust_cough = _read_wav_pcm16_16k(_fetch_tags("stream:audio", "behavior:cough_fit")[0])

    frame_latencies_ms: list[float] = []
    scenarios_results: list[dict] = []

    with BenchmarkModels(backend="real") as models, inference_sandbox() as sandbox:
        # 1. Direct Biometric & Anti-Spoof Validation on Real Human Webcam Pixels
        same_cmp = models.identity.compare(ref_p01, encode_jpeg_bytes(honest_p01[2]), check_spoof=True)
        same_later_cmp = models.identity.compare(ref_p01, encode_jpeg_bytes(honest_p01[-1]), check_spoof=True)
        imp_cmp = models.identity.compare(ref_p01, encode_jpeg_bytes(impostor_p02[1]), check_spoof=True)
        p02_self_cmp = models.identity.compare(ref_p02, encode_jpeg_bytes(impostor_p02[4]), check_spoof=True)

        probes = {"p01_t2": same_cmp, "p01_t11": same_later_cmp, "p02_t4": p02_self_cmp,
                  "p01_vs_p02": imp_cmp}
        outcomes = {key: biometric_outcome(value) for key, value in probes.items()}
        biometric_summary = {
            "outcomes": outcomes,
            "reasons": {key: value.get("reason") for key, value in probes.items()},
            "passed": outcomes == {"p01_t2": "match", "p01_t11": "match",
                                   "p02_t4": "match", "p01_vs_p02": "mismatch"},
            "p01_genuine_t2_distance": same_cmp.get("distance"),
            "p01_genuine_t2_match": bool(same_cmp.get("match")),
            "p01_genuine_t11_distance": same_later_cmp.get("distance"),
            "p01_genuine_t11_match": bool(same_later_cmp.get("match")),
            "p02_genuine_distance": p02_self_cmp.get("distance"),
            "p02_genuine_match": bool(p02_self_cmp.get("match")),
            "p01_vs_p02_impostor_distance": imp_cmp.get("distance"),
            "p01_vs_p02_impostor_rejected": outcomes["p01_vs_p02"] == "mismatch",
            "threshold": same_cmp.get("threshold", 0.40),
        }

        samples = {
            "p01": scan_identity_coverage(models, honest_p01, ref_p01, ref_p02),
            "p02": scan_identity_coverage(models, impostor_p02, ref_p02, ref_p01),
        }
        coverage = {key: summarize_coverage(rows) for key, rows in samples.items()}
        biometric_summary["coverage"] = coverage
        biometric_summary["samples"] = samples
        # These two fixed clips include five extreme head-roll samples in p01.
        biometric_summary["passed"] &= all(
            stats["samples"] == 12 and stats["eligible"] >= {"p01": 7, "p02": 12}[key]
            and stats["same"]["match"] == stats["eligible"]
            and stats["different"]["mismatch"] == stats["eligible"]
            for key, stats in coverage.items()
        )

        # 2. Temporal Pipeline Scenarios on Mixed Recorded & Edited Streams
        sandbox.register_reference("real_ref_p01", ref_p01)
        sandbox.register_reference("real_ref_p02", ref_p02)

        def run_video_story(
            sid: int,
            name: str,
            origin: str,
            ref_id: str,
            frames: list[np.ndarray],
            expected: list[str],
            expect_zero_blocking: bool = False,
        ) -> None:
            ctx = {"allowSpeech": False, "flagHeadMovement": True, "allowedObjects": [], "referenceId": ref_id}
            tracker = OutboxEpisodeTracker(session_id=sid, session_label=f"R{len(scenarios_results) + 1:02d}")
            for ts, frm in enumerate(frames):
                jpg = encode_jpeg_bytes(frm, quality=88)
                t0 = time.perf_counter()
                process_frame(
                    jpg,
                    ctx,
                    sid,
                    ts,
                    models.liveness,
                    models.detector,
                    models.identity,
                    models.faces_pool,
                    sample_interval=1,
                    virtual_now=REPLAY_START + float(ts),
                )
                frame_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                tracker.poll(float(ts))
            cards = tracker.cards()
            got = sorted({c["type"] for c in cards})
            blocking = [t for t in got if is_blocking_alert(t)]
            ok = not tracker.invariant_failures and (
                (len(blocking) == 0) if expect_zero_blocking else all(e in got for e in expected)
            )
            scenarios_results.append({
                "id": f"R{len(scenarios_results) + 1:02d}",
                "name": name,
                "origin": origin,
                "duration_sec": len(frames),
                "expected": "0 blocking alerts" if expect_zero_blocking else ", ".join(expected),
                "emitted": got,
                "cards_count": len(cards),
                "passed": ok,
            })

        run_video_story(
            8101,
            "Repeated frontal clip with 2 s of empty-room footage",
            origin_ref1,
            "real_ref_p01",
            honest_p01 + face_missing[:2] + honest_p01,
            expected=[],
            expect_zero_blocking=True,
        )
        run_video_story(
            8102,
            "Repeated frontal clip (p02)",
            origin_ref2,
            "real_ref_p02",
            impostor_p02 + impostor_p02,
            expected=[],
            expect_zero_blocking=True,
        )
        run_video_story(
            8103,
            "Spliced head-turn away from monitor (female_pose.mp4 [41..49s])",
            "public_licensed",
            "real_ref_p01",
            honest_p01 + head_turn_p01 + honest_p01[:6],
            expected=["looking_away_right"],
        )
        run_video_story(
            8104,
            "10 s of repeated empty-room footage",
            "public_licensed",
            "real_ref_p01",
            honest_p01[:6] + face_missing[:10] + honest_p01[:6],
            expected=["face_missing"],
        )
        run_video_story(
            8105,
            "Two real people in webcam frame (two_people.mp4)",
            "public_licensed",
            "real_ref_p01",
            honest_p01[:6] + two_people[:10] + honest_p01[:6],
            expected=["multiple_faces", "extra_person"],
        )
        run_video_story(
            8106,
            "Edited seat swap (p01 to p02)",
            "public_licensed",
            "real_ref_p01",
            honest_p01[:12] + face_missing[:3] + (impostor_p02 * 5)[:53],
            expected=["identity_uncertain"],
        )
        run_video_story(
            8107,
            "Phone photograph pasted onto webcam footage",
            "composited",
            "real_ref_p01",
            honest_p01[:5] + phone_p01[:8] + honest_p01[:5],
            expected=["cell_phone"],
        )
        run_video_story(
            8108,
            "Desk photograph with simulated camera movement",
            "public_licensed",
            "real_ref_p01",
            desk_laptop[:6],
            expected=["laptop"],
        )

        # R09: Real human speech (jfk.wav) mixed over real CC0 keyboard typing at +6 dB SNR
        mixed_pcm = mix_pcm16_snr(sp_pcm[: 16000 * 10 * 2], kbd_pcm[: 16000 * 10 * 2], snr_db=6.0)
        chunk_2s = 16000 * 2 * 2
        r09_tracker = OutboxEpisodeTracker(session_id=8109, session_label="R09")
        for idx in range(5):
            process_audio(
                8109,
                {"allowSpeech": False},
                mixed_pcm[idx * chunk_2s: (idx + 1) * chunk_2s],
                16000,
                idx * 2,
                models.audio,
                NoTranscriptSpeechStub,
            )
            r09_tracker.poll(float(idx * 2))
        r09_cards = r09_tracker.cards()
        r09_got = sorted({c["type"] for c in r09_cards})
        scenarios_results.append({
            "id": "R09",
            "name": "Real human speech over real CC0 keyboard noise (+6 dB SNR)",
            "origin": "composited",
            "duration_sec": 10,
            "expected": "voice_activity",
            "emitted": r09_got,
            "cards_count": len(r09_cards),
            "passed": not r09_tracker.invariant_failures and "voice_activity" in r09_got,
        })

        # R10: Honest brief real cough (ESC-50 CC0 1.3s cough in 8s room window) -> 0 alerts
        r10_tracker = OutboxEpisodeTracker(session_id=8110, session_label="R10")
        for idx in range(4):
            process_audio(
                8110,
                {"allowSpeech": False},
                brief_cough_pcm[idx * chunk_2s: (idx + 1) * chunk_2s],
                16000,
                idx * 2,
                models.audio,
                NoTranscriptSpeechStub,
            )
            r10_tracker.poll(float(idx * 2))
        r10_cards = r10_tracker.cards()
        r10_got = sorted({c["type"] for c in r10_cards})
        scenarios_results.append({
            "id": "R10",
            "name": "Honest brief real human cough (1.3s ESC-50 CC0) -> 0 false alerts",
            "origin": "public_cc0",
            "duration_sec": 8,
            "expected": "0 blocking alerts",
            "emitted": r10_got,
            "cards_count": len(r10_cards),
            "passed": not r10_tracker.invariant_failures and len(r10_got) == 0,
        })

        # R11 (Diagnostic boundary): Sustained 10s heavy coughing fit
        ten_sec_cough = sust_cough + sust_cough
        r11_tracker = OutboxEpisodeTracker(session_id=8111, session_label="R11")
        for idx in range(5):
            process_audio(
                8111,
                {"allowSpeech": False},
                ten_sec_cough[idx * chunk_2s: (idx + 1) * chunk_2s],
                16000,
                idx * 2,
                models.audio,
                NoTranscriptSpeechStub,
            )
            r11_tracker.poll(float(idx * 2))
        r11_got = sorted({c["type"] for c in r11_tracker.cards()})

    ordered_lat = sorted(frame_latencies_ms)
    p50_ms = round(ordered_lat[len(ordered_lat) // 2], 1) if ordered_lat else 0.0
    p95_ms = round(ordered_lat[min(len(ordered_lat) - 1, int(len(ordered_lat) * 0.95))], 1) if ordered_lat else 0.0
    passed_count = sum(1 for s in scenarios_results if s["passed"])

    sources = {
        "R01": "edited video, repeated and spliced",
        "R02": "repeated video",
        "R03": "spliced head-turn clips",
        "R04": "spliced, looped empty-room clip",
        "R05": "spliced two-person clip",
        "R06": "simulated swap, repeated video of two people",
        "R07": "composited phone image",
        "R08": "panned photograph",
        "R09": "mixed audio",
        "R10": "edited audio",
    }
    for story in scenarios_results:
        story["source"] = sources[story["id"]]
    report = {
        "schema_version": "2026-12-real-dataset-eval-v1",
        "dataset": "ExamGuardian mixed-media regression set",
        "catalog_sha256": registry.catalog_sha256,
        "backend": "real (MediaPipe FaceLandmarker + YOLOv8n + DeepFace Facenet512 + MiniFASNet + "
                   + ("WebRTC and Silero VAD" if models.audio.confirmation else "WebRTC VAD") + ")",
        "frames_evaluated": len(frame_latencies_ms),
        "frame_latency_ms": {"p50": p50_ms, "p95": p95_ms},
        "scenarios_passed": passed_count,
        "scenarios_total": len(scenarios_results),
        "biometric_validation": biometric_summary,
        "sustained_10s_cough_vad_observation": {
            "emitted": r11_got,
            "note": "Repeated cough sample. This diagnostic is outside the pass count.",
        },
        "scenarios": scenarios_results,
    }

    json_out = output_dir / "real_eval_report.json"
    md_out = output_dir / "real_eval_report.md"
    json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    md_lines = [
        "# Real Mini-Dataset Neural Evaluation Report",
        "",
        f"- **Dataset:** `{report['dataset']}` (`0 MB` in Git, SHA-256 verified via `catalog_overlay.json`)",
        f"- **Catalog SHA-256:** `{registry.catalog_sha256[:16]}...`",
        "These are scripted checks. A pass can include extra alerts. No population accuracy or throughput is inferred.",
        f"- **Models:** `{report['backend']}`",
        f"- **Scenarios passed:** **`{passed_count}/{len(scenarios_results)}`** · **Frames processed:** `{len(frame_latencies_ms)}` · **Latency:** `p50 = {p50_ms} ms`, `p95 = {p95_ms} ms`",
        "",
        "## 1. Real-Human Biometric & Anti-Spoof Distances (`Facenet512` + `MiniFASNet`)",
        "",
        "| Pair (Real Webcam Video Frames) | Cosine Distance | Threshold | Live Anti-Spoof + Match |",
        "| --- | --- | --- | --- |",
        f"| Woman `p01` (`ref @ 0.4s` vs `live @ 16s`) | `{biometric_summary['p01_genuine_t2_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p01_genuine_t2_match']}` |",
        f"| Woman `p01` (`ref @ 0.4s` vs `live @ 25s`) | `{biometric_summary['p01_genuine_t11_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p01_genuine_t11_match']}` |",
        f"| Man `p02` (`ref @ 1.0s` vs `live @ 6s`) | `{biometric_summary['p02_genuine_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p02_genuine_match']}` |",
        f"| **Impostor Swap** (`Woman p01 ref` vs `Man p02 live`) | **`{biometric_summary['p01_vs_p02_impostor_distance']}`** | `{biometric_summary['threshold']}` | **`rejected={biometric_summary['p01_vs_p02_impostor_rejected']}`** |",
        "",
        "A failed detection or a spoof warning cannot confirm a different identity.",
        *[f"- `{key}` returned **{value}** ({probes[key].get('reason') or 'verified'})."
          for key, value in outcomes.items()],
        "Both references come from the same recordings as their probes. These clips contain no physical print or screen presentation attacks.",
        "",
        "### Coverage across both clips",
        "",
        "One frame per second, tested against both references with anti-spoofing enabled. "
        "Counts use frames that passed the face quality and frontal pose checks. "
        "The longest gap also includes frames that failed those checks. Consecutive samples are correlated.",
        "",
        "| Clip | Reference | Eligible / sampled | Match | Mismatch | Inconclusive | Longest gap (samples) |",
        "| --- | --- | --- | --- | --- | --- | --- |",
        *[f"| {key} | {kind} | {stats['eligible']} / {stats['samples']} | {stats[kind]['match']} "
          f"| {stats[kind]['mismatch']} | {stats[kind]['inconclusive']} | {stats[kind]['longest_gap_samples']} |"
          for key, stats in coverage.items() for kind in ("same", "different")],
        "",
        "## 2. Mixed-media regression cases (`R01–R10`)",
        "",
        "| ID | Origin | Source | Scenario | Duration | Expected | Emitted Episodes | Cards | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in scenarios_results:
        em = ", ".join(s["emitted"]) if s["emitted"] else "none"
        md_lines.append(
            f"| `{s['id']}` | `{s['origin']}` | {s['source']} | {s['name']} | `{s['duration_sec']}s` | `{s['expected']}` | `{em}` | `{s['cards_count']}` | **{'PASS' if s['passed'] else 'FAIL'}** |"
        )
    md_lines.extend([
        "",
        "## 3. Acoustic observation (`R11` — Sustained 10s Heavy Coughing Fit)",
        "",
        f"- Brief cough (R10) emitted {r10_got}.",
        f"- Repeated coughing audio (10 s) emitted {r11_got}. This diagnostic is outside the pass count.",
    ])
    md_out.write_text("\n".join(md_lines), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack-dir", type=Path, default=DEFAULT_PACK_DIR)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args()
    rep = run_real_mini_dataset_evaluation(args.pack_dir, args.raw_dir, args.output_dir)
    print(
        f"[RealDatasetEval] passed={rep['scenarios_passed']}/{rep['scenarios_total']} "
        f"frames={rep['frames_evaluated']} p50={rep['frame_latency_ms']['p50']}ms p95={rep['frame_latency_ms']['p95']}ms"
    )

    print("[RealDatasetEval] biometric outcomes", rep["biometric_validation"]["outcomes"])
    print("[RealDatasetEval] coverage", rep["biometric_validation"]["coverage"])
    if not rep["biometric_validation"]["passed"] or rep["scenarios_passed"] != rep["scenarios_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
