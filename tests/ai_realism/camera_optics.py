"""Physical webcam optics simulator: Field-of-View (FOV), laptop pitch/yaw tilt, ducking, and edge clipping."""
from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class CameraRig:
    fov_deg: float = 65.0       # Narrow ~48-52 deg (tight crop), Standard ~65 deg, Wide ~78-85 deg
    pitch_deg: float = 0.0      # +24 deg = upward-looking laptop on low desk; -15 deg = high monitor
    yaw_deg: float = 0.0        # +22 deg = side-mounted external webcam
    mount: str = "standard"


def _indoor_wall_canvas(h: int, w: int) -> np.ndarray:
    """Neutral indoor plaster wall (median ~150, crisp micro-texture so wide-FOV borders never fake blur/darkness)."""
    ys = np.arange(h, dtype=np.int32)[:, None]
    xs = np.arange(w, dtype=np.int32)[None, :]
    grain = (((xs * 73 + ys * 137) ^ (xs * 19)) % 13) - 6  # deterministic [-6..+6] crisp texture
    base = np.empty((h, w, 3), dtype=np.uint8)
    base[:, :, 0] = np.clip(144 + grain, 0, 255).astype(np.uint8)
    base[:, :, 1] = np.clip(150 + grain, 0, 255).astype(np.uint8)
    base[:, :, 2] = np.clip(156 + grain, 0, 255).astype(np.uint8)
    return base


def apply_camera_rig(
    frame: np.ndarray,
    rig: CameraRig,
    extra_dx_norm: float = 0.0,
    extra_dy_norm: float = 0.0,
) -> np.ndarray:
    """Project `frame` through physical webcam FOV zoom, 3D tilt homography, and subject displacement."""
    h, w = frame.shape[:2]
    out = frame.copy()

    ref_tan = math.tan(math.radians(65.0 / 2.0))
    cur_tan = math.tan(math.radians(max(32.0, min(105.0, rig.fov_deg)) / 2.0))
    fov_ratio = cur_tan / ref_tan  # < 1.0 = narrower FOV (zoomed in); > 1.0 = wider FOV (more room margin)

    # 1. Wide-FOV lenses capture more room margin before angular/slouch framing shifts
    if fov_ratio > 1.03:
        inner_w = max(64, min(w, int(round(w / fov_ratio))))
        inner_h = max(48, min(h, int(round(h / fov_ratio))))
        pad_top = (h - inner_h) // 2
        pad_bot = h - inner_h - pad_top
        pad_left = (w - inner_w) // 2
        pad_right = w - inner_w - pad_left
        out = cv2.copyMakeBorder(
            cv2.resize(out, (inner_w, inner_h), interpolation=cv2.INTER_AREA),
            pad_top,
            pad_bot,
            pad_left,
            pad_right,
            cv2.BORDER_REPLICATE,
        )

    # 2. Perspective tilt (pitch & yaw foreshortening + framing shift scaled by FOV)
    if abs(rig.pitch_deg) > 0.5 or abs(rig.yaw_deg) > 0.5 or abs(extra_dx_norm) > 1e-3 or abs(extra_dy_norm) > 1e-3:
        pitch_rad = math.radians(max(-38.0, min(38.0, rig.pitch_deg)))
        yaw_rad = math.radians(max(-38.0, min(38.0, rig.yaw_deg)))
        shift_scale = 1.0 / max(0.85, fov_ratio)

        kx = 0.12 * math.sin(yaw_rad)
        ky = 0.12 * math.sin(pitch_rad)
        shift_x = w * (0.26 * math.sin(yaw_rad) + extra_dx_norm) * shift_scale
        shift_y = h * (0.22 * math.sin(pitch_rad) + extra_dy_norm) * shift_scale

        src = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
        dst = np.float32([
            [shift_x + w * max(0.0, ky), shift_y + h * max(0.0, kx)],
            [w - 1 + shift_x - w * max(0.0, ky), shift_y + h * max(0.0, -kx)],
            [w - 1 + shift_x + w * min(0.0, ky), h - 1 + shift_y - h * max(0.0, -kx)],
            [shift_x - w * min(0.0, ky), h - 1 + shift_y - h * max(0.0, kx)],
        ])
        mat = cv2.getPerspectiveTransform(src, dst)
        out = cv2.warpPerspective(out, mat, (w, h), borderMode=cv2.BORDER_REPLICATE)

    # 3. Narrow-FOV lenses crop an inner window and scale up to sensor resolution
    if fov_ratio < 0.97:
        crop_w = max(64, int(round(w * fov_ratio)))
        crop_h = max(48, int(round(h * fov_ratio)))
        x0 = (w - crop_w) // 2
        y0 = (h - crop_h) // 2
        out = cv2.resize(out[y0:y0 + crop_h, x0:x0 + crop_w], (w, h), interpolation=cv2.INTER_LINEAR)

    return out


def duck_displacement_norm(progress: float) -> float:
    """Smooth downward ducking curve `u in [0..1]`: dips below bottom FOV edge during [0.15..0.85]."""
    u = max(0.0, min(1.0, progress))
    if u < 0.15:
        return 0.92 * (u / 0.15)
    if u <= 0.85:
        return 0.92
    return 0.92 * ((1.0 - u) / 0.15)


def overlay_edge_object(frame: np.ndarray, kind: str, zone: str = "bottom_edge") -> np.ndarray:
    """Place a phone or crib-book either clearly in frame or half-clipped at the bottom FOV boundary.
    Automatically uses real photographic smartphone pixels when cached locally so YOLOv8n fires in `--backend real`.
    """
    from pathlib import Path
    out = frame.copy()
    h, w = out.shape[:2]
    if kind == "cell_phone":
        real_phone_path = Path(__file__).resolve().parents[2] / ".cache" / "ai_realism" / "raw_sources" / "imagenet_cellphone.jpg"
        real_phone = cv2.imread(str(real_phone_path), cv2.IMREAD_COLOR) if real_phone_path.is_file() else None
        if real_phone is not None:
            pw, ph = 104, 210
            patch_img = cv2.resize(real_phone, (pw, ph), interpolation=cv2.INTER_AREA)
            x0 = max(0, min(w - pw, int(w * 0.72)))
            y0 = max(0, h - int(ph * 0.78)) if zone == "bottom_edge" else max(0, int(h * 0.44))
            vis_h = min(ph, h - y0)
            out[y0:y0 + vis_h, x0:x0 + pw] = patch_img[:vis_h, :pw]
            return out
        pw, ph = 76, 142
        if zone == "bottom_edge":
            # Only top ~42% of phone peeks above bottom bezel of narrow webcam FOV
            x0, y0 = int(w * 0.62), h - int(ph * 0.42)
        else:
            x0, y0 = int(w * 0.66), int(h * 0.52)
        y1 = min(h - 1, y0 + ph)
        x1 = min(w - 1, x0 + pw)
        cv2.rectangle(out, (x0, y0), (x1, y1), (22, 24, 28), -1)
        cv2.rectangle(out, (x0, y0), (x1, y1), (150, 158, 168), 2)
        if y0 + 12 < y1 - 4:
            cv2.rectangle(out, (x0 + 6, y0 + 12), (x1 - 6, y1 - 4), (205, 224, 242), -1)
    elif kind == "book":
        bw, bh = 165, 115
        x0 = int(w * 0.20)
        y0 = h - int(bh * 0.45) if zone == "bottom_edge" else int(h * 0.65)
        y1 = min(h - 1, y0 + bh)
        cv2.rectangle(out, (x0, y0), (x0 + bw, y1), (236, 237, 242), -1)
        cv2.rectangle(out, (x0, y0), (x0 + bw, y1), (90, 75, 65), 2)
    return out
