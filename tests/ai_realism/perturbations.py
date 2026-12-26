"""Physical webcam, room-lighting, codec, and acoustic SNR perturbations ($0 OpenCV/NumPy)."""
from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class FramePerturbation:
    kind: str
    intensity: float = 1.0


def apply_frame_perturbation(
    frame: np.ndarray,
    perturbation: FramePerturbation,
    timestamp_sec: float = 0.0,
) -> np.ndarray:
    kind = perturbation.kind
    strength = float(perturbation.intensity)

    if kind == "none":
        return frame

    if kind == "too_dark":
        # Push grayscale median < 40 so frame_quality.quality_reason() returns "too_dark".
        factor = max(0.05, 0.16 / max(0.5, strength))
        return np.clip(frame.astype(np.float32) * factor, 0, 35).astype(np.uint8)

    if kind == "too_bright":
        # Push > 45% of pixels above 245 so frame_quality.quality_reason() returns "too_bright".
        boosted = frame.astype(np.float32) * 1.4 + 135.0 * strength
        out = np.clip(boosted, 0, 255).astype(np.uint8)
        h, w = out.shape[:2]
        out[:, : int(w * 0.55)] = 252
        return out

    if kind == "motion_blur":
        ksize = max(21, int(round(27 * strength)) | 1)
        kernel = np.zeros((ksize, ksize), dtype=np.float32)
        kernel[ksize // 2, :] = 1.0 / ksize
        blurred = cv2.filter2D(frame, -1, kernel)
        gsize = max(25, int(round(31 * strength)) | 1)
        return cv2.GaussianBlur(blurred, (gsize, gsize), 10.0 * max(0.8, strength))

    if kind == "lamp_flicker":
        # 50 Hz mains beat against camera readout (~0.92..1.10 luminance oscillation safely above 40 blackout floor)
        osc = 0.09 * strength * math.sin(2.0 * math.pi * 0.9 * timestamp_sec)
        gain = 1.0 + osc
        lift = 14.0 if osc < 0.0 else 4.0
        return np.clip(frame.astype(np.float32) * gain + lift, 0, 255).astype(np.uint8)

    if kind == "jpeg_low_quality":
        quality = max(15, min(90, int(round(35 / max(0.5, strength)))))
        ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), quality])
        if not ok:
            return frame
        decoded = cv2.imdecode(buf, cv2.IMREAD_COLOR)
        return decoded if decoded is not None else frame

    if kind == "distant_tiny_face":
        # Shrink subject onto room background (< 60 px face box -> DeepFace face_too_small).
        h, w = frame.shape[:2]
        canvas = cv2.GaussianBlur(frame, (31, 31), 11.0)
        small_w, small_h = max(64, int(w * 0.18)), max(48, int(h * 0.18))
        mini = cv2.resize(frame, (small_w, small_h), interpolation=cv2.INTER_AREA)
        x0, y0 = (w - small_w) // 2, (h - small_h) // 2
        canvas[y0:y0 + small_h, x0:x0 + small_w] = mini
        return canvas

    if kind == "glasses_glare":
        out = frame.copy()
        h, w = out.shape[:2]
        overlay = out.copy()
        cv2.ellipse(overlay, (w // 2 - 26, h // 2 - 26), (18, 10), -15, 0, 360, (250, 252, 255), -1)
        cv2.ellipse(overlay, (w // 2 + 26, h // 2 - 26), (18, 10), -15, 0, 360, (250, 252, 255), -1)
        return cv2.addWeighted(out, 0.55, overlay, 0.45, 0)

    raise ValueError(f"Unknown frame perturbation: {kind}")


def encode_jpeg_bytes(frame: np.ndarray, quality: int = 85) -> bytes:
    ok, buf = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), int(quality)])
    if not ok:
        raise RuntimeError("Failed to JPEG-encode frame")
    return buf.tobytes()


def mix_pcm16_snr(signal_pcm: bytes, noise_pcm: bytes, snr_db: float) -> bytes:
    """Mix mono PCM16 `signal_pcm` with `noise_pcm` at target `snr_db`."""
    sig = np.frombuffer(signal_pcm, dtype=np.int16).astype(np.float64)
    if sig.size == 0:
        return signal_pcm
    noise = np.frombuffer(noise_pcm, dtype=np.int16).astype(np.float64)
    if noise.size == 0:
        return signal_pcm
    if noise.size < sig.size:
        reps = math.ceil(sig.size / noise.size)
        noise = np.tile(noise, reps)[: sig.size]
    else:
        noise = noise[: sig.size]

    sig_rms = float(np.sqrt(np.mean(sig ** 2))) + 1e-9
    noise_rms = float(np.sqrt(np.mean(noise ** 2))) + 1e-9
    target_noise_rms = sig_rms / (10.0 ** (snr_db / 20.0))
    scaled_noise = noise * (target_noise_rms / noise_rms)
    mixed = np.clip(sig + scaled_noise, -32768.0, 32767.0).astype(np.int16)
    return mixed.tobytes()
