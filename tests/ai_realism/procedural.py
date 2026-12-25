"""Zero-cost offline procedural asset generators (proc://) for CI and local bootstrap.

When `ultralytics` sample photographs are installed in the Python environment, real
photographic faces (Persona p01 / p02 / two-person frame) are used automatically so
MediaPipe, DeepFace Facenet512, Fasnet and YOLOv8n operate on genuine photographic pixels.
When running in lightweight CI without ML weights, deterministic OpenCV portraits are used.
"""
from __future__ import annotations

import hashlib
import math
from pathlib import Path
from urllib.parse import parse_qs, urlparse
import wave

import cv2
import numpy as np


def _builtin_photo() -> np.ndarray | None:
    try:
        import ultralytics

        candidate = Path(ultralytics.__file__).resolve().parent / "assets" / "zidane.jpg"
        if candidate.is_file():
            img = cv2.imread(str(candidate), cv2.IMREAD_COLOR)
            if img is not None and img.ndim == 3:
                return img
    except Exception:
        pass
    return None


def _room_canvas(width: int = 640, height: int = 480) -> np.ndarray:
    canvas = np.zeros((height, width, 3), dtype=np.uint8)
    y_grad = np.linspace(155, 115, height, dtype=np.float32)[:, None]
    x_grad = np.linspace(-10, 10, width, dtype=np.float32)[None, :]
    base = np.clip(y_grad + x_grad, 60, 210).astype(np.uint8)
    canvas[:, :, 0] = np.clip(base - 8, 40, 220)
    canvas[:, :, 1] = base
    canvas[:, :, 2] = np.clip(base + 6, 40, 225)
    # Subtle wall bookshelf / picture frame texture so Laplacian sharpness > 25.
    cv2.rectangle(canvas, (30, 35), (175, 150), (95, 108, 120), 2)
    cv2.rectangle(canvas, (465, 45), (605, 175), (92, 104, 116), 2)
    cv2.line(canvas, (0, 390), (width, 390), (75, 86, 98), 3)
    return canvas


def _synthetic_portrait(persona: str, width: int = 640, height: int = 480, dx: int = 0, dy: int = 0) -> np.ndarray:
    img = _room_canvas(width, height)
    cx, cy = width // 2 + dx, height // 2 - 15 + dy
    skin = (152, 176, 212) if persona == "p01" else (120, 148, 182)
    shirt = (95, 65, 45) if persona == "p01" else (55, 95, 70)
    hair = (42, 48, 58) if persona == "p01" else (85, 95, 115)

    cv2.ellipse(img, (cx, cy + 195), (145, 95), 0, 180, 360, shirt, -1)
    cv2.rectangle(img, (cx - 28, cy + 75), (cx + 28, cy + 120), skin, -1)
    cv2.ellipse(img, (cx, cy), (76, 98), 0, 0, 360, skin, -1)
    cv2.ellipse(img, (cx, cy - 38), (78, 64), 0, 180, 360, hair, -1)
    # Eyes, eyebrows, nose, mouth for texture & sharpness.
    for sign in (-1, 1):
        ex = cx + sign * 28
        cv2.ellipse(img, (ex, cy - 12), (13, 7), 0, 0, 360, (242, 242, 245), -1)
        cv2.circle(img, (ex, cy - 12), 5, (38, 42, 48), -1)
        cv2.line(img, (ex - 15, cy - 26), (ex + 15, cy - 26), hair, 3)
    cv2.line(img, (cx, cy - 8), (cx - 4, cy + 20), (118, 138, 170), 2)
    cv2.ellipse(img, (cx, cy + 44), (22, 8), 0, 0, 180, (105, 110, 165), 3)
    return img


def _photographic_person_frame(
    photo: np.ndarray,
    persona: str,
    dx: int = 0,
    dy: int = 0,
    second_person: bool = False,
) -> np.ndarray:
    h, w = photo.shape[:2]
    if second_person:
        resized = cv2.resize(photo, (640, 480), interpolation=cv2.INTER_AREA)
        if dx or dy:
            mat = np.float32([[1, 0, dx], [0, 1, dy]])
            resized = cv2.warpAffine(resized, mat, (640, 480), borderMode=cv2.BORDER_REFLECT_101)
        return resized

    # zidane.jpg (1280x720): right person (Zidane) ~ x:[650..1180], left person (Ancelotti) ~ x:[110..650]
    if persona == "p01":
        x0, y0, x1, y1 = int(w * 0.50), int(h * 0.02), int(w * 0.96), int(h * 0.78)
    else:
        x0, y0, x1, y1 = int(w * 0.08), int(h * 0.14), int(w * 0.52), int(h * 0.90)

    crop = photo[max(0, y0):min(h, y1), max(0, x0):min(w, x1)]
    canvas = _room_canvas(640, 480)
    target_w, target_h = 440, 420
    person = cv2.resize(crop, (target_w, target_h), interpolation=cv2.INTER_AREA)
    px = max(0, min(640 - target_w, (640 - target_w) // 2 + dx))
    py = max(0, min(480 - target_h, 480 - target_h + dy))
    # Feathered alpha blend around borders so background integrates cleanly.
    mask = np.ones((target_h, target_w), dtype=np.float32)
    feather = 18
    ramp = np.linspace(0.0, 1.0, feather, dtype=np.float32)
    mask[:feather, :] *= ramp[:, None]
    mask[:, :feather] *= ramp[None, :]
    mask[:, -feather:] *= ramp[::-1][None, :]
    roi = canvas[py:py + target_h, px:px + target_w].astype(np.float32)
    blended = person.astype(np.float32) * mask[:, :, None] + roi * (1.0 - mask[:, :, None])
    canvas[py:py + target_h, px:px + target_w] = np.clip(blended, 0, 255).astype(np.uint8)
    return canvas


def _draw_glasses(frame: np.ndarray, cx: int = 320, cy: int = 185) -> None:
    cascade_path = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
    if cascade_path.is_file():
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        faces = cv2.CascadeClassifier(str(cascade_path)).detectMultiScale(gray, 1.1, 4)
        if len(faces) > 0:
            fx, fy, fw, fh = max(faces, key=lambda b: b[2] * b[3])
            cx = int(fx + fw * 0.50)
            cy = int(fy + fh * 0.38)
            rx = max(14, int(fw * 0.17))
            ry = max(9, int(fh * 0.10))
            gap = max(5, int(fw * 0.06))
            cv2.ellipse(frame, (cx - gap - rx, cy), (rx, ry), 0, 0, 360, (42, 46, 52), 1)
            cv2.ellipse(frame, (cx + gap + rx, cy), (rx, ry), 0, 0, 360, (42, 46, 52), 1)
            cv2.line(frame, (cx - gap, cy), (cx + gap, cy), (42, 46, 52), 1)
            return
    cv2.rectangle(frame, (cx - 52, cy - 14), (cx - 10, cy + 10), (42, 46, 52), 1)
    cv2.rectangle(frame, (cx + 10, cy - 14), (cx + 52, cy + 10), (42, 46, 52), 1)
    cv2.line(frame, (cx - 10, cy - 3), (cx + 10, cy - 3), (42, 46, 52), 1)


def _draw_phone_overlay(frame: np.ndarray, x: int = 445, y: int = 250, w: int = 78, h: int = 148) -> None:
    cv2.rectangle(frame, (x, y), (x + w, y + h), (22, 24, 28), -1)
    cv2.rectangle(frame, (x, y), (x + w, y + h), (150, 158, 168), 2)
    cv2.rectangle(frame, (x + 6, y + 14), (x + w - 6, y + h - 16), (205, 224, 242), -1)
    cv2.circle(frame, (x + w // 2, y + 7), 2, (80, 90, 100), -1)
    for line_idx in range(5):
        ly = y + 28 + line_idx * 18
        cv2.line(frame, (x + 14, ly), (x + w - 16, ly), (95, 115, 140), 2)


def _draw_book_overlay(frame: np.ndarray, x: int = 140, y: int = 320) -> None:
    cv2.rectangle(frame, (x, y), (x + 170, y + 125), (235, 236, 240), -1)
    cv2.rectangle(frame, (x, y), (x + 170, y + 125), (90, 75, 65), 3)
    cv2.line(frame, (x + 85, y), (x + 85, y + 125), (150, 150, 158), 2)
    for row in range(5):
        ly = y + 22 + row * 18
        cv2.line(frame, (x + 12, ly), (x + 76, ly), (85, 85, 92), 1)
        cv2.line(frame, (x + 94, ly), (x + 158, ly), (85, 85, 92), 1)


def _apply_spoof_effect(frame: np.ndarray, kind: str, frame_idx: int) -> np.ndarray:
    h, w = frame.shape[:2]
    if kind == "photo_spoof":
        # Planar printed border + slight perspective tilt + matte contrast compression.
        bordered = cv2.copyMakeBorder(frame, 24, 24, 24, 24, cv2.BORDER_CONSTANT, value=(238, 236, 232))
        resized = cv2.resize(bordered, (w, h), interpolation=cv2.INTER_AREA)
        src = np.float32([[0, 0], [w - 1, 0], [w - 1, h - 1], [0, h - 1]])
        shift = 18 + int(4 * math.sin(frame_idx * 0.2))
        dst = np.float32([[shift, 14], [w - 22, 26], [w - shift, h - 18], [20, h - 24]])
        warped = cv2.warpPerspective(resized, cv2.getPerspectiveTransform(src, dst), (w, h), borderValue=(85, 92, 100))
        return warped
    # screen_replay: dark tablet bezel + high-frequency moire scanlines + cool blue cast.
    out = _room_canvas(w, h)
    inner = cv2.resize(frame, (w - 96, h - 76), interpolation=cv2.INTER_AREA).astype(np.float32)
    yy = np.arange(inner.shape[0], dtype=np.float32)[:, None]
    moire = 1.0 + 0.08 * np.sin((yy + frame_idx * 0.7) * 1.9)
    inner[:, :, 0] = np.clip(inner[:, :, 0] * 1.10 * moire, 0, 255)
    inner[:, :, 1] = np.clip(inner[:, :, 1] * 0.98 * moire, 0, 255)
    inner[:, :, 2] = np.clip(inner[:, :, 2] * 0.88 * moire, 0, 255)
    cv2.rectangle(out, (36, 26), (w - 36, h - 26), (18, 20, 24), -1)
    out[38:38 + inner.shape[0], 48:48 + inner.shape[1]] = inner.astype(np.uint8)
    return out


def _write_mp4(path: Path, frames: list[np.ndarray], fps: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    h, w = frames[0].shape[:2]
    tmp = path.with_name(path.name + ".tmp.mp4")
    writer = cv2.VideoWriter(str(tmp), cv2.VideoWriter_fourcc(*"mp4v"), float(fps), (w, h))
    if not writer.isOpened():
        raise RuntimeError(f"OpenCV VideoWriter could not open {tmp}")
    try:
        for f in frames:
            writer.write(f)
    finally:
        writer.release()
    tmp.replace(path)


def generate_procedural_asset(uri: str, cache_dir: Path, force_synthetic: bool = False) -> Path:
    parsed = urlparse(uri)
    kind = parsed.netloc
    params = {k: v[0] for k, v in parse_qs(parsed.query).items()}
    digest = hashlib.sha256(f"{uri}|synth={int(force_synthetic)}".encode("utf-8")).hexdigest()[:16]
    out_dir = cache_dir / "procedural"
    out_dir.mkdir(parents=True, exist_ok=True)

    photo = None if force_synthetic else _builtin_photo()

    if kind == "prop":
        obj = params.get("object", "cell_phone")
        target = out_dir / f"prop_{obj}_{digest}.jpg"
        if not target.is_file():
            prop = np.full((210, 104, 3), 24, dtype=np.uint8)
            _draw_phone_overlay(prop, x=6, y=6, w=92, h=198)
            ok, buf = cv2.imencode(".jpg", prop, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                raise RuntimeError("Could not encode procedural prop JPEG")
            target.write_bytes(buf.tobytes())
        return target

    if kind == "reference":
        persona = params.get("persona", "p01")
        target = out_dir / f"ref_{persona}_{digest}.jpg"
        if not target.is_file():
            img = (
                _photographic_person_frame(photo, persona)
                if photo is not None
                else _synthetic_portrait(persona)
            )
            ok, buf = cv2.imencode(".jpg", img, [int(cv2.IMWRITE_JPEG_QUALITY), 92])
            if not ok:
                raise RuntimeError("Could not encode procedural reference JPEG")
            target.write_bytes(buf.tobytes())
        return target

    if kind == "face_clip":
        persona = params.get("persona", "p01")
        behavior = params.get("behavior", "honest_frontal")
        duration = float(params.get("duration", "10"))
        fps = int(params.get("fps", "15"))
        glasses = params.get("glasses", "0") == "1"
        target = out_dir / f"face_{persona}_{behavior}_{digest}.mp4"
        if target.is_file():
            return target

        total_frames = max(1, round(duration * fps))
        frames: list[np.ndarray] = []
        for idx in range(total_frames):
            t = idx / max(1, fps)
            sway_x = round(4 * math.sin(t * 1.3))
            sway_y = round(3 * math.cos(t * 1.0))
            if behavior == "face_missing":
                frame = _room_canvas(640, 480)
            else:
                extra_x = 125 if behavior == "side_camera" else (85 if behavior == "looking_away" else 0)
                extra_y = 70 if behavior == "looking_down" else 0
                second = behavior == "second_person"
                if photo is not None:
                    frame = _photographic_person_frame(
                        photo, persona, dx=sway_x + extra_x, dy=sway_y + extra_y, second_person=second
                    )
                else:
                    frame = _synthetic_portrait(persona, dx=sway_x + extra_x, dy=sway_y + extra_y)
                    if second:
                        helper = _synthetic_portrait("p02", dx=-175, dy=20)
                        frame[:, :240] = helper[:, :240]

                if glasses:
                    _draw_glasses(frame, cx=320 + sway_x + extra_x)
                if behavior == "phone":
                    _draw_phone_overlay(frame, x=438 + sway_x, y=248 + sway_y)
                elif behavior == "book":
                    _draw_book_overlay(frame, x=130 + sway_x, y=325 + sway_y)
                elif behavior in ("photo_spoof", "screen_replay"):
                    frame = _apply_spoof_effect(frame, behavior, idx)
            frames.append(frame)

        _write_mp4(target, frames, fps)
        return target

    if kind == "desk_clip":
        behavior = params.get("behavior", "paper_clean")
        duration = float(params.get("duration", "10"))
        fps = int(params.get("fps", "15"))
        target = out_dir / f"desk_{behavior}_{digest}.mp4"
        if target.is_file():
            return target

        total_frames = max(1, round(duration * fps))
        frames = []
        for idx in range(total_frames):
            sec = idx / max(1, fps)
            desk = np.full((480, 640, 3), (62, 78, 96), dtype=np.uint8)
            # Subtle wood-grain lines outside paper
            for gx in range(0, 640, 32):
                cv2.line(desk, (gx, 0), (gx, 480), (58, 73, 90), 1)
            # Crisp upright light A4 sheet well inside [3..w-3, 3..h-3]
            cv2.rectangle(desk, (150, 36), (490, 444), (242, 242, 245), -1)
            # Initial two handwritten lines
            cv2.line(desk, (185, 95), (430, 95), (35, 35, 42), 2)
            cv2.line(desk, (185, 125), (395, 125), (35, 35, 42), 2)

            if behavior == "paper_writing" and sec >= 2.2:
                # Additional thin high-contrast ink strokes persisting across multiple samples
                cv2.line(desk, (185, 175), (445, 175), (26, 26, 32), 2)
                cv2.line(desk, (185, 205), (435, 205), (26, 26, 32), 2)
                cv2.line(desk, (185, 235), (410, 235), (26, 26, 32), 2)
            elif behavior == "paper_shadow":
                # Smooth soft gradient shadow (no thin ink blackhat contrast >= 26)
                xx = np.arange(640, dtype=np.float32)[None, :]
                center = 200.0 + 180.0 * math.sin(sec * 0.7)
                atten = 1.0 - 0.16 * np.exp(-((xx - center) ** 2) / (2.0 * 95.0 ** 2))
                desk = np.clip(desk.astype(np.float32) * atten[:, :, None], 0, 255).astype(np.uint8)
            elif behavior == "phone" and 2.0 <= sec <= 7.5:
                _draw_phone_overlay(desk, x=505, y=165, w=84, h=158)

            frames.append(desk)

        _write_mp4(target, frames, fps)
        return target

    if kind == "audio_clip":
        behavior = params.get("behavior", "silence")
        duration = float(params.get("duration", "10"))
        rate = 16000
        target = out_dir / f"audio_{behavior}_{digest}.wav"
        if target.is_file():
            return target

        n = max(1, round(duration * rate))
        t = np.arange(n, dtype=np.float64) / rate
        rng = np.random.default_rng(abs(hash(behavior)) % (2**32))

        if behavior == "silence":
            sig = np.zeros(n, dtype=np.float64)
        elif behavior in ("speech_clear", "speech_whisper"):
            # Voiced + formant-modulated syllable train calibrated for WebRTC VAD (mode 2/3).
            f0 = 155.0 + 18.0 * np.sin(2.0 * math.pi * 1.4 * t)
            phase = 2.0 * math.pi * np.cumsum(f0) / rate
            harmonic = (
                0.55 * np.sin(phase)
                + 0.35 * np.sin(2.0 * phase)
                + 0.25 * np.sin(3.0 * phase)
                + 0.20 * np.sin(2.0 * math.pi * 620.0 * t)
                + 0.15 * np.sin(2.0 * math.pi * 1650.0 * t)
                + 0.08 * np.sin(2.0 * math.pi * 2650.0 * t)
            )
            aspiration = rng.normal(0.0, 0.05 if behavior == "speech_clear" else 0.11, size=n)
            # Active 4.2 Hz syllable cadence (~78% duty cycle -> > 6s speech in a 10s window)
            syllable_env = np.clip(0.55 + 0.65 * np.sin(2.0 * math.pi * 4.2 * t), 0.0, 1.0)
            amp = 0.34 if behavior == "speech_clear" else 0.14
            sig = amp * syllable_env * (harmonic + aspiration)
        elif behavior == "noise_keyboard":
            # Very short 5 ms impulsive keystroke clicks every ~350 ms (total active < 0.3s in 10s)
            sig = np.zeros(n, dtype=np.float64)
            step = int(0.35 * rate)
            burst_len = int(0.005 * rate)
            for pos in range(int(0.1 * rate), n - burst_len, step):
                decay = np.exp(-np.linspace(0.0, 4.0, burst_len))
                sig[pos:pos + burst_len] = 0.18 * rng.normal(0.0, 1.0, size=burst_len) * decay
        else:
            # Sparse short cough/bump bursts (< 0.6s total across 10s)
            sig = np.zeros(n, dtype=np.float64)
            for onset_sec in (1.8, 5.4, 8.3):
                pos = int(onset_sec * rate)
                blen = int(0.08 * rate)
                if pos + blen < n:
                    env = np.hanning(blen)
                    sig[pos:pos + blen] = 0.20 * rng.normal(0.0, 1.0, size=blen) * env

        pcm = np.clip(sig * 32767.0, -32768, 32767).astype(np.int16)
        tmp = target.with_name(target.name + ".tmp.wav")
        with wave.open(str(tmp), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(rate)
            wf.writeframes(pcm.tobytes())
        tmp.replace(target)
        return target

    raise ValueError(f"Unsupported procedural generator URI: {uri}")
