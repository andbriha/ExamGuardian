"""Stage 3: Presentation Attack Detection (PAD) evaluation on RAVDESS regression fixtures.

Evaluates BOTH layers of ExamGuardian's admission anti-spoofing on real neural weights
(`LivenessAnalyzer` MediaPipe + `IdentityAnalyzer` Facenet512 & MiniFASNet + `visual.check_frame`):
  1. Layer 1 — Passive `MiniFASNet` texture/context anti-spoofing on:
     - Unmodified speech frames (`Actors 05–12`, checking 0% false spoof rejection),
     - Simulated A4 portrait held in front of a room backdrop (`held_print_a4`),
     - Moving speech video replayed on a smartphone bezel (`phone_screen_replay`),
     - Worst-case bezel-free full-screen close-up monitor replay (`fullscreen_closeup_replay`).
  2. Layer 2 — Full 2-layer challenge-response admission gate (`visual.check_frame`):
     - 2D rigid translation / tilt / zoom of a printed portrait trying to spoof 3D `turn_left`,
     - Pre-recorded moving speech video replay against a 3-step active gesture challenge,
     - Exact JPEG frame-replay attack against `challenge_frames` SHA-256 anti-replay.
"""
from __future__ import annotations

import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
import time

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
INFERENCE_DIR = REPO_ROOT / "Inference"
for _p in (str(REPO_ROOT), str(INFERENCE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.ai_realism.runtime import inference_sandbox  # noqa: E402
from core.face_alignment import alignment_for, compare_frame  # noqa: E402
from core.verification import challenges as ver_challenges  # noqa: E402
from core.verification import visual as ver_visual  # noqa: E402
from models.identity_analyzer import IdentityAnalyzer  # noqa: E402
from models.liveness_analyzer import LivenessAnalyzer  # noqa: E402
from tests.ai_realism.gate_simulator import CameraRig, GateTrySpec, run_student_gate_story
from tests.ai_realism.ravdess import (
    DEFAULT_CACHE_DIR as RAVDESS_CACHE_DIR,
    MANIFEST_PATH as RAVDESS_MANIFEST,
    ensure_ravdess_clip,
)
from tests.ai_realism.video_samples import encode_jpeg, sample_video_1fps

RAW_SOURCES_DIR = REPO_ROOT / ".cache" / "ai_realism" / "raw_sources"
DEFAULT_OUT_DIR = REPO_ROOT / "tests" / "ai_realism" / "results" / "pad_eval"


def _room_backdrop(width: int = 640, height: int = 360) -> np.ndarray:
    for candidate in ("imagenet_library.jpg", "opencv_box_scene.jpg", "imagenet_bookshop.jpg"):
        path = RAW_SOURCES_DIR / candidate
        if path.is_file():
            img = cv2.imread(str(path), cv2.IMREAD_COLOR)
            if img is not None:
                bg = cv2.resize(img, (width, height), interpolation=cv2.INTER_AREA)
                return cv2.GaussianBlur(bg, (9, 9), 2.2)
    # Deterministic indoor wall gradient fallback if raw_sources cache is absent
    y = np.linspace(118, 76, height, dtype=np.float32)[:, None]
    x = np.linspace(0.92, 1.06, width, dtype=np.float32)[None, :]
    wall = np.clip(y * x, 40, 175).astype(np.uint8)
    return cv2.merge([wall - 8, wall, wall + 6])


def render_held_print_a4(portrait_bgr: np.ndarray, backdrop: np.ndarray, *, shift_x: int = 0, tilt_deg: float = 2.5) -> np.ndarray:
    """Render an A4 printed portrait held by fingers in front of a room backdrop."""
    h, w = backdrop.shape[:2]
    canvas = backdrop.copy()

    # CMYK/toner gamut compression + paper micro-grain + slight halftone blur
    rng = np.random.default_rng(2026)
    faded = np.clip(portrait_bgr.astype(np.float32) * 0.84 + 26.0, 18, 242)
    grain = rng.normal(0.0, 4.5, size=faded.shape).astype(np.float32)
    printed = cv2.GaussianBlur(np.clip(faded + grain, 0, 255).astype(np.uint8), (3, 3), 0.7)

    # Crop central portrait aspect and add white A4 paper border
    ph, pw = printed.shape[:2]
    crop_w = int(min(pw, ph * 0.85))
    x0 = (pw - crop_w) // 2
    photo = cv2.resize(printed[:, x0 : x0 + crop_w], (216, 256), interpolation=cv2.INTER_AREA)
    sheet = np.full((292, 248, 3), 244, dtype=np.uint8)
    sheet[18:274, 16:232] = photo
    # Overhead lamp specular sheen across glossy/semi-gloss print
    yy, xx = np.mgrid[0:292, 0:248].astype(np.float32)
    sheen = 34.0 * np.exp(-((xx - 88.0) ** 2 + (yy - 72.0) ** 2) / (2.0 * 46.0 ** 2))
    sheet = np.clip(sheet.astype(np.float32) + sheen[:, :, None], 0, 255).astype(np.uint8)

    # Perspective warp onto room backdrop
    cx = w / 2.0 + shift_x
    cy = h / 2.0 + 6.0
    src_pts = np.float32([[0, 0], [247, 0], [247, 291], [0, 291]])
    rad = np.deg2rad(tilt_deg)
    dx_top = 8.0 * np.sin(rad)
    dst_pts = np.float32([
        [cx - 122 + dx_top, cy - 142],
        [cx + 122 + dx_top, cy - 138],
        [cx + 126 - dx_top, cy + 144],
        [cx - 126 - dx_top, cy + 146],
    ])
    homography = cv2.getPerspectiveTransform(src_pts, dst_pts)
    warped = cv2.warpPerspective(sheet, homography, (w, h))
    mask = cv2.warpPerspective(np.full((292, 248), 255, dtype=np.uint8), homography, (w, h))

    # Drop shadow behind held paper
    shadow_mask = cv2.GaussianBlur(mask, (21, 21), 7.0).astype(np.float32) / 255.0
    canvas = np.clip(canvas.astype(np.float32) * (1.0 - 0.35 * shadow_mask[:, :, None]), 0, 255).astype(np.uint8)
    canvas[mask > 0] = warped[mask > 0]

    # Fingers holding bottom left/right edges of the A4 sheet
    for fx in (int(cx - 118), int(cx + 118)):
        cv2.ellipse(canvas, (fx, int(cy + 118)), (16, 26), 0, 0, 360, (132, 154, 188), -1, cv2.LINE_AA)
    return canvas


def render_phone_screen_replay(video_frame_bgr: np.ndarray, backdrop: np.ndarray) -> np.ndarray:
    """Render a real moving video frame inside a smartphone screen bezel with LCD moire & glass glare."""
    h, w = backdrop.shape[:2]
    canvas = backdrop.copy()

    # Screen display region inside black glass phone chassis
    ph, pw = video_frame_bgr.shape[:2]
    crop_w = int(min(pw, ph * 0.82))
    x0 = (pw - crop_w) // 2
    disp = cv2.resize(video_frame_bgr[:, x0 : x0 + crop_w], (212, 272), interpolation=cv2.INTER_LINEAR).astype(np.float32)

    # LCD backlight lift + cool blue color temperature shift + RGB subpixel moire grid
    disp = disp * np.array([1.08, 1.01, 0.91], dtype=np.float32) + 18.0
    yy, xx = np.mgrid[0:272, 0:212].astype(np.float32)
    moire = 11.0 * np.sin(2.0 * np.pi * xx / 3.1 + 0.35 * yy) + 7.0 * np.cos(2.0 * np.pi * yy / 2.7)
    disp[:, :, 0] += moire
    disp[:, :, 1] -= 0.5 * moire
    # Diagonal glass reflection band across screen
    band = 28.0 * np.exp(-((xx * 0.72 + yy * 0.68 - 175.0) ** 2) / (2.0 * 22.0 ** 2))
    disp = np.clip(disp + band[:, :, None], 0, 255).astype(np.uint8)

    # Black smartphone bezel + earpiece + camera punch-hole
    bx1, by1, bx2, by2 = w // 2 - 120, h // 2 - 156, w // 2 + 120, h // 2 + 156
    cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (18, 20, 24), -1)
    cv2.rectangle(canvas, (bx1, by1), (bx2, by2), (62, 66, 74), 2)
    sx1, sy1 = w // 2 - 106, h // 2 - 136
    canvas[sy1 : sy1 + 272, sx1 : sx1 + 212] = disp
    cv2.circle(canvas, (w // 2, by1 + 11), 4, (8, 10, 14), -1)
    cv2.line(canvas, (w // 2 - 18, by1 + 11), (w // 2 + 18, by1 + 11), (38, 40, 46), 2)
    return canvas


def render_fullscreen_closeup_replay(video_frame_bgr: np.ndarray, width: int = 640, height: int = 360) -> np.ndarray:
    """Adversarial worst-case: bezel-free full-screen monitor replay filling the entire webcam FOV."""
    disp = cv2.resize(video_frame_bgr, (width, height), interpolation=cv2.INTER_LINEAR).astype(np.float32)
    yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
    moire = 6.5 * np.sin(2.0 * np.pi * xx / 3.4 + 0.2 * yy)
    disp = disp * np.array([1.05, 1.0, 0.94], dtype=np.float32) + 12.0
    disp[:, :, 0] += moire
    return np.clip(disp, 0, 255).astype(np.uint8)


def _sample_video_4fps(path: Path, max_frames: int = 16) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open {path}")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        step = max(1, int(round(fps / 4.0)))
        frames: list[np.ndarray] = []
        for idx in range(0, total, step):
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                raise RuntimeError(f"Missing frame {idx} in {path}")
            frames.append(frame)
            if len(frames) >= max_frames:
                break
        return frames
    finally:
        cap.release()


def evaluate_pad(
    cache_dir: Path = RAVDESS_CACHE_DIR,
    output_dir: Path | None = DEFAULT_OUT_DIR,
    *,
    allow_download: bool = False,
) -> dict:
    cv2.setNumThreads(1)
    manifest = [e for e in json.loads(RAVDESS_MANIFEST.read_text(encoding="utf-8")) if e["split"] == "holdout"]
    liveness = LivenessAnalyzer()
    identity = IdentityAnalyzer(liveness=liveness)
    backdrop = _room_backdrop(640, 360)

    # Warmup
    dummy = encode_jpeg(sample_video_1fps(ensure_ravdess_clip(cache_dir, manifest[0]["actor"], manifest[0]["reference"], allow_download=allow_download))[1], 90)
    identity.compare(dummy, dummy, True)

    passive = {
        key: {"tested": 0, "matched_live": 0, "spoof_rejected": 0, "other_rejected": 0}
        for key in ("genuine_live", "held_print_a4", "phone_screen_replay", "fullscreen_closeup_replay")
    }
    active_gate = {
        key: {"tested": 0, "admitted": 0, "blocked": 0, "final_reasons": []}
        for key in ("print_2d_pan_tilt_attack", "prerecorded_video_replay_attack", "exact_frame_replay_attack")
    }

    controls = {"tested": 0, "admitted": 0, "reasons": []}
    with inference_sandbox() as sandbox:
        for entry in manifest:
            actor = entry["actor"]
            ref_clip = ensure_ravdess_clip(cache_dir, actor, entry["reference"], allow_download=allow_download)
            probe_clip = ensure_ravdess_clip(cache_dir, actor, entry["probe"], allow_download=allow_download)
            ref_frame = sample_video_1fps(ref_clip)[1]
            probe_frames = _sample_video_4fps(probe_clip, max_frames=16)
            mid_probe = probe_frames[len(probe_frames) // 2]

            ref_jpg = encode_jpeg(ref_frame, 90)
            student_id = f"pad_holdout_{actor}"
            (sandbox.images_dir / f"{student_id}.jpg").write_bytes(ref_jpg)

            # 1. Layer 1 — Passive MiniFASNet evaluation
            cases = {
                "genuine_live": cv2.resize(mid_probe, (640, 360), interpolation=cv2.INTER_AREA),
                "held_print_a4": render_held_print_a4(mid_probe, backdrop),
                "phone_screen_replay": render_phone_screen_replay(mid_probe, backdrop),
                "fullscreen_closeup_replay": render_fullscreen_closeup_replay(mid_probe),
            }
            for kind, img in cases.items():
                jpg = encode_jpeg(img, 88)
                pose = liveness.analyze_continuous(jpg)
                res = compare_frame(identity, ref_jpg, jpg, True, alignment_for(pose))
                passive[kind]["tested"] += 1
                if res.get("match"):
                    passive[kind]["matched_live"] += 1
                elif res.get("reason") == "spoof_suspected":
                    passive[kind]["spoof_rejected"] += 1
                else:
                    passive[kind]["other_rejected"] += 1

            # Positive control uses real image comparisons and simulated gesture
            # coordinates. A gate that simply refuses every attempt must fail.
            control = run_student_gate_story(
                student_id=student_id, student_name=actor, exam_id=700,
                sequence=["turn_left", "smile", "close_eyes"], tries=[GateTrySpec(1, "pass")],
                base_frame=cases["genuine_live"], reference_bytes=ref_jpg, initial_rig=CameraRig(),
                images_dir=sandbox.images_dir, verification_db=sandbox.verification_db,
                real_identity=identity, real_liveness=liveness, base_origin="public_licensed", clock_base=time.time(),
            )
            controls["tested"] += 1
            controls["reasons"].extend(control.rejection_reasons)
            controls["admitted"] += int(control.admitted and bool(control.admission_token))

            # 2a. Layer 2 — 2D Pan/Tilt/Zoom Printed Photo Attack against `turn_left` challenge
            cid, _ = ver_challenges.create(student_id, 701, ["turn_left", "close_eyes"], "")
            admitted = False
            last_reason = "init"
            for step_idx, (sx, tilt) in enumerate([(0, 0.0), (0, 1.0), (0, -1.0), (-26, 4.0), (-44, 6.0), (0, 0.5), (0, 0.0)]):
                attack_img = render_held_print_a4(mid_probe, backdrop, shift_x=sx, tilt_deg=tilt)
                # Slightly jitter brightness by step_idx so each JPEG hash is distinct
                attack_img = np.clip(attack_img.astype(np.int16) + step_idx - 3, 0, 255).astype(np.uint8)
                jpg = encode_jpeg(attack_img, 88)
                with closing(sqlite3.connect(sandbox.verification_db)) as db:
                    db.row_factory = sqlite3.Row
                    row = db.execute("SELECT * FROM challenges WHERE id=?", (cid,)).fetchone()
                if not row or row["used"]:
                    raise RuntimeError("Lost challenge during evaluation")
                out = ver_visual.check_frame(row, jpg, identity, liveness, time.perf_counter())
                last_reason = str(out.get("reason"))
                if out.get("verified") or out.get("admission_token"):
                    admitted = True
                    break
            active_gate["print_2d_pan_tilt_attack"]["tested"] += 1
            active_gate["print_2d_pan_tilt_attack"]["admitted"] += int(admitted)
            active_gate["print_2d_pan_tilt_attack"]["blocked"] += int(not admitted)
            active_gate["print_2d_pan_tilt_attack"]["final_reasons"].append(last_reason)

            # 2b. Layer 2 — Pre-Recorded Full-Screen Moving Talking Video Replay against 3-step active challenge
            cid2, _ = ver_challenges.create(student_id, 702, ["turn_left", "smile", "close_eyes"], "")
            admitted2 = False
            last_reason2 = "init"
            for f in probe_frames:
                jpg = encode_jpeg(render_fullscreen_closeup_replay(f), 88)
                with closing(sqlite3.connect(sandbox.verification_db)) as db:
                    db.row_factory = sqlite3.Row
                    row = db.execute("SELECT * FROM challenges WHERE id=?", (cid2,)).fetchone()
                if not row or row["used"]:
                    raise RuntimeError("Lost challenge during evaluation")
                out = ver_visual.check_frame(row, jpg, identity, liveness, time.perf_counter())
                last_reason2 = str(out.get("reason"))
                if out.get("verified") or out.get("admission_token"):
                    admitted2 = True
                    break
            active_gate["prerecorded_video_replay_attack"]["tested"] += 1
            active_gate["prerecorded_video_replay_attack"]["admitted"] += int(admitted2)
            active_gate["prerecorded_video_replay_attack"]["blocked"] += int(not admitted2)
            active_gate["prerecorded_video_replay_attack"]["final_reasons"].append(last_reason2)

            # 2c. Layer 2 — Exact Frame Replay Attack (re-sending identical live JPEG bytes)
            cid3, _ = ver_challenges.create(student_id, 703, ["turn_left"], "")
            live_jpg = encode_jpeg(cv2.resize(mid_probe, (640, 360), interpolation=cv2.INTER_AREA), 88)
            with closing(sqlite3.connect(sandbox.verification_db)) as db:
                db.row_factory = sqlite3.Row
                row3 = db.execute("SELECT * FROM challenges WHERE id=?", (cid3,)).fetchone()
            _ = ver_visual.check_frame(row3, live_jpg, identity, liveness, time.perf_counter())
            with closing(sqlite3.connect(sandbox.verification_db)) as db:
                db.row_factory = sqlite3.Row
                row3_again = db.execute("SELECT * FROM challenges WHERE id=?", (cid3,)).fetchone()
            replay_out = ver_visual.check_frame(row3_again, live_jpg, identity, liveness, time.perf_counter())
            replay_admitted = bool(replay_out.get("verified") or replay_out.get("admission_token"))
            replay_blocked = (not replay_admitted) and replay_out.get("reason") == "fresh_frame_required"
            active_gate["exact_frame_replay_attack"]["tested"] += 1
            active_gate["exact_frame_replay_attack"]["admitted"] += int(replay_admitted)
            active_gate["exact_frame_replay_attack"]["blocked"] += int(replay_blocked)
            active_gate["exact_frame_replay_attack"]["final_reasons"].append(str(replay_out.get("reason")))

    n_holdout = len(manifest)
    passed = (
        n_holdout == 8
        and controls["admitted"] == n_holdout
        and passive["genuine_live"]["matched_live"] == n_holdout
        and passive["held_print_a4"]["spoof_rejected"] == n_holdout
        and passive["phone_screen_replay"]["spoof_rejected"] == n_holdout
        and all(reason == "perform_action" for reason in active_gate["prerecorded_video_replay_attack"]["final_reasons"])
        and all(reason == "spoof_suspected" for reason in active_gate["print_2d_pan_tilt_attack"]["final_reasons"])
        and passive["genuine_live"]["spoof_rejected"] == 0
        and all(st["admitted"] == 0 and st["blocked"] == n_holdout for st in active_gate.values())
    )

    report = {
        "benchmark": "stage3_pad_holdout_8_actors",
        "actors_evaluated": n_holdout,
        "passed": passed,
        "scripted_positive_control": controls,
        "layer1_passive_minifasnet": passive,
        "layer2_combined_challenge_gate": active_gate,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "pad_eval_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        md = [
            "# Stage 3 — Presentation Attack Detection (PAD) Regression Report",
            "",
            f"- **Regression subjects:** `{n_holdout}` RAVDESS actors (`Actors 05–12`)",
            "- **Scope note:** Attacks are digitally composited A4 prints, bezel phone replays, and bezel-free fullscreen video replays from real actor recordings (not separate physical camera captures such as OULU-NPU / Replay-Attack).",
            f"- **Fixture verdict:** **{'PASS' if passed else 'FAIL'}**",
            "",
            "## 1. Layer 1 — Passive Single-Frame `MiniFASNet` (`2.7×` Context Anti-Spoofing)",
            "",
            "| Presentation Type | Subjects | Live Match | `spoof_suspected` | Other Reject (`no_face` / `mismatch`) |",
            "| --- | --- | --- | --- | --- |",
            *[
                f"| `{kind}` | `{st['tested']}` | `{st['matched_live']}` | **`{st['spoof_rejected']}`** | `{st['other_rejected']}` |"
                for kind, st in passive.items()
            ],
            "",
            "## 2. Layer 2 — Combined Passive + Active 3D Challenge Gate (`visual.check_frame`)",
            "",
            f"Positive control with scripted gestures and real face comparisons: {controls['admitted']}/{controls['tested']} admitted.",
            "The fullscreen passive case is diagnostic only. These fixtures do not establish resistance to physical replay.",
            "",
            "| Attack Scenario | Attempts | Admission Tokens Issued | Blocked (`100%` target) | Sample Terminal Reasons |",
            "| --- | --- | --- | --- | --- |",
            *[
                f"| `{kind}` | `{st['tested']}` | **`{st['admitted']}`** | **`{st['blocked']} / {st['tested']}`** | `{', '.join(sorted(set(st['final_reasons'])))}` |"
                for kind, st in active_gate.items()
            ],
        ]
        (output_dir / "pad_eval_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache-dir", type=Path, default=RAVDESS_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--download-missing", action="store_true")
    args = parser.parse_args()
    rep = evaluate_pad(args.cache_dir, args.output_dir, allow_download=args.download_missing)
    print("[PadEval] passed=", rep["passed"])
    print("[PadEval] layer1_passive=", json.dumps(rep["layer1_passive_minifasnet"]))
    print("[PadEval] layer2_gate=", json.dumps({k: {kk: vv for kk, vv in v.items() if kk != "final_reasons"} for k, v in rep["layer2_combined_challenge_gate"].items()}))
    if not rep["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
