"""Guided interactive webcam recorder to capture your own physical webcam mini-dataset in ~2 minutes.

Records 6 short real-camera clips (enrollment photo, honest desk work, head turn, 3s pen-drop duck,
smartphone at bottom FOV edge, and paper writing) directly into `.cache/ai_realism/my_webcam_pack/`
(gitignored — zero personal biometric data is ever committed to Git) and generates a ready-to-run
`catalog_patch.json` via `build_eval_pack.py`.

Usage (on a desktop with a physical webcam):
  python -m tests.ai_realism.scripts.record_my_webcam --persona p01
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import time
import re

import cv2

from ..runtime import REPO_ROOT
from .build_eval_pack import inspect_media_file

DEFAULT_OUT = REPO_ROOT / ".cache" / "ai_realism" / "my_webcam_pack"

SHOT_LIST: list[tuple[str, float, str]] = [
    ("ref_{persona}.jpg", 0.0, "Look straight at the webcam in normal desk lighting (enrollment reference photo)."),
    ("face_{persona}_honest.mp4", 12.0, "Work normally: look at the screen, blink naturally, type on keyboard."),
    ("face_{persona}_looking_away.mp4", 8.0, "Turn your head noticeably left/right away from the monitor."),
    ("face_{persona}_pen_drop.mp4", 8.0, "Look at screen 2s, duck below camera 3s to pick up a pen, return upright."),
    ("face_{persona}_phone_peek.mp4", 8.0, "Hold your real smartphone near the lower edge of the webcam frame."),
    ("desk_paper_writing_{persona}.mp4", 10.0, "Point camera at a white sheet on your desk and write 2 lines with a pen."),
]


def record_guided_pack(output_dir: Path, camera_index: int = 0, persona: str = "p01", hf_repo: str = "local/my-webcam-pack") -> None:
    if not re.fullmatch(r"p[0-9]+", persona):
        raise ValueError("Use an anonymous persona such as p01.")
    output_dir.mkdir(parents=True, exist_ok=True)
    backend = cv2.CAP_DSHOW if hasattr(cv2, "CAP_DSHOW") else cv2.CAP_ANY
    cap = cv2.VideoCapture(camera_index, backend)
    if not cap.isOpened():
        cap = cv2.VideoCapture(camera_index)
    if not cap.isOpened():
        raise SystemExit(f"Could not open physical webcam index {camera_index}.")

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
    fps = 15.0

    print(f"\n=== ExamGuardian Guided Real-Webcam Recorder (output: {output_dir}) ===")
    print("Press ENTER in terminal before each shot (or Ctrl+C to stop).\n")

    try:
        for idx, (tmpl, dur, prompt) in enumerate(SHOT_LIST, start=1):
            fname = tmpl.format(persona=persona)
            dst = output_dir / fname
            input(f"[{idx}/{len(SHOT_LIST)}] {fname} ({'photo' if dur == 0 else f'{dur:.0f}s video'}):\n  -> {prompt}\n  Press ENTER when ready...")
            for countdown in (3, 2, 1):
                print(f"  Starting in {countdown}...")
                for _ in range(5):
                    cap.grab()
                time.sleep(1.0)

            if dur == 0.0:
                ok, frame = cap.read()
                if not ok or frame is None:
                    raise RuntimeError("Failed to read webcam frame")
                if not cv2.imwrite(str(dst), frame, [int(cv2.IMWRITE_JPEG_QUALITY), 92]):
                    raise RuntimeError("Could not write reference image")
                print(f"  Saved {dst.name}")
            else:
                ok, first = cap.read()
                if not ok or first is None:
                    raise RuntimeError("Failed to read webcam frame")
                h, w = first.shape[:2]
                writer = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
                if not writer.isOpened():
                    raise RuntimeError("Could not create webcam recording")
                total_frames = int(round(dur * fps))
                print(f"  RECORDING {dur:.0f}s...")
                t0 = time.perf_counter()
                for n in range(total_frames):
                    ok, frm = cap.read()
                    if not ok or frm is None:
                        writer.release()
                        raise RuntimeError("Camera stopped before the shot ended")
                    writer.write(frm)
                    target_dt = (n + 1) / fps
                    rem = target_dt - (time.perf_counter() - t0)
                    if rem > 0:
                        time.sleep(rem)
                writer.release()
                print(f"  Saved {dst.name}")
    finally:
        cap.release()

    entries = [
        inspect_media_file(
            p,
            output_dir,
            hf_repo,
            "main",
            "private_pilot",
            "Private-Consented",
            "consented_volunteer",
            include_local_source=True,
        )
        for p in sorted(output_dir.iterdir())
        if p.is_file() and p.suffix.lower() in (".mp4", ".jpg")
    ]
    patch_path = output_dir / "catalog_patch.json"
    patch_path.write_text(json.dumps({"assets": entries}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"\nDone! Generated {len(entries)} SHA-256 catalog entries -> {patch_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--camera", type=int, default=0)
    parser.add_argument("--persona", default="p01")
    parser.add_argument("--hf-repo", default="local/my-webcam-pack")
    args = parser.parse_args()
    record_guided_pack(args.output_dir, args.camera, args.persona, args.hf_repo)


if __name__ == "__main__":
    main()
