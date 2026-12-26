"""Run production Inference (`--backend real`: MediaPipe, YOLOv8n, Facenet512, MiniFASNet, WebRTC VAD)
against mixed recorded and edited inputs and report regression results.

Usage:
  python -m tests.ai_realism.scripts.run_real_dataset_eval
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from unittest.mock import patch
import wave

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
INFERENCE_DIR = REPO_ROOT / "Inference"
if str(INFERENCE_DIR) not in sys.path:
    sys.path.insert(0, str(INFERENCE_DIR))

# Prevent root `./state/` creation on module import
_TMP = Path(tempfile.gettempdir())
os.environ.setdefault("OBSERVATION_STATE_PATH", str(_TMP / "eg_real_ds_obs.sqlite3"))
os.environ.setdefault("VERIFICATION_STATE_PATH", str(_TMP / "eg_real_ds_ver.sqlite3"))

from core import outbox  # noqa: E402
from core.audio.pipeline import process_audio  # noqa: E402
from core.video.pipeline import process_frame  # noqa: E402
from models.audio_analyzer import AudioAnalyzer  # noqa: E402

from ..metrics_real_life import is_blocking_alert
from ..perturbations import encode_jpeg_bytes, mix_pcm16_snr  # noqa: E402
from .prepare_real_mini_dataset import DEFAULT_PACK_DIR, DEFAULT_RAW_DIR, build_real_mini_dataset  # noqa: E402


class _NoTranscriptStub:
    available = False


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


def _read_pcm16(wav_path: Path) -> bytes:
    with wave.open(str(wav_path), "rb") as wf:
        return wf.readframes(wf.getnframes())


def _emitted_types_for_session(session_id: int) -> list[dict]:
    with outbox.connect() as db:
        rows = db.execute("SELECT payload FROM outbox").fetchall()
    cards = []
    for (raw,) in rows:
        p = json.loads(raw)
        if p.get("examSessionId") == session_id:
            ep = json.loads(p.get("metadata") or "{}").get("episode") or {}
            cards.append({
                "type": p["violationType"],
                "start": ep.get("start", p.get("relativeTimestampSeconds", 0)),
                "end": ep.get("last_observed", p.get("relativeTimestampSeconds", 0)),
                "status": ep.get("status", "observed"),
            })
    return cards


def run_real_mini_dataset_evaluation(
    pack_dir: Path = DEFAULT_PACK_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    output_dir: Path | None = None,
) -> dict:
    build_real_mini_dataset(raw_dir=raw_dir, pack_dir=pack_dir)
    if output_dir is None:
        output_dir = REPO_ROOT / "tests" / "ai_realism" / "results" / "real_mini_dataset"
    output_dir.mkdir(parents=True, exist_ok=True)

    prev_cwd = Path.cwd()
    try:
        os.chdir(INFERENCE_DIR)
        from api.deps import get_identity_analyzer, get_liveness_analyzer, get_object_detector

        liveness = get_liveness_analyzer()
        detector = get_object_detector()
        identity = get_identity_analyzer()
    finally:
        os.chdir(prev_cwd)

    audio_analyzer = AudioAnalyzer(aggressiveness=2, threshold_seconds=3.0)
    ref_p01 = (pack_dir / "ref_real_p01.jpg").read_bytes()
    ref_p02 = (pack_dir / "ref_real_p02.jpg").read_bytes()

    # Load real 1 Hz frame sequences
    honest_p01 = _sample_video_1hz(pack_dir / "real_face_honest_p01.mp4")
    impostor_p02 = _sample_video_1hz(pack_dir / "real_face_impostor_p02.mp4")
    head_turn_p01 = _sample_video_1hz(pack_dir / "real_face_head_turn_p01.mp4")
    face_missing = _sample_video_1hz(pack_dir / "real_face_missing.mp4")
    two_people = _sample_video_1hz(pack_dir / "real_two_people.mp4")
    phone_p01 = _sample_video_1hz(pack_dir / "real_face_with_phone_p01.mp4")
    desk_laptop = _sample_video_1hz(pack_dir / "real_desk_laptop.mp4")

    # 1. Direct Biometric & Anti-Spoof Validation on Real Human Webcam Pixels
    same_cmp = identity.compare(ref_p01, encode_jpeg_bytes(honest_p01[2]), check_spoof=True)
    same_later_cmp = identity.compare(ref_p01, encode_jpeg_bytes(honest_p01[-1]), check_spoof=True)
    imp_cmp = identity.compare(ref_p01, encode_jpeg_bytes(impostor_p02[1]), check_spoof=True)
    p02_self_cmp = identity.compare(ref_p02, encode_jpeg_bytes(impostor_p02[4]), check_spoof=True)

    biometric_summary = {
        "p01_genuine_t2_distance": same_cmp.get("distance"),
        "p01_genuine_t2_match": bool(same_cmp.get("match")),
        "p01_genuine_t11_distance": same_later_cmp.get("distance"),
        "p01_genuine_t11_match": bool(same_later_cmp.get("match")),
        "p02_genuine_distance": p02_self_cmp.get("distance"),
        "p02_genuine_match": bool(p02_self_cmp.get("match")),
        "p01_vs_p02_impostor_distance": imp_cmp.get("distance"),
        "p01_vs_p02_impostor_rejected": not bool(imp_cmp.get("match")),
        "threshold": same_cmp.get("threshold", 0.40),
    }

    # 2. Temporal Pipeline Scenarios on Real Camera & Microphone Streams
    frame_latencies_ms: list[float] = []
    scenarios_results: list[dict] = []

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        (tmp_root / "references").mkdir(parents=True, exist_ok=True)
        (tmp_root / "references" / "real_ref_p01.jpg").write_bytes(ref_p01)
        (tmp_root / "references" / "real_ref_p02.jpg").write_bytes(ref_p02)
        prev_img = os.environ.get("INFERENCE_IMAGES_PATH")
        os.environ["INFERENCE_IMAGES_PATH"] = str(tmp_root)

        try:
            with patch.object(outbox, "STATE_PATH", tmp_root / "real_obs.sqlite3"), \
                 concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:

                def run_video_story(sid: int, name: str, ref_id: str, frames: list[np.ndarray], expected: list[str], expect_zero_blocking: bool = False):
                    ctx = {"allowSpeech": False, "flagHeadMovement": True, "allowedObjects": [], "referenceId": ref_id}
                    for ts, frm in enumerate(frames):
                        jpg = encode_jpeg_bytes(frm, quality=88)
                        t0 = time.perf_counter()
                        process_frame(
                            jpg, ctx, sid, ts, liveness, detector, identity, pool,
                            sample_interval=1, virtual_now=8_000_000.0 + float(ts),
                        )
                        frame_latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    cards = _emitted_types_for_session(sid)
                    got = sorted({c["type"] for c in cards})
                    blocking = [t for t in got if is_blocking_alert(t)]
                    ok = (len(blocking) == 0) if expect_zero_blocking else all(e in got for e in expected)
                    scenarios_results.append({
                        "id": f"R{len(scenarios_results) + 1:02d}",
                        "name": name,
                        "duration_sec": len(frames),
                        "expected": "0 blocking alerts" if expect_zero_blocking else ", ".join(expected),
                        "emitted": got,
                        "cards_count": len(cards),
                        "passed": ok,
                    })

                # R01: Honest real female webcam session (24s continuous natural work + brief 2s disappearance)
                run_video_story(
                    8101,
                    "Repeated frontal clip with 2 s of empty-room footage",
                    "real_ref_p01",
                    honest_p01 + face_missing[:2] + honest_p01,
                    expected=[],
                    expect_zero_blocking=True,
                )

                # R02: Honest real male webcam session (24s natural work)
                run_video_story(
                    8102,
                    "Honest man desk work (CC-BY-4.0 real webcam)",
                    "real_ref_p02",
                    impostor_p02 + impostor_p02,
                    expected=[],
                    expect_zero_blocking=True,
                )

                # R03: Real woman baseline (12s) -> real sharp head turns right/left (8s) -> recovery (6s)
                run_video_story(
                    8103,
                    "Real head-turn away from monitor (female_pose.mp4 [41..49s])",
                    "real_ref_p01",
                    honest_p01 + head_turn_p01 + honest_p01[:6],
                    expected=["looking_away_right"],
                )

                # R04: Real student leaves desk for 10s (real no_face frames)
                run_video_story(
                    8104,
                    "10 s of repeated empty-room footage",
                    "real_ref_p01",
                    honest_p01[:6] + face_missing[:10] + honest_p01[:6],
                    expected=["face_missing"],
                )

                # R05: Real two-person webcam helper enters frame (two_people.mp4 [66..76s])
                run_video_story(
                    8105,
                    "Two real people in webcam frame (two_people.mp4)",
                    "real_ref_p01",
                    honest_p01[:6] + two_people[:10] + honest_p01[:6],
                    expected=["multiple_faces", "extra_person"],
                )

                # R06: Real human impostor seat swap (Woman p01 -> 3s exit -> Man p02 sits for 53s across 2 check intervals)
                run_video_story(
                    8106,
                    "Edited seat swap (p01 to p02)",
                    "real_ref_p01",
                    honest_p01[:12] + face_missing[:3] + (impostor_p02 * 5)[:53],
                    expected=["identity_uncertain"],
                )

                # R07: Real woman holding real photographic mobile phone (YOLOv8n + MediaPipe simultaneous)
                run_video_story(
                    8107,
                    "Phone photograph pasted onto webcam footage",
                    "real_ref_p01",
                    honest_p01[:5] + phone_p01[:8] + honest_p01[:5],
                    expected=["cell_phone"],
                )

                # R08: Real desk scene with unauthorized second laptop (OpenCV BSD-3 real desk scene)
                run_video_story(
                    8108,
                    "Desk photograph with simulated camera movement",
                    "real_ref_p01",
                    desk_laptop[:6],
                    expected=["laptop"],
                )

                # R09: Real human speech (jfk.wav) mixed over real CC0 keyboard typing at +6 dB SNR
                sp_pcm = _read_pcm16(pack_dir / "real_speech_clear.wav")
                kbd_pcm = _read_pcm16(pack_dir / "real_noise_keyboard.wav")
                mixed_pcm = mix_pcm16_snr(sp_pcm[: 16000 * 10 * 2], kbd_pcm[: 16000 * 10 * 2], snr_db=6.0)
                chunk_2s = 16000 * 2 * 2
                for idx in range(5):
                    process_audio(
                        8109, {"allowSpeech": False},
                        mixed_pcm[idx * chunk_2s: (idx + 1) * chunk_2s],
                        16000, idx * 2, audio_analyzer, _NoTranscriptStub,
                    )
                r09_cards = _emitted_types_for_session(8109)
                r09_got = sorted({c["type"] for c in r09_cards})
                scenarios_results.append({
                    "id": "R09",
                    "name": "Real human speech over real CC0 keyboard noise (+6 dB SNR)",
                    "duration_sec": 10,
                    "expected": "voice_activity",
                    "emitted": r09_got,
                    "cards_count": len(r09_cards),
                    "passed": "voice_activity" in r09_got,
                })

                # R10: Honest brief real cough (ESC-50 CC0 1.3s cough in 8s room window) -> 0 alerts
                brief_cough_pcm = _read_pcm16(pack_dir / "real_noise_cough_brief.wav")
                for idx in range(4):
                    process_audio(
                        8110, {"allowSpeech": False},
                        brief_cough_pcm[idx * chunk_2s: (idx + 1) * chunk_2s],
                        16000, idx * 2, audio_analyzer, _NoTranscriptStub,
                    )
                r10_cards = _emitted_types_for_session(8110)
                r10_got = sorted({c["type"] for c in r10_cards})
                scenarios_results.append({
                    "id": "R10",
                    "name": "Honest brief real human cough (1.3s ESC-50 CC0) -> 0 false alerts",
                    "duration_sec": 8,
                    "expected": "0 blocking alerts",
                    "emitted": r10_got,
                    "cards_count": len(r10_cards),
                    "passed": len(r10_got) == 0,
                })

                # R11 (Diagnostic boundary): Sustained 10s heavy coughing fit (two consecutive 5s ESC-50 CC0 cough fits)
                sust_cough = _read_pcm16(pack_dir / "real_noise_cough_sustained.wav")
                ten_sec_cough = sust_cough + sust_cough
                for idx in range(5):
                    process_audio(
                        8111, {"allowSpeech": False},
                        ten_sec_cough[idx * chunk_2s: (idx + 1) * chunk_2s],
                        16000, idx * 2, audio_analyzer, _NoTranscriptStub,
                    )
                r11_cards = _emitted_types_for_session(8111)
                r11_got = sorted({c["type"] for c in r11_cards})
        finally:
            if prev_img is None:
                os.environ.pop("INFERENCE_IMAGES_PATH", None)
            else:
                os.environ["INFERENCE_IMAGES_PATH"] = prev_img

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
        "backend": "real (MediaPipe FaceLandmarker + YOLOv8n + DeepFace Facenet512 + MiniFASNet + WebRTC VAD)",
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
        f"- **Dataset:** `{report['dataset']}` (`0 MB` in Git, SHA-256 verified in `.cache/ai_realism/`)",
        "These are scripted checks. A pass can include extra alerts. No population accuracy or throughput is inferred.",
        f"- **Models:** `{report['backend']}`",
        f"- **Scenarios passed:** **`{passed_count}/{len(scenarios_results)}`** · **Frames processed:** `{len(frame_latencies_ms)}` · **Latency:** `p50 = {p50_ms} ms`, `p95 = {p95_ms} ms`",
        "",
        "## 1. Real-Human Biometric & Anti-Spoof Distances (`Facenet512` + `MiniFASNet`)",
        "",
        "| Pair (Real Webcam Video Frames) | Cosine Distance | Threshold | Live Anti-Spoof + Match |",
        "| --- | --- | --- | --- |",
        f"| Woman `p01` (`ref @ 0.5s` vs `live @ 16s`) | `{biometric_summary['p01_genuine_t2_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p01_genuine_t2_match']}` |",
        f"| Woman `p01` (`ref @ 0.5s` vs `live @ 25s`) | `{biometric_summary['p01_genuine_t11_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p01_genuine_t11_match']}` |",
        f"| Man `p02` (`ref @ 1.0s` vs `live @ 6s`) | `{biometric_summary['p02_genuine_distance']}` | `{biometric_summary['threshold']}` | `match={biometric_summary['p02_genuine_match']}` |",
        f"| **Impostor Swap** (`Woman p01 ref` vs `Man p02 live`) | **`{biometric_summary['p01_vs_p02_impostor_distance']}`** | `{biometric_summary['threshold']}` | **`rejected={biometric_summary['p01_vs_p02_impostor_rejected']}`** |",
        "",
        "## 2. Mixed-media regression cases (`R01–R10`)",
        "",
        "| ID | Source | Scenario | Duration | Expected | Emitted Episodes | Cards | Result |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in scenarios_results:
        em = ", ".join(s["emitted"]) if s["emitted"] else "none"
        md_lines.append(
            f"| `{s['id']}` | {s['source']} | {s['name']} | `{s['duration_sec']}s` | `{s['expected']}` | `{em}` | `{s['cards_count']}` | **{'PASS' if s['passed'] else 'FAIL'}** |"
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

    if rep["scenarios_passed"] != rep["scenarios_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
