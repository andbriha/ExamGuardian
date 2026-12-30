"""Shared OpenCV sampling for local model checks and the native Qt rehearsal."""
from pathlib import Path

import cv2
import numpy as np


def encode_jpeg(frame: np.ndarray, quality: int = 85) -> bytes:
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
    if not ok:
        raise RuntimeError("JPEG encode failed")
    return buf.tobytes()


def sample_video_1fps(path: Path) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open video {path}")
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        seconds = max(1, int(total / fps))
        frames: list[np.ndarray] = []
        for sec in range(seconds):
            idx = min(max(0, total - 1), int(round((sec + 0.5) * fps)))
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                raise RuntimeError(f"Missing sample {sec} from {path}")
            frames.append(frame)
        if not frames:
            raise RuntimeError(f"No readable frames in {path}")
        return frames
    finally:
        cap.release()
