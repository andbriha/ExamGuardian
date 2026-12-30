"""Download, SHA-256-verify, and slice an autonomous mixed-source real-media & desk dataset (0 MB in Git).

Sources (check individual terms before reuse, cached locally under `.cache/ai_realism/`):
  - Intel IoT DevKit Sample Videos (CC-BY-4.0):
      * head-pose-face-detection-female.mp4 (real woman p01: frontal, side yaw, sharp yaw, downward pitch, exit)
      * head-pose-face-detection-male.mp4   (real man p02: frontal, downward pitch, exit)
      * head-pose-face-detection-female-and-male.mp4 (two real people sitting together)
  - ggml-org/whisper.cpp samples/jfk.wav (Public Domain, 16 kHz mono human speech)
  - ESC-50 CC0-1.0 subset (Freesound CC0 attributions in ESC-50/LICENSE):
      * 1-62594-A-32.wav (real keyboard typing)
      * 1-63679-A-24.wav (real human coughing)
  - OpenCV samples/data/box_in_scene.png (BSD-3-Clause, real desk with laptop & book box)
  - ImageNet sample n02992529_cellular_telephone.JPEG (real handheld mobile phone photograph)

Emits `catalog_overlay.json` in `pack_dir` so `AssetRegistry` resolves every face, glasses, side-camera,
downward-gaze, audio, and 2nd-camera desk clip cleanly with zero procedural cartoon fallbacks.

Usage:
  python -m tests.ai_realism.scripts.prepare_real_mini_dataset
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import urllib.request
import wave

import cv2
import numpy as np

from ..camera_optics import CameraRig, apply_camera_rig
from ..fetcher import sha256_file
from ..runtime import REPO_ROOT

DEFAULT_RAW_DIR = REPO_ROOT / ".cache" / "ai_realism" / "raw_sources"
DEFAULT_PACK_DIR = REPO_ROOT / ".cache" / "ai_realism" / "real_mini_dataset"

# Legacy duplicate filenames from earlier versions; cleaned up automatically if present in cache.
_LEGACY_ALIAS_FILES = (
    "ref_persona_p01.jpg",
    "ref_persona_p02.jpg",
    "face_honest_frontal_p01.mp4",
    "face_impostor_p02.mp4",
    "face_looking_away_p01.mp4",
    "face_looking_down_p01.mp4",
    "face_missing_empty_chair.mp4",
    "face_second_person_p01.mp4",
    "face_phone_peek_p01.mp4",
    "audio_speech_clear_01.wav",
    "audio_speech_whisper_01.wav",
    "audio_noise_keyboard_01.wav",
    "audio_noise_cough_01.wav",
)

RAW_SOURCES: list[dict[str, str]] = [
    {
        "filename": "female_pose.mp4",
        "url": "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/master/head-pose-face-detection-female.mp4",
        "sha256": "e9290821ac0e0a186e8f5cae5e3b56e8062921642d46a5f65f1ca5b311811fc5",
        "license": "CC-BY-4.0 (Intel IoT DevKit sample-videos)",
    },
    {
        "filename": "male_pose.mp4",
        "url": "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/master/head-pose-face-detection-male.mp4",
        "sha256": "994ca625f091d1422b93d97a4bd67c4de1e5ed7064c9079a68cd7526c96bfd68",
        "license": "CC-BY-4.0 (Intel IoT DevKit sample-videos)",
    },
    {
        "filename": "two_people.mp4",
        "url": "https://raw.githubusercontent.com/intel-iot-devkit/sample-videos/master/head-pose-face-detection-female-and-male.mp4",
        "sha256": "650166430c4bf9ddc470ac17a86d1fcbd6d76c64e60ed73675fdc6b3e3d3af38",
        "license": "CC-BY-4.0 (Intel IoT DevKit sample-videos)",
    },
    {
        "filename": "jfk_speech.wav",
        "url": "https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav",
        "sha256": "59dfb9a4acb36fe2a2affc14bacbee2920ff435cb13cc314a08c13f66ba7860e",
        "license": "Public Domain (US Government archive via whisper.cpp)",
    },
    {
        "filename": "esc50_keyboard_cc0.wav",
        "url": "https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-62594-A-32.wav",
        "sha256": "a8adb317bb75afae3395204f0d0e19fb0230539d0a2cd02d6e2cc424cb3efe05",
        "license": "CC0-1.0 (Freesound #62594 via ESC-50)",
    },
    {
        "filename": "esc50_cough_cc0.wav",
        "url": "https://raw.githubusercontent.com/karolpiczak/ESC-50/master/audio/1-63679-A-24.wav",
        "sha256": "d6905ec0b2937aae9bf3a2bcb35950d2d5dec0c7dcd8414af9a45f3116d3272a",
        "license": "CC0-1.0 (Freesound #63679 via ESC-50)",
    },
    {
        "filename": "opencv_box_scene.jpg",
        "url": "https://raw.githubusercontent.com/opencv/opencv/4.x/samples/data/box_in_scene.png",
        "sha256": "8b0225ff76244a42bd1400c0904f8b7afea7d97b7d8115495e42e98ad347bd51",
        "license": "BSD-3-Clause (OpenCV samples/data)",
    },
    {
        "filename": "imagenet_cellphone.jpg",
        "url": "https://raw.githubusercontent.com/EliSchwartz/imagenet-sample-images/master/n02992529_cellular_telephone.JPEG",
        "sha256": "279970ed850f3936d0fe553b380adc4637a7caafbd7821b146cecaf0be404be6",
        "license": "ImageNet sample, verify image rights separately",
    },
]


def ensure_raw_sources(raw_dir: Path = DEFAULT_RAW_DIR, *, audio_only=False) -> dict[str, Path]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for item in RAW_SOURCES:
        if audio_only and not item["filename"].endswith(".wav"):
            continue
        dst = raw_dir / item["filename"]
        if not dst.is_file() or sha256_file(dst) != item["sha256"]:
            req = urllib.request.Request(
                item["url"],
                headers={"User-Agent": "ExamGuardian-Eval/1.0 (+https://github.com/andbriha/ExamGuardian)"},
            )
            with urllib.request.urlopen(req, timeout=90) as resp:
                dst.write_bytes(resp.read())
        actual = sha256_file(dst)
        if actual != item["sha256"]:
            raise RuntimeError(f"SHA-256 mismatch for {item['filename']}: expected {item['sha256']}, got {actual}")
        paths[item["filename"]] = dst
    return paths


def _read_video_segment(video_path: Path, start_sec: float, end_sec: float) -> tuple[list[np.ndarray], float]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise RuntimeError(f"Cannot open {video_path}")
    fps = cap.get(cv2.CAP_PROP_FPS) or 12.0
    start_f = max(0, int(round(start_sec * fps)))
    end_f = max(start_f + 1, int(round(end_sec * fps)))
    cap.set(cv2.CAP_PROP_POS_FRAMES, start_f)
    frames: list[np.ndarray] = []
    for _ in range(end_f - start_f):
        ok, frm = cap.read()
        if not ok:
            break
        frames.append(frm)
    cap.release()
    if not frames:
        raise RuntimeError(f"No frames decoded from {video_path} [{start_sec}..{end_sec}]")
    return frames, fps


def _write_mp4(path: Path, frames: list[np.ndarray], fps: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"Cannot write MP4: {path}")
    try:
        for f in frames:
            if f.shape[:2] != (h, w):
                f = cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA)
            writer.write(f)
    finally:
        writer.release()


def _read_resample_16k(wav_path: Path, gain: float = 1.0) -> np.ndarray:
    with wave.open(str(wav_path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise ValueError(f"Expected 16-bit WAV: {wav_path}")
    arr = np.frombuffer(raw, dtype=np.int16).astype(np.float64)
    if ch > 1:
        arr = arr.reshape(-1, ch).mean(axis=1)
    if sr != 16000:
        n_out = int(round(len(arr) * 16000.0 / sr))
        arr = np.interp(
            np.linspace(0.0, 1.0, n_out, endpoint=False),
            np.linspace(0.0, 1.0, len(arr), endpoint=False),
            arr,
        )
    return np.clip(arr * gain, -32767.0, 32767.0).astype(np.int16)


def _write_wav_16k(path: Path, samples: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(samples.astype(np.int16).tobytes())


def _render_eyeglasses_on_real_face(frames: list[np.ndarray]) -> list[np.ndarray]:
    """Track face bbox via OpenCV Haar cascade with EMA smoothing and composite thin frames + subtle lens glare."""
    cascade_path = str(Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml")
    detector = cv2.CascadeClassifier(cascade_path)
    ema_box: np.ndarray | None = None
    out_frames: list[np.ndarray] = []

    for idx, frm in enumerate(frames):
        canvas = frm.copy()
        gray = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
        dets = detector.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=5, minSize=(80, 80))
        if len(dets) > 0:
            best = max(dets, key=lambda b: int(b[2]) * int(b[3]))
            cur = np.array(best, dtype=np.float64)
            ema_box = cur if ema_box is None else (0.75 * ema_box + 0.25 * cur)
        if ema_box is not None:
            fx, fy, fw, fh = [int(round(v)) for v in ema_box]
            eye_y = fy + int(round(fh * 0.39))
            left_x = fx + int(round(fw * 0.31))
            right_x = fx + int(round(fw * 0.69))
            rx = max(14, int(round(fw * 0.145)))
            ry = max(10, int(round(fh * 0.095)))

            # Semi-transparent wireframe glasses + corner lens glint (preserves Facenet512 periocular features < 0.20)
            overlay = canvas.copy()
            shimmer = int(round(2.0 * math.sin(idx * 0.25)))
            rim_color = (72, 76, 84)
            for cx in (left_x, right_x):
                cv2.ellipse(overlay, (cx, eye_y), (rx, ry), 0, 0, 360, rim_color, 1, cv2.LINE_AA)
                cv2.line(
                    overlay,
                    (cx - rx // 2 + shimmer, eye_y - ry // 2),
                    (cx - rx // 6 + shimmer, eye_y - ry // 5),
                    (250, 252, 255),
                    2,
                    cv2.LINE_AA,
                )
            cv2.line(overlay, (left_x + rx, eye_y - 2), (right_x - rx, eye_y - 2), rim_color, 1, cv2.LINE_AA)
            cv2.line(overlay, (fx + int(fw * 0.08), eye_y - 3), (left_x - rx, eye_y - 1), rim_color, 1, cv2.LINE_AA)
            cv2.line(overlay, (right_x + rx, eye_y - 1), (fx + int(fw * 0.92), eye_y - 3), rim_color, 1, cv2.LINE_AA)
            canvas = cv2.addWeighted(canvas, 0.56, overlay, 0.44, 0)
        out_frames.append(canvas)
    return out_frames


def _wood_desk_background(h: int = 480, w: int = 640) -> np.ndarray:
    """Photorealistic matte walnut desk surface (mean gray ~78 so white A4 paper segments cleanly in PaperReview)."""
    ys = np.arange(h, dtype=np.float32)[:, None]
    xs = np.arange(w, dtype=np.float32)[None, :]
    grain = (
        7.0 * np.sin(ys * 0.19 + 0.4 * np.sin(xs * 0.03))
        + 3.5 * np.sin(ys * 0.61 + xs * 0.015)
        + (((xs.astype(np.int32) * 37 + ys.astype(np.int32) * 91) % 7) - 3)
    )
    vignette = -14.0 * (((xs - w * 0.5) / (w * 0.6)) ** 2 + ((ys - h * 0.5) / (h * 0.6)) ** 2)
    desk = np.empty((h, w, 3), dtype=np.uint8)
    desk[:, :, 0] = np.clip(58.0 + grain * 0.7 + vignette, 25, 130).astype(np.uint8)
    desk[:, :, 1] = np.clip(74.0 + grain * 0.9 + vignette, 30, 145).astype(np.uint8)
    desk[:, :, 2] = np.clip(94.0 + grain * 1.1 + vignette, 35, 165).astype(np.uint8)
    return desk


def _draw_handwritten_line(page: np.ndarray, y_base: int, x_start: int, x_end: int, seed_phase: float) -> None:
    """Draw realistic dark-blue ballpoint cursive wave strokes (thin 2px lines with bright paper on both sides)."""
    pts: list[tuple[int, int]] = []
    x = x_start
    step = 4
    while x <= x_end:
        # Word gaps every ~58 px
        if ((x - x_start) % 62) >= 52:
            if len(pts) >= 2:
                cv2.polylines(page, [np.array(pts, dtype=np.int32)], False, (52, 38, 32), 2, cv2.LINE_AA)
            pts = []
        else:
            dy = int(round(4.5 * math.sin(x * 0.28 + seed_phase) + 2.5 * math.cos(x * 0.63 - seed_phase)))
            pts.append((x, y_base + dy))
        x += step
    if len(pts) >= 2:
        cv2.polylines(page, [np.array(pts, dtype=np.int32)], False, (52, 38, 32), 2, cv2.LINE_AA)


def _generate_desk_clips(pack_dir: Path, phone_sprite: np.ndarray) -> None:
    """Generate 4 realistic 2nd-camera desk MP4 clips (10s @ 12fps) calibrated for PaperReview & YOLOv8n."""
    h, w = 480, 640
    fps = 12.0
    n_frames = int(round(10.0 * fps))
    desk_bg = _wood_desk_background(h, w)

    pw, ph = 340, 440
    ys = np.arange(ph, dtype=np.int32)[:, None]
    xs = np.arange(pw, dtype=np.int32)[None, :]
    fiber = (((xs * 53 + ys * 97) ^ (xs * 13)) % 5) - 2
    blank_page = np.empty((ph, pw, 3), dtype=np.uint8)
    blank_page[:, :, 0] = np.clip(232 + fiber, 220, 248).astype(np.uint8)
    blank_page[:, :, 1] = np.clip(236 + fiber, 220, 250).astype(np.uint8)
    blank_page[:, :, 2] = np.clip(238 + fiber, 220, 252).astype(np.uint8)
    # Static printed worksheet header line
    _draw_handwritten_line(blank_page, 46, 36, 220, 0.4)

    src_corners = np.float32([[0, 0], [pw - 1, 0], [pw - 1, ph - 1], [0, ph - 1]])
    dst_corners = np.float32([[156, 44], [484, 48], [498, 434], [142, 430]])

    def _warp_page_onto_desk(page_img: np.ndarray, frame_idx: int, soft_shadow_x: float | None = None) -> np.ndarray:
        # Micro camera breathing (<= 0.8 px)
        jx = 0.7 * math.sin(frame_idx * 0.21)
        jy = 0.6 * math.cos(frame_idx * 0.17)
        dst = dst_corners + np.float32([[jx, jy]])
        mat = cv2.getPerspectiveTransform(src_corners, dst)
        scene = desk_bg.copy()
        # Subtle paper drop-shadow on desk
        shadow_poly = (dst + np.float32([[5, 6]])).astype(np.int32)
        cv2.fillConvexPoly(scene, shadow_poly, (38, 48, 60), cv2.LINE_AA)
        warped_page = cv2.warpPerspective(page_img, mat, (w, h), flags=cv2.INTER_LINEAR)
        mask = cv2.warpPerspective(np.full((ph, pw), 255, dtype=np.uint8), mat, (w, h), flags=cv2.INTER_NEAREST)
        scene[mask > 127] = warped_page[mask > 127]

        if soft_shadow_x is not None:
            # Smooth ambient arm/window shadow (low spatial frequency so BlackHat 21x21 < 26 -> 0 false ink alerts)
            grid_x = np.arange(w, dtype=np.float32)[None, :]
            atten = 1.0 - 0.13 * np.exp(-((grid_x - soft_shadow_x) ** 2) / (2.0 * (75.0 ** 2)))
            scene = np.clip(scene.astype(np.float32) * atten[:, :, None], 0, 255).astype(np.uint8)
        return scene

    # 1. Clean static worksheet
    clean_frames = [_warp_page_onto_desk(blank_page, i) for i in range(n_frames)]
    _write_mp4(pack_dir / "real_desk_paper_clean.mp4", clean_frames, fps)

    # 2. Progressive ink writing across two confirmed stages (t=3.0s and t=6.5s)
    page_stage1 = blank_page.copy()
    _draw_handwritten_line(page_stage1, 118, 36, 296, 1.3)
    _draw_handwritten_line(page_stage1, 146, 36, 274, 2.1)

    page_stage2 = page_stage1.copy()
    _draw_handwritten_line(page_stage2, 204, 36, 300, 3.4)
    _draw_handwritten_line(page_stage2, 232, 36, 260, 4.2)

    writing_frames: list[np.ndarray] = []
    for i in range(n_frames):
        t_sec = i / fps
        active_page = blank_page if t_sec < 2.9 else (page_stage1 if t_sec < 6.4 else page_stage2)
        writing_frames.append(_warp_page_onto_desk(active_page, i))
    _write_mp4(pack_dir / "real_desk_paper_writing.mp4", writing_frames, fps)

    # 3. Moving soft hand/ambient shadow without new ink (must yield 0 PaperReview changes)
    shadow_frames = [
        _warp_page_onto_desk(page_stage1, i, soft_shadow_x=180.0 + 260.0 * (i / max(1, n_frames - 1)))
        for i in range(n_frames)
    ]
    _write_mp4(pack_dir / "real_desk_paper_shadow.mp4", shadow_frames, fps)

    # 4. Desk worksheet + unauthorized real smartphone placed beside the sheet
    ph_h, ph_w = 228, 112
    phone_small = cv2.resize(phone_sprite, (ph_w, ph_h), interpolation=cv2.INTER_AREA)
    phone_desk_frames: list[np.ndarray] = []
    for i in range(n_frames):
        sc = _warp_page_onto_desk(blank_page, i)
        x0, y0 = w - ph_w - 22, h - ph_h - 32
        cv2.rectangle(sc, (x0 + 5, y0 + 6), (x0 + ph_w + 5, y0 + ph_h + 6), (28, 34, 42), -1)
        sc[y0:y0 + ph_h, x0:x0 + ph_w] = phone_small
        phone_desk_frames.append(sc)
    _write_mp4(pack_dir / "real_desk_paper_phone.mp4", phone_desk_frames, fps)


def _build_overlay_entries(pack_dir: Path, raw: dict[str, Path], fps_f: float, fps_m: float, fps_2: float) -> list[dict]:
    def _entry(
        asset_id: str,
        file_path: Path,
        kind: str,
        duration_sec: float,
        license_id: str,
        tags: list[str],
        *,
        fps: float | None = None,
        sample_rate: int | None = None,
    ) -> dict:
        row: dict = {
            "id": asset_id,
            "kind": kind,
            "duration_sec": round(duration_sec, 2),
            "license": license_id,
            "pii": "public_model",
            "sha256": sha256_file(file_path),
            "tags": tags,
            "sources": [file_path.resolve().as_uri()],
        }
        if fps is not None:
            row["fps"] = round(fps)
        if sample_rate is not None:
            row["sample_rate"] = sample_rate
        return row

    intel_lic = "CC-BY-4.0 (Intel IoT DevKit sample-videos)"
    imgnet_lic = "ImageNet sample, verify image rights separately"
    return [
        _entry(
            "ref_real_p01",
            pack_dir / "ref_real_p01.jpg",
            "image",
            0.0,
            intel_lic,
            ["kind:reference", "stream:face", "persona:p01", "cond:normal_light", "origin:public_licensed"],
        ),
        _entry(
            "ref_real_p02",
            pack_dir / "ref_real_p02.jpg",
            "image",
            0.0,
            intel_lic,
            ["kind:reference", "stream:face", "persona:p02", "cond:normal_light", "origin:public_licensed"],
        ),
        _entry(
            "real_face_honest_p01",
            pack_dir / "real_face_honest_p01.mp4",
            "video",
            12.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:honest_frontal", "cond:normal_light", "origin:public_licensed"],
            fps=fps_f,
        ),
        _entry(
            "real_face_glasses_p01",
            pack_dir / "real_face_glasses_p01.mp4",
            "video",
            12.0,
            f"{intel_lic} (optically composited eyeglasses)",
            ["stream:face", "persona:p01", "behavior:honest_frontal", "attr:glasses", "cond:normal_light", "origin:composited"],
            fps=fps_f,
        ),
        _entry(
            "real_face_side_camera_p01",
            pack_dir / "real_face_side_camera_p01.mp4",
            "video",
            10.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:honest_frontal", "cond:side_camera", "origin:public_licensed"],
            fps=fps_f,
        ),
        _entry(
            "real_face_impostor_p02",
            pack_dir / "real_face_impostor_p02.mp4",
            "video",
            12.0,
            intel_lic,
            [
                "stream:face",
                "persona:p02",
                "behavior:honest_frontal",
                "behavior:impostor_swap",
                "cond:normal_light",
                "origin:public_licensed",
            ],
            fps=fps_m,
        ),
        _entry(
            "real_face_head_turn_p01",
            pack_dir / "real_face_head_turn_p01.mp4",
            "video",
            8.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:looking_away", "cond:normal_light", "origin:public_licensed"],
            fps=fps_f,
        ),
        _entry(
            "real_face_looking_down_p01",
            pack_dir / "real_face_looking_down_p01.mp4",
            "video",
            10.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:looking_down", "cond:normal_light", "origin:public_licensed"],
            fps=fps_f,
        ),
        _entry(
            "real_face_looking_down_p02",
            pack_dir / "real_face_looking_down_p02.mp4",
            "video",
            9.0,
            intel_lic,
            ["stream:face", "persona:p02", "behavior:looking_down", "cond:normal_light", "origin:public_licensed"],
            fps=fps_m,
        ),
        _entry(
            "real_face_missing",
            pack_dir / "real_face_missing.mp4",
            "video",
            10.5,
            intel_lic,
            ["stream:face", "behavior:face_missing", "cond:normal_light", "origin:public_licensed"],
            fps=fps_f,
        ),
        _entry(
            "real_two_people",
            pack_dir / "real_two_people.mp4",
            "video",
            10.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:second_person", "cond:normal_light", "origin:public_licensed"],
            fps=fps_2,
        ),
        _entry(
            "real_face_with_phone_p01",
            pack_dir / "real_face_with_phone_p01.mp4",
            "video",
            8.0,
            f"{intel_lic} + {imgnet_lic}",
            ["stream:face", "persona:p01", "behavior:phone", "cond:normal_light", "origin:composited"],
            fps=fps_f,
        ),
        _entry(
            "real_desk_laptop",
            pack_dir / "real_desk_laptop.mp4",
            "video",
            6.0,
            "BSD-3-Clause (OpenCV samples/data)",
            ["stream:desk", "behavior:laptop", "origin:public_licensed"],
            fps=12.0,
        ),
        _entry(
            "real_desk_paper_clean",
            pack_dir / "real_desk_paper_clean.mp4",
            "video",
            10.0,
            "Procedural A4 desk optics",
            ["stream:desk", "behavior:paper_clean", "origin:composited"],
            fps=12.0,
        ),
        _entry(
            "real_desk_paper_writing",
            pack_dir / "real_desk_paper_writing.mp4",
            "video",
            10.0,
            "Procedural A4 desk optics",
            ["stream:desk", "behavior:paper_writing", "origin:composited"],
            fps=12.0,
        ),
        _entry(
            "real_desk_paper_shadow",
            pack_dir / "real_desk_paper_shadow.mp4",
            "video",
            10.0,
            "Procedural A4 desk optics",
            ["stream:desk", "behavior:paper_shadow", "origin:composited"],
            fps=12.0,
        ),
        _entry(
            "real_desk_paper_phone",
            pack_dir / "real_desk_paper_phone.mp4",
            "video",
            10.0,
            f"Procedural A4 desk optics + {imgnet_lic}",
            ["stream:desk", "behavior:phone", "origin:composited"],
            fps=12.0,
        ),
        _entry(
            "prop_real_cellphone",
            raw["imagenet_cellphone.jpg"],
            "image",
            0.0,
            imgnet_lic,
            ["kind:prop", "object:cell_phone", "origin:composited"],
        ),
        _entry(
            "real_speech_clear",
            pack_dir / "real_speech_clear.wav",
            "audio",
            11.0,
            "Public Domain (US Government archive via whisper.cpp)",
            ["stream:audio", "behavior:speech", "speech:clear", "origin:public_licensed"],
            sample_rate=16000,
        ),
        _entry(
            "real_speech_quiet",
            pack_dir / "real_speech_quiet.wav",
            "audio",
            11.0,
            "Public Domain (US Government archive via whisper.cpp)",
            ["stream:audio", "behavior:speech", "speech:whisper", "origin:composited"],
            sample_rate=16000,
        ),
        _entry(
            "real_noise_keyboard",
            pack_dir / "real_noise_keyboard.wav",
            "audio",
            10.0,
            "CC0-1.0 (Freesound #62594 via ESC-50)",
            ["stream:audio", "behavior:non_speech_noise", "noise:keyboard", "origin:public_cc0"],
            sample_rate=16000,
        ),
        _entry(
            "real_noise_cough_brief",
            pack_dir / "real_noise_cough_brief.wav",
            "audio",
            12.0,
            "CC0-1.0 (Freesound #63679 via ESC-50)",
            ["stream:audio", "behavior:non_speech_noise", "noise:cough", "origin:public_cc0"],
            sample_rate=16000,
        ),
        _entry(
            "real_noise_cough_sustained",
            pack_dir / "real_noise_cough_sustained.wav",
            "audio",
            5.0,
            "CC0-1.0 (Freesound #63679 via ESC-50)",
            ["stream:audio", "behavior:cough_fit", "origin:public_cc0"],
            sample_rate=16000,
        ),
    ]


def build_real_mini_dataset(
    raw_dir: Path = DEFAULT_RAW_DIR,
    pack_dir: Path = DEFAULT_PACK_DIR,
) -> Path:
    raw = ensure_raw_sources(raw_dir)
    pack_dir.mkdir(parents=True, exist_ok=True)

    for legacy_name in _LEGACY_ALIAS_FILES:
        (pack_dir / legacy_name).unlink(missing_ok=True)

    # 1. Enrollment references (real webcam portraits of Woman p01 and Man p02)
    fem_ref_frames, _ = _read_video_segment(raw["female_pose.mp4"], 0.4, 0.6)
    mal_ref_frames, _ = _read_video_segment(raw["male_pose.mp4"], 1.0, 1.2)
    cv2.imwrite(str(pack_dir / "ref_real_p01.jpg"), fem_ref_frames[0], [int(cv2.IMWRITE_JPEG_QUALITY), 92])
    cv2.imwrite(str(pack_dir / "ref_real_p02.jpg"), mal_ref_frames[0], [int(cv2.IMWRITE_JPEG_QUALITY), 92])

    # 2. Honest frontal real webcam clips (p01 Woman [14..26s], p02 Man [2..14s]) + optically tracked eyeglasses
    fem_frontal, fps_f = _read_video_segment(raw["female_pose.mp4"], 14.0, 26.0)
    _write_mp4(pack_dir / "real_face_honest_p01.mp4", fem_frontal, fps_f)
    _write_mp4(pack_dir / "real_face_glasses_p01.mp4", _render_eyeglasses_on_real_face(fem_frontal), fps_f)

    # 2b. Real Woman p01 steady side-monitor perspective (fov=65 so examscript's own CameraRig doesn't double-shrink < 100px)
    side_rig = CameraRig(fov_deg=65, pitch_deg=1, yaw_deg=12, mount="side_monitor")
    fem_side = [apply_camera_rig(f, side_rig) for f in fem_frontal[: int(round(10.0 * fps_f))]]
    _write_mp4(pack_dir / "real_face_side_camera_p01.mp4", fem_side, fps_f)

    mal_frontal, fps_m = _read_video_segment(raw["male_pose.mp4"], 2.0, 14.0)
    _write_mp4(pack_dir / "real_face_impostor_p02.mp4", mal_frontal, fps_m)

    # 3. Real head-turn clip (Woman looking sharply right & left [41..49s])
    fem_turn, _ = _read_video_segment(raw["female_pose.mp4"], 41.0, 49.0)
    _write_mp4(pack_dir / "real_face_head_turn_p01.mp4", fem_turn, fps_f)

    # 4. Real downward-gaze clips: Woman p01 natural scratchpad downward pitch ([97.5..102.5s] x2) & Man p02 ([57..61.5s] x2)
    fem_down, _ = _read_video_segment(raw["female_pose.mp4"], 97.5, 102.5)
    _write_mp4(pack_dir / "real_face_looking_down_p01.mp4", fem_down + fem_down, fps_f)

    mal_down, _ = _read_video_segment(raw["male_pose.mp4"], 57.0, 61.5)
    _write_mp4(pack_dir / "real_face_looking_down_p02.mp4", mal_down + mal_down, fps_m)

    # 5. Real empty-chair / student-left-frame clip ([113.5..117.0s] real no_face frames with sensor noise)
    fem_absent, _ = _read_video_segment(raw["female_pose.mp4"], 113.5, 117.0)
    _write_mp4(pack_dir / "real_face_missing.mp4", fem_absent * 3, fps_f)

    # 6. Real two-person helper clip (two_people.mp4 [66..76s])
    two_seg, fps_2 = _read_video_segment(raw["two_people.mp4"], 66.0, 76.0)
    _write_mp4(pack_dir / "real_two_people.mp4", two_seg, fps_2)

    # 7. Real webcam + real photographic handheld mobile phone composite
    phone_img = cv2.imread(str(raw["imagenet_cellphone.jpg"]), cv2.IMREAD_COLOR)
    assert phone_img is not None
    ph_h, ph_w = 230, 112
    phone_resized = cv2.resize(phone_img, (ph_w, ph_h), interpolation=cv2.INTER_AREA)
    phone_frames: list[np.ndarray] = []
    for idx, base_f in enumerate(fem_frontal[: int(round(8.0 * fps_f))]):
        comp = base_f.copy()
        bh, bw = comp.shape[:2]
        dx = int(round(3.0 * np.sin(idx * 0.35)))
        dy = int(round(2.0 * np.cos(idx * 0.25)))
        x0 = bw - ph_w - 28 + dx
        y0 = bh - ph_h - 10 + dy
        comp[y0:y0 + ph_h, x0:x0 + ph_w] = phone_resized
        phone_frames.append(comp)
    _write_mp4(pack_dir / "real_face_with_phone_p01.mp4", phone_frames, fps_f)

    # 8. Real desk scene with unauthorized laptop + 4 photorealistic 2nd-camera A4 paper/phone clips
    desk_scene = cv2.imread(str(raw["opencv_box_scene.jpg"]), cv2.IMREAD_COLOR)
    assert desk_scene is not None
    desk_resized = cv2.resize(desk_scene, (640, 480), interpolation=cv2.INTER_AREA)
    laptop_frames = [
        cv2.warpAffine(
            desk_resized,
            np.float32([[1, 0, 2.0 * np.sin(i * 0.2)], [0, 1, 1.5 * np.cos(i * 0.2)]]),
            (640, 480),
            borderMode=cv2.BORDER_REPLICATE,
        )
        for i in range(int(round(6.0 * 12.0)))
    ]
    _write_mp4(pack_dir / "real_desk_laptop.mp4", laptop_frames, 12.0)
    _generate_desk_clips(pack_dir, phone_img)

    # 9. Real audio clips normalized to 16 kHz mono PCM16
    speech_16k = _read_resample_16k(raw["jfk_speech.wav"], gain=1.0)
    _write_wav_16k(pack_dir / "real_speech_clear.wav", speech_16k)

    whisper_16k = _read_resample_16k(raw["jfk_speech.wav"], gain=0.20)
    _write_wav_16k(pack_dir / "real_speech_quiet.wav", whisper_16k)

    # Ambient laptop-mic keyboard typing bursts (short typing cadences with pauses so 10s VAD stays well below 3.0s)
    kbd_raw = _read_resample_16k(raw["esc50_keyboard_cc0.wav"], gain=0.14)
    kbd_cadence = np.zeros(16000 * 10, dtype=np.int16)
    for burst_start in (0.4, 3.6, 7.0):
        s0 = int(burst_start * 16000)
        seg = kbd_raw[s0 % max(1, len(kbd_raw) - 8000): (s0 % max(1, len(kbd_raw) - 8000)) + int(0.45 * 16000)]
        kbd_cadence[s0: s0 + len(seg)] = seg
    _write_wav_16k(pack_dir / "real_noise_keyboard.wav", kbd_cadence)

    cough_full = _read_resample_16k(raw["esc50_cough_cc0.wav"], gain=0.85)
    _write_wav_16k(pack_dir / "real_noise_cough_sustained.wav", cough_full)

    # Single 1.0s cough inside a 12s room window (at most 1 cough per 10s sliding VAD window when looped)
    brief_cough = np.zeros(16000 * 12, dtype=np.int16)
    burst = _read_resample_16k(raw["esc50_cough_cc0.wav"], gain=0.80)[: int(1.0 * 16000)]
    brief_cough[16000 * 2: 16000 * 2 + len(burst)] = burst
    _write_wav_16k(pack_dir / "real_noise_cough_brief.wav", brief_cough)

    # 10. Write tag-driven catalog overlay (zero duplicate copied files on disk)
    overlay_entries = _build_overlay_entries(pack_dir, raw, fps_f, fps_m, fps_2)
    overlay_payload = {
        "schema_version": "2026-12-ai-realism-v1",
        "description": "SHA-256-verified real open-licensed mini-dataset & photorealistic desk overlay for AssetRegistry.",
        "assets": overlay_entries,
    }
    overlay_path = pack_dir / "catalog_overlay.json"
    overlay_path.write_text(json.dumps(overlay_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    manifest = {
        "schema_version": "2026-12-real-mini-dataset-v3",
        "pack_dir": str(pack_dir),
        "catalog_overlay": str(overlay_path),
        "raw_sources": RAW_SOURCES,
        "generated_files": {
            p.name: {"bytes": p.stat().st_size, "sha256": sha256_file(p)}
            for p in sorted(pack_dir.iterdir())
            if p.is_file() and p.suffix.lower() in (".mp4", ".wav", ".jpg")
        },
    }
    manifest_path = pack_dir / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    return manifest_path


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--raw-dir", type=Path, default=DEFAULT_RAW_DIR)
    parser.add_argument("--pack-dir", type=Path, default=DEFAULT_PACK_DIR)
    args = parser.parse_args()
    mpath = build_real_mini_dataset(args.raw_dir, args.pack_dir)
    data = json.loads(mpath.read_text(encoding="utf-8"))
    print(f"Prepared {len(data['generated_files'])} real media & desk clips + catalog_overlay.json -> {args.pack_dir}")
    for fname, meta in data["generated_files"].items():
        print(f"  {fname:34s} {meta['bytes'] // 1024:5d} KB  sha256={meta['sha256'][:16]}...")


if __name__ == "__main__":
    main()
