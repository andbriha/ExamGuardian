"""Download, SHA-256-verify, and slice a mixed-source regression dataset (0 MB in Git).

Sources (check individual terms before reuse, cached locally under `.cache/ai_realism/`):
  - Intel IoT DevKit Sample Videos (CC-BY-4.0):
      * head-pose-face-detection-female.mp4 (real woman at desk: frontal, yaw turns, pitch)
      * head-pose-face-detection-male.mp4   (real man at desk: frontal, downward pitch, exit)
      * head-pose-face-detection-female-and-male.mp4 (two real people sitting together)
  - ggml-org/whisper.cpp samples/jfk.wav (Public Domain, 16 kHz mono human speech)
  - ESC-50 CC0-1.0 subset (Freesound CC0 attributions in ESC-50/LICENSE):
      * 1-62594-A-32.wav (real keyboard typing)
      * 1-63679-A-24.wav (real human coughing)
  - OpenCV samples/data/box_in_scene.png (BSD-3-Clause, real desk with laptop & book box)
  - ImageNet sample n02992529_cellular_telephone.JPEG (real handheld mobile phone photograph)

Emits `catalog_overlay.json` in `pack_dir` so `AssetRegistry` resolves every real clip cleanly
by semantic tags with true `origin:public_cc0` / `origin:composited` attribution and zero duplicate files.

Usage:
  python -m tests.ai_realism.scripts.prepare_real_mini_dataset
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import urllib.request
import wave

import cv2
import numpy as np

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


def ensure_raw_sources(raw_dir: Path = DEFAULT_RAW_DIR) -> dict[str, Path]:
    raw_dir.mkdir(parents=True, exist_ok=True)
    paths: dict[str, Path] = {}
    for item in RAW_SOURCES:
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
    return [
        _entry(
            "ref_real_p01",
            pack_dir / "ref_real_p01.jpg",
            "image",
            0.0,
            intel_lic,
            ["kind:reference", "stream:face", "persona:p01", "cond:normal_light", "origin:public_cc0"],
        ),
        _entry(
            "ref_real_p02",
            pack_dir / "ref_real_p02.jpg",
            "image",
            0.0,
            intel_lic,
            ["kind:reference", "stream:face", "persona:p02", "cond:normal_light", "origin:public_cc0"],
        ),
        _entry(
            "real_face_honest_p01",
            pack_dir / "real_face_honest_p01.mp4",
            "video",
            12.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:honest_frontal", "cond:normal_light", "origin:public_cc0"],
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
                "origin:public_cc0",
            ],
            fps=fps_m,
        ),
        _entry(
            "real_face_head_turn_p01",
            pack_dir / "real_face_head_turn_p01.mp4",
            "video",
            8.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:looking_away", "cond:normal_light", "origin:public_cc0"],
            fps=fps_f,
        ),
        _entry(
            "real_face_looking_down_p02",
            pack_dir / "real_face_looking_down_p02.mp4",
            "video",
            9.0,
            intel_lic,
            ["stream:face", "persona:p02", "behavior:looking_down", "cond:normal_light", "origin:public_cc0"],
            fps=fps_m,
        ),
        _entry(
            "real_face_missing",
            pack_dir / "real_face_missing.mp4",
            "video",
            10.5,
            intel_lic,
            ["stream:face", "behavior:face_missing", "cond:normal_light", "origin:public_cc0"],
            fps=fps_f,
        ),
        _entry(
            "real_two_people",
            pack_dir / "real_two_people.mp4",
            "video",
            10.0,
            intel_lic,
            ["stream:face", "persona:p01", "behavior:second_person", "cond:normal_light", "origin:public_cc0"],
            fps=fps_2,
        ),
        _entry(
            "real_face_with_phone_p01",
            pack_dir / "real_face_with_phone_p01.mp4",
            "video",
            8.0,
            f"{intel_lic} + ImageNet sample, verify image rights separately",
            ["stream:face", "persona:p01", "behavior:phone", "cond:normal_light", "origin:composited"],
            fps=fps_f,
        ),
        _entry(
            "real_desk_laptop",
            pack_dir / "real_desk_laptop.mp4",
            "video",
            6.0,
            "BSD-3-Clause (OpenCV samples/data)",
            ["stream:desk", "behavior:laptop", "origin:public_cc0"],
            fps=12.0,
        ),
        _entry(
            "prop_real_cellphone",
            raw["imagenet_cellphone.jpg"],
            "image",
            0.0,
            "ImageNet sample, verify image rights separately",
            ["kind:prop", "object:cell_phone", "origin:composited"],
        ),
        _entry(
            "real_speech_clear",
            pack_dir / "real_speech_clear.wav",
            "audio",
            11.0,
            "Public Domain (US Government archive via whisper.cpp)",
            ["stream:audio", "behavior:speech", "speech:clear", "origin:public_cc0"],
            sample_rate=16000,
        ),
        _entry(
            "real_speech_quiet",
            pack_dir / "real_speech_quiet.wav",
            "audio",
            11.0,
            "Public Domain (US Government archive via whisper.cpp)",
            ["stream:audio", "behavior:speech", "speech:whisper", "origin:public_cc0"],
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
            8.0,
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

    # 2. Honest frontal real webcam clips (p01 Woman [14..26s], p02 Man [2..14s])
    fem_frontal, fps_f = _read_video_segment(raw["female_pose.mp4"], 14.0, 26.0)
    _write_mp4(pack_dir / "real_face_honest_p01.mp4", fem_frontal, fps_f)

    mal_frontal, fps_m = _read_video_segment(raw["male_pose.mp4"], 2.0, 14.0)
    _write_mp4(pack_dir / "real_face_impostor_p02.mp4", mal_frontal, fps_m)

    # 3. Real head-turn clip (Woman looking sharply right & left [41..49s])
    fem_turn, _ = _read_video_segment(raw["female_pose.mp4"], 41.0, 49.0)
    _write_mp4(pack_dir / "real_face_head_turn_p01.mp4", fem_turn, fps_f)

    # 4. Real downward-gaze clip (Man looking down at desk/lap [57..61.5s] looped x2 for 9s episode)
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

    # 8. Real desk scene with unauthorized laptop (OpenCV BSD-3 real desk scene with natural micro-pan)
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

    # 9. Real audio clips normalized to 16 kHz mono PCM16
    speech_16k = _read_resample_16k(raw["jfk_speech.wav"], gain=1.0)
    _write_wav_16k(pack_dir / "real_speech_clear.wav", speech_16k)

    whisper_16k = _read_resample_16k(raw["jfk_speech.wav"], gain=0.20)
    _write_wav_16k(pack_dir / "real_speech_quiet.wav", whisper_16k)

    kbd_16k = _read_resample_16k(raw["esc50_keyboard_cc0.wav"], gain=0.35)
    _write_wav_16k(pack_dir / "real_noise_keyboard.wav", np.concatenate([kbd_16k, kbd_16k]))

    cough_full = _read_resample_16k(raw["esc50_cough_cc0.wav"], gain=0.85)
    _write_wav_16k(pack_dir / "real_noise_cough_sustained.wav", cough_full)

    brief_cough = np.zeros(16000 * 8, dtype=np.int16)
    burst = cough_full[: int(1.3 * 16000)]
    brief_cough[16000 * 2: 16000 * 2 + len(burst)] = burst
    _write_wav_16k(pack_dir / "real_noise_cough_brief.wav", brief_cough)

    # 10. Write tag-driven catalog overlay (zero duplicate copied files on disk)
    overlay_entries = _build_overlay_entries(pack_dir, raw, fps_f, fps_m, fps_2)
    overlay_payload = {
        "schema_version": "2026-12-ai-realism-v1",
        "description": "SHA-256-verified real open-licensed mini-dataset overlay for AssetRegistry.",
        "assets": overlay_entries,
    }
    overlay_path = pack_dir / "catalog_overlay.json"
    overlay_path.write_text(json.dumps(overlay_payload, indent=2, ensure_ascii=False), encoding="utf-8")

    manifest = {
        "schema_version": "2026-12-real-mini-dataset-v2",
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
    print(f"Prepared {len(data['generated_files'])} real media clips + catalog_overlay.json -> {args.pack_dir}")
    for fname, meta in data["generated_files"].items():
        print(f"  {fname:32s} {meta['bytes'] // 1024:5d} KB  sha256={meta['sha256'][:16]}...")


if __name__ == "__main__":
    main()
