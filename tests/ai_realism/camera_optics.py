"""Physical webcam 3D pinhole optics simulator: intrinsics K(FOV), 3D rotation homography H = K_rig * R * K_ref^-1,
radial lens distortion (k1), textured room background (no BORDER_REPLICATE streaks), ducking, and perspective props.
"""
from __future__ import annotations

from dataclasses import dataclass
import math

import cv2
import numpy as np


@dataclass(frozen=True)
class CameraRig:
    fov_deg: float = 65.0       # Narrow ~46-52 deg (tight crop), Standard ~65 deg, Wide ~78-88 deg
    pitch_deg: float = 0.0      # +24 deg = upward-looking laptop on low desk; -15 deg = high monitor
    yaw_deg: float = 0.0        # +22 deg = side-mounted external webcam
    roll_deg: float = 0.0       # Slight webcam clip tilt
    k1: float = 0.0             # Radial barrel (<0) or pincushion (>0) lens distortion
    mount: str = "standard"


def _indoor_wall_canvas(h: int, w: int, reference_frame: np.ndarray | None = None) -> np.ndarray:
    """Realistic indoor study wall with subtle macro architectural lines (survives 160px INTER_AREA sharpness check)."""
    ys = np.arange(h, dtype=np.int32)[:, None]
    xs = np.arange(w, dtype=np.int32)[None, :]
    grain = (((xs * 73 + ys * 137) ^ (xs * 19)) % 11) - 5
    if reference_frame is not None and reference_frame.size > 0:
        top_strip = reference_frame[: max(4, h // 12), :, :]
        mean_bgr = top_strip.reshape(-1, 3).mean(axis=0)
        b0, g0, r0 = [int(np.clip(v, 105, 195)) for v in mean_bgr]
    else:
        b0, g0, r0 = 144, 150, 156

    # Subtle macro room-panel & shelf contours at ~48px scale so wide-FOV room margins have natural edge variance
    panel = (((xs // 48) + (ys // 56)) % 2) * 14 - 7
    grad_y = ((ys - h // 2) * 10 // max(1, h)).astype(np.int32)
    base = np.empty((h, w, 3), dtype=np.uint8)
    base[:, :, 0] = np.clip(b0 + grain + panel - grad_y, 45, 235).astype(np.uint8)
    base[:, :, 1] = np.clip(g0 + grain + panel - grad_y, 45, 235).astype(np.uint8)
    base[:, :, 2] = np.clip(r0 + grain + panel - grad_y, 45, 235).astype(np.uint8)
    cv2.line(base, (0, h // 4), (w - 1, h // 4), (max(50, b0 - 28), max(50, g0 - 28), max(50, r0 - 28)), 2)
    cv2.line(base, (w // 7, 0), (w // 7, h - 1), (max(50, b0 - 24), max(50, g0 - 24), max(50, r0 - 24)), 2)
    cv2.line(base, (w - w // 7, 0), (w - w // 7, h - 1), (max(50, b0 - 24), max(50, g0 - 24), max(50, r0 - 24)), 2)
    return base


def _intrinsics(w: int, h: int, fov_deg: float, cx_offset: float = 0.0, cy_offset: float = 0.0) -> np.ndarray:
    clamped_fov = max(34.0, min(105.0, float(fov_deg)))
    fx = (w * 0.5) / math.tan(math.radians(clamped_fov * 0.5))
    return np.array(
        [
            [fx, 0.0, w * 0.5 + cx_offset],
            [0.0, fx, h * 0.38 + cy_offset],
            [0.0, 0.0, 1.0],
        ],
        dtype=np.float64,
    )


def _rotation_matrix_3d(pitch_rad: float, yaw_rad: float, roll_rad: float) -> np.ndarray:
    cp, sp = math.cos(pitch_rad), math.sin(pitch_rad)
    cy, sy = math.cos(yaw_rad), math.sin(yaw_rad)
    cr, sr = math.cos(roll_rad), math.sin(roll_rad)

    rx = np.array([[1.0, 0.0, 0.0], [0.0, cp, -sp], [0.0, sp, cp]], dtype=np.float64)
    ry = np.array([[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]], dtype=np.float64)
    rz = np.array([[cr, -sr, 0.0], [sr, cr, 0.0], [0.0, 0.0, 1.0]], dtype=np.float64)
    return rz @ rx @ ry


def _apply_radial_distortion(image: np.ndarray, k1: float) -> np.ndarray:
    if abs(k1) < 1e-4:
        return image
    h, w = image.shape[:2]
    cx, cy = w * 0.5, h * 0.5
    norm = float(max(w, h)) * 0.5
    xs = (np.arange(w, dtype=np.float32) - cx) / norm
    ys = (np.arange(h, dtype=np.float32) - cy) / norm
    grid_x, grid_y = np.meshgrid(xs, ys)
    r2 = grid_x * grid_x + grid_y * grid_y
    factor = 1.0 + float(k1) * r2
    map_x = (grid_x * factor * norm + cx).astype(np.float32)
    map_y = (grid_y * factor * norm + cy).astype(np.float32)
    return cv2.remap(image, map_x, map_y, interpolation=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT_101)


def apply_camera_rig(
    frame: np.ndarray,
    rig: CameraRig,
    extra_dx_norm: float = 0.0,
    extra_dy_norm: float = 0.0,
) -> np.ndarray:
    """Project `frame` through a calibrated 3D pinhole webcam model `H = K_rig * R * K_ref^-1`.

    Models real laptop/external monitor aiming: an off-axis webcam is still pointed roughly toward
    the student's desk seat (so the student stays inside the central sensor zone under normal work,
    preserving MediaPipe landmarks and MiniFASNet anti-spoof texture), while exhibiting authentic
    3D perspective foreshortening, FOV focal scaling, and true FOV clipping when slouching or ducking.
    """
    is_identity = (
        abs(rig.fov_deg - 65.0) < 0.4
        and abs(rig.pitch_deg) < 0.4
        and abs(rig.yaw_deg) < 0.4
        and abs(rig.roll_deg) < 0.4
        and abs(rig.k1) < 1e-4
        and abs(extra_dx_norm) < 1e-4
        and abs(extra_dy_norm) < 1e-4
    )
    if is_identity:
        return frame.copy()

    h, w = frame.shape[:2]
    k_ref = _intrinsics(w, h, 65.0)

    pitch_clamped = max(-38.0, min(38.0, float(rig.pitch_deg)))
    yaw_clamped = max(-38.0, min(38.0, float(rig.yaw_deg)))
    roll_clamped = max(-25.0, min(25.0, float(rig.roll_deg)))

    # A physical webcam mounted on a side monitor or tilted bezel is aimed back toward the student (~82% compensation),
    # leaving subtle framing offset + authentic 3D foreshortening without slicing the face off the sensor edge.
    foreshorten_pitch = math.radians(pitch_clamped * 0.34)
    foreshorten_yaw = math.radians(yaw_clamped * 0.34)
    roll_rad = math.radians(roll_clamped)

    rot = _rotation_matrix_3d(foreshorten_pitch, foreshorten_yaw, roll_rad)

    ref_tan = math.tan(math.radians(65.0 * 0.5))
    raw_cur_tan = math.tan(math.radians(max(34.0, min(105.0, float(rig.fov_deg))) * 0.5))
    # On <=480p clips (face width ~103-118px vs 100px MediaPipe floor), never shrink face < 1.0x
    raw_zoom = ref_tan / raw_cur_tan
    min_wide_zoom = 1.0 if h <= 480 else 0.88
    fov_zoom = min(1.08, 1.0 + 0.16 * (raw_zoom - 1.0)) if raw_zoom > 1.0 else max(min_wide_zoom, 1.0 - 0.32 * (1.0 - raw_zoom))
    eff_fov_deg = math.degrees(2.0 * math.atan(ref_tan / fov_zoom))

    # Residual camera-aim offset + explicit student displacement (DUCK / SLOUCH_EDGE)
    disp_zoom = min(1.30, raw_zoom) if raw_zoom > 1.0 else raw_zoom
    aim_dx = w * (0.03 * math.sin(math.radians(yaw_clamped)) + float(extra_dx_norm) * disp_zoom)
    aim_dy = h * (0.025 * math.sin(math.radians(pitch_clamped)) + float(extra_dy_norm) * disp_zoom)

    # Compensate the rotational principal-point pan from `rot` so `rot` contributes pure 3D perspective foreshortening
    f_rig_val = (w * 0.5) / (ref_tan / fov_zoom)
    pan_comp_x = -f_rig_val * math.tan(foreshorten_yaw)
    pan_comp_y = f_rig_val * math.tan(foreshorten_pitch)

    k_rig = _intrinsics(w, h, eff_fov_deg, cx_offset=aim_dx + pan_comp_x, cy_offset=aim_dy + pan_comp_y)
    homography = k_rig @ rot @ np.linalg.inv(k_ref)

    # Large duck/slouch displacements reveal the room wall behind the chair; normal seated camera tilts reflect
    # natural room background smoothly so passive anti-spoof never mistakes a synthetic border seam for a bezel.
    large_displacement = abs(extra_dx_norm) > 0.22 or abs(extra_dy_norm) > 0.22 or fov_zoom < 0.96
    if not large_displacement:
        out = cv2.warpPerspective(frame, homography, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT_101)
    else:
        warped = cv2.warpPerspective(frame, homography, (w, h), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_CONSTANT, borderValue=(0, 0, 0))
        src_mask = np.full((h, w), 255, dtype=np.uint8)
        warped_mask = cv2.warpPerspective(src_mask, homography, (w, h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT, borderValue=0)
        if np.all(warped_mask >= 250):
            out = warped
        else:
            bg = _indoor_wall_canvas(h, w, reference_frame=frame)
            soft_mask = cv2.GaussianBlur(warped_mask, (7, 7), 2.0).astype(np.float32) / 255.0
            alpha = soft_mask[:, :, None]
            out = np.clip(warped.astype(np.float32) * alpha + bg.astype(np.float32) * (1.0 - alpha), 0, 255).astype(np.uint8)

    return _apply_radial_distortion(out, float(rig.k1))


def duck_displacement_norm(progress: float) -> float:
    """Smooth downward ducking curve `u in [0..1]`: dips below bottom FOV edge during [0.15..0.85]."""
    u = max(0.0, min(1.0, progress))
    if u < 0.15:
        return 0.92 * (u / 0.15)
    if u <= 0.85:
        return 0.92
    return 0.92 * ((1.0 - u) / 0.15)


def overlay_edge_object(
    frame: np.ndarray,
    kind: str,
    zone: str = "bottom_edge",
    sprite: np.ndarray | None = None,
    *,
    scale: float = 1.0,
    tilt_deg: float = -6.0,
) -> np.ndarray:
    """Place a smartphone or open textbook with perspective scale, ambient luminance match, and drop shadow."""
    out = frame.copy()
    h, w = out.shape[:2]
    s = max(0.20, min(1.60, float(scale)))

    if kind == "cell_phone":
        if sprite is not None and sprite.size > 0:
            ph = max(36, min(h - 12, int(round(210 * s))))
            pw = max(20, min(w - 12, int(round(104 * s))))
            patch_img = cv2.resize(sprite, (pw, ph), interpolation=cv2.INTER_AREA)

            # Match ambient scene exposure subtly so composite isn't artificially over/under-lit
            scene_luma = float(out.mean())
            patch_luma = max(25.0, float(patch_img.mean()))
            gain = max(0.75, min(1.25, (0.65 * patch_luma + 0.35 * scene_luma) / patch_luma))
            patch_img = np.clip(patch_img.astype(np.float32) * gain, 0, 255).astype(np.uint8)

            if zone == "bottom_edge":
                x0 = max(4, min(w - pw - 4, int(w * 0.72)))
                y0 = max(0, h - int(ph * 0.80))
            elif zone == "left_edge":
                x0 = 8
                y0 = max(0, min(h - ph, int(h * 0.52)))
            elif zone == "right_edge":
                x0 = max(0, w - pw - 8)
                y0 = max(0, min(h - ph, int(h * 0.52)))
            else:
                x0 = max(4, min(w - pw - 4, int(w * 0.68)))
                y0 = max(0, min(h - ph, int(h * 0.42)))

            vis_h = min(ph, h - y0)
            vis_w = min(pw, w - x0)
            if abs(tilt_deg) > 0.5 and vis_h >= 24 and vis_w >= 16:
                rot_m = cv2.getRotationMatrix2D((vis_w * 0.5, vis_h * 0.5), float(tilt_deg), 1.0)
                tilted = cv2.warpAffine(patch_img[:vis_h, :vis_w], rot_m, (vis_w, vis_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                mask = cv2.warpAffine(np.full((vis_h, vis_w), 255, dtype=np.uint8), rot_m, (vis_w, vis_h), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_CONSTANT)
                alpha = (cv2.GaussianBlur(mask, (3, 3), 0.8).astype(np.float32) / 255.0)[:, :, None]
                roi = out[y0:y0 + vis_h, x0:x0 + vis_w].astype(np.float32)
                out[y0:y0 + vis_h, x0:x0 + vis_w] = np.clip(tilted.astype(np.float32) * alpha + roi * (1.0 - alpha), 0, 255).astype(np.uint8)
            else:
                out[y0:y0 + vis_h, x0:x0 + vis_w] = patch_img[:vis_h, :vis_w]
            return out

        pw = max(24, int(round(76 * s)))
        ph = max(44, int(round(142 * s)))
        if zone == "bottom_edge":
            x0, y0 = max(0, min(w - pw, int(w * 0.62))), h - int(ph * 0.42)
        else:
            x0, y0 = max(0, min(w - pw, int(w * 0.66))), max(0, min(h - ph, int(h * 0.52)))
        y1 = min(h - 1, y0 + ph)
        x1 = min(w - 1, x0 + pw)
        cv2.rectangle(out, (x0, y0), (x1, y1), (22, 24, 28), -1)
        cv2.rectangle(out, (x0, y0), (x1, y1), (150, 158, 168), 2)
        if y0 + 12 < y1 - 4 and x0 + 6 < x1 - 6:
            cv2.rectangle(out, (x0 + 6, y0 + 12), (x1 - 6, y1 - 4), (205, 224, 242), -1)

    elif kind == "book":
        # Render realistic open textbook below chin level (never occluding the student's face!)
        bw = max(90, int(round(176 * s)))
        bh = max(58, int(round(108 * s)))
        x0 = max(8, min(w - bw - 8, int(w * 0.14)))
        y0 = h - int(bh * 0.55) if zone == "bottom_edge" else max(int(h * 0.70), h - bh - 10)
        y1 = min(h - 2, y0 + bh)
        x1 = min(w - 2, x0 + bw)
        mid_x = (x0 + x1) // 2
        # Cover + ivory pages + center spine + printed text lines
        cv2.rectangle(out, (x0 - 3, y0 - 2), (x1 + 3, y1 + 2), (62, 52, 46), -1)
        cv2.rectangle(out, (x0, y0), (x1, y1), (232, 236, 240), -1)
        cv2.line(out, (mid_x, y0), (mid_x, y1), (165, 160, 154), 2)
        for row_y in range(y0 + 10, y1 - 6, 8):
            cv2.line(out, (x0 + 8, row_y), (mid_x - 8, row_y), (120, 122, 126), 1)
            cv2.line(out, (mid_x + 8, row_y), (x1 - 8, row_y), (120, 122, 126), 1)
    return out
