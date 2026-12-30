"""Stage 4: Multimodal real-world stress benchmark on real neural models.

Evaluates four non-biometric & cross-modal failure domains without threshold tuning:
  1. Smartphones (`YOLOv8n`): upright, 32° angled, 35% hand-occluded, 35% bottom-edge clipped,
     dim room (-1.3 EV + sensor noise), plus negative controls (0 false positives required).
  2. Desk 2nd Camera (`PaperReview` + `YOLOv8n`): perspective-tilted A4 sheet with stationary control,
     hand occluding border & pre-existing ink then withdrawing (0 false new-writing alerts),
     progressive handwriting confirmation, and smartphone overlapping sheet corner.
  3. Eyeglasses + Monitor Lens Glare (`Facenet512` + `MediaPipe`): 8 regression actors with simulated
     composited eyeglass rims + specular screen glare vs glassless enrollment portraits (0 false mismatches).
  4. Speech vs Household Noise SNR Sweep (`WebRTC VAD + Silero ONNX`): pure keyboard, brief cough,
     and HVAC hum controls (0 false `voice_activity`), plus real human speech mixed at +20/+10/+5/0 dB SNR.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
INFERENCE_DIR = REPO_ROOT / "Inference"
for _p in (str(REPO_ROOT), str(INFERENCE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from api.deps import get_audio_analyzer  # noqa: E402
from core.face_alignment import alignment_for, compare_frame  # noqa: E402
from core.paper_review import PaperReview  # noqa: E402
from models.identity_analyzer import IdentityAnalyzer  # noqa: E402
from models.liveness_analyzer import LivenessAnalyzer  # noqa: E402
from models.object_detector import ObjectDetector  # noqa: E402
from tests.ai_realism.scripts.prepare_real_mini_dataset import (  # noqa: E402
    DEFAULT_RAW_DIR,
    _draw_handwritten_line,
    _read_resample_16k,
    _render_eyeglasses_on_real_face,
    _wood_desk_background,
    ensure_raw_sources,
)
from tests.ai_realism.ravdess import (
    DEFAULT_CACHE_DIR as RAVDESS_CACHE_DIR,
    MANIFEST_PATH as RAVDESS_MANIFEST,
    ensure_ravdess_clip,
)
from tests.ai_realism.video_samples import encode_jpeg, sample_video_1fps

DEFAULT_OUT_DIR = REPO_ROOT / "tests" / "ai_realism" / "results" / "multimodal_stress"


def _load_phone_sprite(raw_dir: Path) -> np.ndarray:
    p = raw_dir / "imagenet_cellphone.jpg"
    if p.is_file():
        img = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if img is not None:
            return img
    raise FileNotFoundError("Missing cached imagenet_cellphone.jpg in raw_sources")


def _composite_phone(
    base_bgr: np.ndarray,
    phone_bgr: np.ndarray,
    *,
    x_center: int,
    y_center: int,
    width: int = 112,
    height: int = 228,
    angle_deg: float = 0.0,
    hand_occlusion: float = 0.0,
    dim_ev: float = 0.0,
) -> np.ndarray:
    canvas = base_bgr.copy()
    H, W = canvas.shape[:2]
    sprite = cv2.resize(phone_bgr, (width, height), interpolation=cv2.INTER_AREA)

    pad = max(width, height) + 40
    patch = np.zeros((pad, pad, 3), dtype=np.uint8)
    mask = np.zeros((pad, pad), dtype=np.uint8)
    ox, oy = (pad - width) // 2, (pad - height) // 2
    patch[oy : oy + height, ox : ox + width] = sprite
    mask[oy : oy + height, ox : ox + width] = 255

    if abs(angle_deg) > 0.1:
        rot = cv2.getRotationMatrix2D((pad / 2.0, pad / 2.0), angle_deg, 1.0)
        patch = cv2.warpAffine(patch, rot, (pad, pad), flags=cv2.INTER_LINEAR)
        mask = cv2.warpAffine(mask, rot, (pad, pad), flags=cv2.INTER_NEAREST)

    x0 = x_center - pad // 2
    y0 = y_center - pad // 2
    sx0, sy0 = max(0, -x0), max(0, -y0)
    dx0, dy0 = max(0, x0), max(0, y0)
    cw = min(pad - sx0, W - dx0)
    ch = min(pad - sy0, H - dy0)
    if cw > 0 and ch > 0:
        sub_p = patch[sy0 : sy0 + ch, sx0 : sx0 + cw]
        sub_m = mask[sy0 : sy0 + ch, sx0 : sx0 + cw] > 127
        roi = canvas[dy0 : dy0 + ch, dx0 : dx0 + cw]
        roi[sub_m] = sub_p[sub_m]

    if hand_occlusion > 0.0:
        # Warm skin fingers gripping lower portion of the phone
        occ_h = int(round(height * hand_occlusion))
        hy0 = min(H - 1, max(0, y_center + height // 2 - occ_h))
        hy1 = min(H, y_center + height // 2 + 12)
        hx0 = max(0, x_center - width // 2 - 8)
        hx1 = min(W, x_center + width // 2 + 8)
        if hy1 > hy0 and hx1 > hx0:
            for f_idx in range(3):
                fy = hy0 + int((f_idx + 0.5) * (hy1 - hy0) / 3.0)
                cv2.ellipse(
                    canvas,
                    (x_center, fy),
                    (max(12, (hx1 - hx0) // 2), max(7, (hy1 - hy0) // 5)),
                    0,
                    0,
                    360,
                    (126, 152, 194),
                    -1,
                    cv2.LINE_AA,
                )

    if dim_ev < 0.0:
        rng = np.random.default_rng(42)
        gain = float(2.0 ** dim_ev)
        noisy = canvas.astype(np.float32) * gain + rng.normal(0.0, 5.5, size=canvas.shape).astype(np.float32)
        canvas = np.clip(noisy, 0, 255).astype(np.uint8)
    return canvas


def _has_phone(detector: ObjectDetector, img: np.ndarray) -> bool:
    out = detector.detect(img)
    return any(v.get("type") == "cell phone" for v in out.get("violations", []))


def _evaluate_smartphones(detector: ObjectDetector, holdout_frames: list[np.ndarray], phone_bgr: np.ndarray, raw_dir: Path) -> dict:
    conditions = {
        "upright_visible": lambda f: _composite_phone(f, phone_bgr, x_center=490, y_center=235),
        "angled_32deg": lambda f: _composite_phone(f, phone_bgr, x_center=485, y_center=235, angle_deg=32.0),
        "hand_occluded_35pct": lambda f: _composite_phone(f, phone_bgr, x_center=490, y_center=230, hand_occlusion=0.35),
        "edge_clipped_bottom_35pct": lambda f: _composite_phone(f, phone_bgr, x_center=490, y_center=326),
        "dim_room_minus_1_3ev": lambda f: _composite_phone(f, phone_bgr, x_center=490, y_center=235, dim_ev=-1.3),
        "extreme_diagnostic_65pct_occluded_dark_2_2ev": lambda f: _composite_phone(
            f, phone_bgr, x_center=490, y_center=342, angle_deg=44.0, hand_occlusion=0.65, dim_ev=-2.2
        ),
    }
    results: dict[str, dict] = {}
    bases = [cv2.resize(f, (640, 360), interpolation=cv2.INTER_AREA) for f in holdout_frames[:6]]
    for name, transform in conditions.items():
        hits = sum(_has_phone(detector, transform(b)) for b in bases)
        results[name] = {"tested": len(bases), "detected": hits, "recall": round(hits / len(bases), 3)}

    # Clean negative controls (6 holdout webcam frames + wood desk + optional binder/notebook photos)
    negatives: list[np.ndarray] = list(bases)
    negatives.append(_wood_desk_background(360, 640))
    for extra in ("imagenet_binder.jpg", "imagenet_notebook.jpg", "imagenet_bookjacket.jpg"):
        p = raw_dir / extra
        if p.is_file():
            im = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if im is not None:
                negatives.append(cv2.resize(im, (640, 360), interpolation=cv2.INTER_AREA))
    false_pos = sum(_has_phone(detector, neg) for neg in negatives)
    results["clean_negative_controls"] = {"tested": len(negatives), "false_positives": false_pos}
    return results


def _evaluate_desk_paper_and_hand(detector: ObjectDetector, phone_bgr: np.ndarray) -> dict:
    h, w = 480, 640
    desk_bg = _wood_desk_background(h, w)
    pw, ph = 340, 440
    ys = np.arange(ph, dtype=np.int32)[:, None]
    xs = np.arange(pw, dtype=np.int32)[None, :]
    fiber = (((xs * 53 + ys * 97) ^ (xs * 13)) % 5) - 2
    blank = np.stack(
        [
            np.clip(232 + fiber, 220, 248).astype(np.uint8),
            np.clip(236 + fiber, 220, 250).astype(np.uint8),
            np.clip(238 + fiber, 220, 252).astype(np.uint8),
        ],
        axis=-1,
    )
    _draw_handwritten_line(blank, 46, 36, 220, 0.4)

    prewritten = blank.copy()
    _draw_handwritten_line(prewritten, 120, 36, 290, 1.2)
    _draw_handwritten_line(prewritten, 152, 36, 275, 2.0)

    newly_written = prewritten.copy()
    _draw_handwritten_line(newly_written, 220, 36, 300, 3.3)
    _draw_handwritten_line(newly_written, 252, 36, 268, 4.1)

    # 16-degree perspective-tilted A4 trapezoid on desk
    src = np.float32([[0, 0], [pw - 1, 0], [pw - 1, ph - 1], [0, ph - 1]])
    dst = np.float32([[172, 54], [472, 38], [508, 432], [136, 442]])
    mat = cv2.getPerspectiveTransform(src, dst)

    def render_desk(page: np.ndarray, second: int, *, hand_over_edge: bool = False, phone_corner: bool = False) -> np.ndarray:
        jx = 0.5 * math.sin(second * 0.4)
        cur_dst = dst + np.float32([[jx, 0.0]])
        cur_mat = cv2.getPerspectiveTransform(src, cur_dst)
        scene = desk_bg.copy()
        warped = cv2.warpPerspective(page, cur_mat, (w, h), flags=cv2.INTER_LINEAR)
        mask = cv2.warpPerspective(np.full((ph, pw), 255, dtype=np.uint8), cur_mat, (w, h), flags=cv2.INTER_NEAREST)
        scene[mask > 127] = warped[mask > 127]
        if hand_over_edge:
            # Warm skin forearm + hand occluding right border & covering part of pre-existing ink
            pts = np.array([[639, 250], [370, 185], [352, 232], [639, 340]], dtype=np.int32)
            cv2.fillConvexPoly(scene, pts, (124, 152, 196), cv2.LINE_AA)
            cv2.ellipse(scene, (366, 208), (38, 26), -12, 0, 360, (128, 156, 200), -1, cv2.LINE_AA)
        if phone_corner:
            ps = cv2.resize(phone_bgr, (112, 228), interpolation=cv2.INTER_AREA)
            scene[220 : 220 + 228, 496 : 496 + 112] = ps
        return scene

    # Case A: Stationary tilted page
    pr_clean = PaperReview()
    for sec in range(8):
        pr_clean.observe(render_desk(blank, sec), sec)

    # Case B: Hand enters covering right border & existing writing (t=2..4), then withdraws uncovering existing ink (t=5..8)
    pr_hand = PaperReview()
    for sec in range(9):
        pr_hand.observe(render_desk(prewritten, sec, hand_over_edge=(2 <= sec <= 4)), sec)

    # Case C: Hand enters (t=2..3), writes new lines, withdraws leaving new lines visible (t=4..7)
    pr_write = PaperReview()
    for sec in range(8):
        pg = prewritten if sec < 3 else newly_written
        pr_write.observe(render_desk(pg, sec, hand_over_edge=(sec in (2, 3))), sec)

    # Case D: Smartphone overlapping tilted sheet corner
    phone_scene = render_desk(prewritten, 0, phone_corner=True)
    pr_phone = PaperReview()
    pr_phone.observe(phone_scene, 0)
    phone_detected = _has_phone(detector, phone_scene)

    return {
        "stationary_tilted_sheet": {"visible": pr_clean.visible, "compared": pr_clean.compared, "changes": list(pr_clean.changes)},
        "hand_occluding_border_no_new_ink": {"visible": pr_hand.visible, "compared": pr_hand.compared, "changes": list(pr_hand.changes)},
        "hand_writing_then_withdraw": {"visible": pr_write.visible, "compared": pr_write.compared, "changes": list(pr_write.changes)},
        "phone_overlapping_sheet_corner": {"phone_detected": phone_detected, "paper_corners_recovered": pr_phone.corners is not None},
    }


def _evaluate_glasses_glare(
    liveness: LivenessAnalyzer,
    identity: IdentityAnalyzer,
    references: list[bytes],
    probes: list[np.ndarray],
) -> dict:
    matched = mismatched = inconclusive = 0
    max_dist = 0.0
    for ref_jpg, probe_bgr in zip(references, probes):
        resized = cv2.resize(probe_bgr, (640, 360), interpolation=cv2.INTER_AREA)
        glared = _render_eyeglasses_on_real_face([resized])[0]
        jpg = encode_jpeg(glared, 86)
        pose = liveness.analyze_continuous(jpg)
        res = compare_frame(identity, ref_jpg, jpg, False, alignment_for(pose))
        dist = res.get("distance")
        if res.get("match"):
            matched += 1
            if dist is not None:
                max_dist = round(max(max_dist, float(dist)), 4)
        elif res.get("reason") == "face_mismatch" and dist is not None:
            mismatched += 1
        else:
            inconclusive += 1
    return {
        "subjects": len(references),
        "matched": matched,
        "false_mismatches": mismatched,
        "inconclusive": inconclusive,
        "max_distance": max_dist,
    }


def _rms(sig: np.ndarray) -> float:
    x = sig.astype(np.float64)
    return float(np.sqrt(np.mean(x * x)) + 1e-9)


def _slice_10s(samples: np.ndarray, sr: int = 16000) -> np.ndarray:
    need = 10 * sr
    if len(samples) >= need:
        start = min(sr // 2, len(samples) - need)
        return samples[start : start + need].copy()
    reps = int(math.ceil(need / max(1, len(samples))))
    return np.tile(samples, reps)[:need].copy()


def _evaluate_audio_snr(raw_dir: Path) -> dict:
    # Production `core.audio.window` evaluates a 10-second sliding PCM window (>3.0s voiced threshold).
    audio = get_audio_analyzer()
    sr = 16000
    speech = _slice_10s(_read_resample_16k(raw_dir / "jfk_speech.wav"))
    kbd_raw = _read_resample_16k(raw_dir / "esc50_keyboard_cc0.wav", gain=0.45)
    keyboard_continuous = _slice_10s(kbd_raw)

    # Brief single cough (~1.1s burst inside a 10s room window)
    cough_full = _read_resample_16k(raw_dir / "esc50_cough_cc0.wav", gain=0.85)
    brief_cough = np.zeros(10 * sr, dtype=np.int16)
    burst = cough_full[: int(1.1 * sr)]
    brief_cough[2 * sr : 2 * sr + len(burst)] = burst

    # Continuous HVAC / laptop fan hum (60 Hz + 120 Hz + broadband room hiss across 10s)
    rng = np.random.default_rng(2026)
    t = np.arange(10 * sr, dtype=np.float64) / sr
    fan_float = 650.0 * np.sin(2 * np.pi * 60.0 * t) + 380.0 * np.sin(2 * np.pi * 120.0 * t) + rng.normal(0.0, 420.0, len(t))
    fan = np.clip(fan_float, -32000, 32000).astype(np.int16)

    noise_controls = {}
    for name, clip in (
        ("keyboard_typing_10s", keyboard_continuous),
        ("brief_cough_10s", brief_cough),
        ("hvac_fan_hum_10s", fan),
        ("keyboard_plus_fan_10s", np.clip(keyboard_continuous.astype(np.int32) + fan.astype(np.int32), -32767, 32767).astype(np.int16)),
    ):
        res = audio.analyze(clip.tobytes(), sr)
        noise_controls[name] = {
            "violation": bool(res["violation"]),
            "speech_seconds": res["speech_seconds"],
            "detector": res["detector"],
        }

    # Normalize 10s clean speech to moderate conversational RMS (~3600 int16)
    speech_f = speech.astype(np.float64) * (3600.0 / _rms(speech))
    bg_mix_f = 0.65 * keyboard_continuous.astype(np.float64) + 0.35 * fan.astype(np.float64)
    bg_unit = bg_mix_f / _rms(bg_mix_f)

    snr_sweep = {}
    clean_res = audio.analyze(np.clip(speech_f, -32767, 32767).astype(np.int16).tobytes(), sr)
    snr_sweep["clean_speech"] = {
        "detected": bool(clean_res["violation"]),
        "speech_seconds": clean_res["speech_seconds"],
        "detector": clean_res["detector"],
    }
    s_rms = _rms(speech_f)
    for snr_db in (20, 10, 5, 0):
        noise_rms = s_rms / (10.0 ** (snr_db / 20.0))
        mixed = np.clip(speech_f + bg_unit * noise_rms, -32767, 32767).astype(np.int16)
        res = audio.analyze(mixed.tobytes(), sr)
        snr_sweep[f"snr_plus_{snr_db}dB"] = {
            "detected": bool(res["violation"]),
            "speech_seconds": res["speech_seconds"],
            "detector": res["detector"],
        }

    return {"noise_negative_controls": noise_controls, "speech_snr_sweep": snr_sweep}


def run_multimodal_stress(
    raw_dir: Path = DEFAULT_RAW_DIR,
    ravdess_dir: Path = RAVDESS_CACHE_DIR,
    output_dir: Path | None = DEFAULT_OUT_DIR,
) -> dict:
    cv2.setNumThreads(1)
    ensure_raw_sources(raw_dir)
    manifest = [e for e in json.loads(RAVDESS_MANIFEST.read_text(encoding="utf-8")) if e["split"] == "holdout"]

    liveness = LivenessAnalyzer()
    identity = IdentityAnalyzer(liveness=liveness)
    detector = ObjectDetector()

    refs: list[bytes] = []
    mid_probes: list[np.ndarray] = []
    for entry in manifest:
        actor = entry["actor"]
        rc = ensure_ravdess_clip(ravdess_dir, actor, entry["reference"], allow_download=False)
        pc = ensure_ravdess_clip(ravdess_dir, actor, entry["probe"], allow_download=False)
        refs.append(encode_jpeg(sample_video_1fps(rc)[1], 90))
        pframes = sample_video_1fps(pc)
        mid_probes.append(pframes[len(pframes) // 2])

    phone_bgr = _load_phone_sprite(raw_dir)
    smartphones = _evaluate_smartphones(detector, mid_probes, phone_bgr, raw_dir)
    desk = _evaluate_desk_paper_and_hand(detector, phone_bgr)
    glasses = _evaluate_glasses_glare(liveness, identity, refs, mid_probes)
    audio = _evaluate_audio_snr(raw_dir)

    passed = (
        smartphones["clean_negative_controls"]["false_positives"] == 0
        and all(smartphones[case]["tested"] == 6 and smartphones[case]["detected"] == 6
                for case in ("upright_visible", "angled_32deg", "hand_occluded_35pct",
                             "edge_clipped_bottom_35pct", "dim_room_minus_1_3ev"))
        and len(desk["stationary_tilted_sheet"]["changes"]) == 0
        and desk["stationary_tilted_sheet"]["visible"] >= 6
        and len(desk["hand_occluding_border_no_new_ink"]["changes"]) == 0
        and desk["hand_occluding_border_no_new_ink"]["visible"] >= 5
        and len(desk["hand_writing_then_withdraw"]["changes"]) >= 1
        and desk["phone_overlapping_sheet_corner"]["phone_detected"]
        and glasses["false_mismatches"] == 0
        and glasses["matched"] == 8
        and all(not v["violation"] for v in audio["noise_negative_controls"].values())
        and audio["speech_snr_sweep"]["clean_speech"]["detected"]
        and audio["speech_snr_sweep"]["snr_plus_20dB"]["detected"]
        and audio["speech_snr_sweep"]["snr_plus_10dB"]["detected"]
    )

    report = {
        "benchmark": "stage4_multimodal_stress",
        "passed": passed,
        "smartphones_yolov8n": smartphones,
        "desk_paper_and_hand": desk,
        "glasses_and_glare_holdout": glasses,
        "audio_noise_and_snr": audio,
    }

    if output_dir is not None:
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "multimodal_stress_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        md = [
            "# Stage 4 — Multimodal Real-World Stress Report",
            "",
            f"- **Overall Verdict:** **{'PASS' if passed else 'FAIL'}**",
            "",
            "## 1. Smartphone Detection Boundary (`YOLOv8n`, `conf >= 0.50`)",
            "",
            "| Condition | Tested | Detected / False Positives | Recall |",
            "| --- | --- | --- | --- |",
            *[
                f"| `{k}` | `{v['tested']}` | `{v['detected']}` | **`{v['recall']}`** |"
                for k, v in smartphones.items()
                if k != "clean_negative_controls"
            ],
            f"| `clean_negative_controls` | `{smartphones['clean_negative_controls']['tested']}` | **`{smartphones['clean_negative_controls']['false_positives']}` FP** | — |",
            "",
            "## 2. Desk 2nd Camera — Perspective Paper, Hand Border Occlusion & Writing (`PaperReview`)",
            "",
            f"- `stationary_tilted_sheet`: visible=`{desk['stationary_tilted_sheet']['visible']}`, compared=`{desk['stationary_tilted_sheet']['compared']}`, changes=`{desk['stationary_tilted_sheet']['changes']}`",
            f"- `hand_occluding_border_no_new_ink`: visible=`{desk['hand_occluding_border_no_new_ink']['visible']}`, compared=`{desk['hand_occluding_border_no_new_ink']['compared']}`, changes=`{desk['hand_occluding_border_no_new_ink']['changes']}`",
            f"- `hand_writing_then_withdraw`: visible=`{desk['hand_writing_then_withdraw']['visible']}`, compared=`{desk['hand_writing_then_withdraw']['compared']}`, changes=`{desk['hand_writing_then_withdraw']['changes']}`",
            f"- `phone_overlapping_sheet_corner`: phone_detected=`{desk['phone_overlapping_sheet_corner']['phone_detected']}`, paper_corners_recovered=`{desk['phone_overlapping_sheet_corner']['paper_corners_recovered']}`",
            "",
            "## 3. Eyeglasses + Monitor Glare on 8 Regression Actors (`Facenet512`)",
            "",
            f"- Matched: **`{glasses['matched']} / {glasses['subjects']}`** · False mismatches: **`{glasses['false_mismatches']}`** · Max cosine distance: `{glasses['max_distance']}`",
            "",
            "## 4. Speech vs Household Noise SNR Sweep (`WebRTC VAD + Silero ONNX`)",
            "",
            "### Pure Household Noise Negative Controls (`0` false alerts required)",
            *[
                f"- `{k}`: violation=`{v['violation']}` (`speech_seconds={v['speech_seconds']}s`, detector=`{v['detector']}`)"
                for k, v in audio["noise_negative_controls"].items()
            ],
            "",
            "### Real Human Speech + Keyboard/HVAC Noise SNR Sweep",
            *[
                f"- `{k}`: detected=`{v['detected']}` (`speech_seconds={v['speech_seconds']}s`, detector=`{v['detector']}`)"
                for k, v in audio["speech_snr_sweep"].items()
            ],
        ]
        (output_dir / "multimodal_stress_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--ravdess-dir", type=Path, default=RAVDESS_CACHE_DIR)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = parser.parse_args()
    rep = run_multimodal_stress(args.raw_dir, args.ravdess_dir, args.output_dir)
    print("[MultimodalStress] passed=", rep["passed"])
    print("[MultimodalStress] smartphones=", json.dumps(rep["smartphones_yolov8n"]))
    print("[MultimodalStress] desk=", json.dumps(rep["desk_paper_and_hand"]))
    print("[MultimodalStress] glasses=", json.dumps(rep["glasses_and_glare_holdout"]))
    print("[MultimodalStress] audio=", json.dumps(rep["audio_noise_and_snr"]))
    if not rep["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
