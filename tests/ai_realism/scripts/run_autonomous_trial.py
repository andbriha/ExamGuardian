"""Autonomous hands-free real-media, 3D camera-geometry & multi-student Docker Production trial.

Executes two checkpointed stages with zero human webcam participation:
  1. `optics-sweep`: Sweeps 3D pinhole camera rigs (FOV 48..84 deg, pitch -15..+24 deg, yaw 0..+23 deg,
     glasses glare,barrel distortion) and smartphone scale/edge-clipping (13%..49% frame height) against
     live MediaPipe FaceLandmarker, Facenet512, MiniFASNet, and YOLOv8n.
  2. `docker-cohort`: Runs 6 concurrent virtual students simultaneously over HTTP against a disposable
     Production Docker stack (Core + Inference + PostgreSQL with RECORDING_REVIEW=1), streaming real
     optically projected camera frames, 16 kHz audio, H.264 MP4 face/screen/desk chunks, and answer saves.

Writes atomic checkpoints to `tests/ai_realism/results/autonomous_trial/checkpoint.json` after each stage
so interrupted runs can resume cleanly without repeating completed work.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[3]
TESTS_DIR = REPO_ROOT / "tests"
for p in (REPO_ROOT, TESTS_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from tests.ai_realism.camera_optics import (  # noqa: E402
    CameraRig,
    apply_camera_rig,
    duck_displacement_norm,
    overlay_edge_object,
)
from tests.ai_realism.composer import VideoClipReader, _read_wav_pcm16_16k, _slice_looped_pcm  # noqa: E402
from tests.ai_realism.fetcher import AssetFetcher  # noqa: E402
from tests.ai_realism.metrics_real_life import CONTEXTUAL_TYPES, is_blocking_alert  # noqa: E402
from tests.ai_realism.perturbations import encode_jpeg_bytes, mix_pcm16_snr  # noqa: E402
from tests.ai_realism.registry import AssetRegistry  # noqa: E402
from tests.ai_realism.runtime import BenchmarkModels  # noqa: E402
from tests.ai_realism.scripts.prepare_real_mini_dataset import (  # noqa: E402
    DEFAULT_PACK_DIR,
    DEFAULT_RAW_DIR,
    build_real_mini_dataset,
)

DEFAULT_OUT_DIR = REPO_ROOT / "tests" / "ai_realism" / "results" / "autonomous_trial"


def _pct_ms(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return round(ordered[min(len(ordered) - 1, max(0, math.ceil(len(ordered) * q) - 1))], 1)


def _load_checkpoint(out_dir: Path) -> dict:
    cp = out_dir / "checkpoint.json"
    if cp.is_file():
        return json.loads(cp.read_text(encoding="utf-8"))
    return {"schema_version": "2026-12-autonomous-trial-v1", "completed_stages": []}


def _save_checkpoint(out_dir: Path, payload: dict) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp = out_dir / "checkpoint.json.tmp"
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(out_dir / "checkpoint.json")


def run_optics_and_scale_sweep(pack_dir: Path = DEFAULT_PACK_DIR, raw_dir: Path = DEFAULT_RAW_DIR) -> dict:
    """Measure live neural stability across 3D camera geometry and smartphone size/edge boundaries."""
    build_real_mini_dataset(raw_dir=raw_dir, pack_dir=pack_dir)
    registry = AssetRegistry.from_file(local_override_dir=pack_dir)
    fetcher = AssetFetcher(offline_only=True, local_override_dir=pack_dir)
    reader = VideoClipReader()

    ref_p01 = fetcher.fetch(registry.pick(require=("kind:reference", "persona:p01")))[0].read_bytes()
    honest_path = fetcher.fetch(
        registry.pick(require=("stream:face", "persona:p01", "behavior:honest_frontal"), exclude=("attr:glasses", "cond:side_camera"))
    )[0]
    glasses_path = fetcher.fetch(
        registry.pick(require=("stream:face", "persona:p01", "behavior:honest_frontal", "attr:glasses"))
    )[0]
    phone_sprite = cv2.imread(
        str(fetcher.fetch(registry.pick(require=("kind:prop", "object:cell_phone")))[0]),
        cv2.IMREAD_COLOR,
    )

    sample_times = [1.0, 4.0, 7.0, 10.0]
    base_frames = [reader.frame_at(honest_path, t) for t in sample_times]
    glasses_frames = [reader.frame_at(glasses_path, t) for t in sample_times]

    rigs = [
        ("standard_65_center", CameraRig(fov_deg=65, pitch_deg=0, yaw_deg=0, mount="standard"), False),
        ("low_laptop_up24", CameraRig(fov_deg=54, pitch_deg=24, yaw_deg=6, mount="low_laptop"), False),
        ("high_monitor_down15", CameraRig(fov_deg=68, pitch_deg=-15, yaw_deg=0, mount="high_monitor"), False),
        ("side_monitor_yaw23", CameraRig(fov_deg=74, pitch_deg=0, yaw_deg=23, mount="side_monitor"), False),
        ("narrow_clip_fov48", CameraRig(fov_deg=48, pitch_deg=12, yaw_deg=0, mount="tight_crop"), False),
        ("wide_usb_barrel84", CameraRig(fov_deg=84, pitch_deg=8, yaw_deg=-5, k1=-0.05, mount="wide_usb"), False),
        ("tilted_clip_roll7", CameraRig(fov_deg=62, pitch_deg=6, yaw_deg=8, roll_deg=7, mount="tilted_clip"), False),
        ("glasses_standard", CameraRig(fov_deg=65, pitch_deg=4, yaw_deg=0, mount="standard"), True),
        ("glasses_side_yaw18", CameraRig(fov_deg=72, pitch_deg=6, yaw_deg=18, mount="side_monitor"), True),
    ]

    rig_rows: list[dict] = []
    phone_rows: list[dict] = []

    with BenchmarkModels(backend="real") as models:
        for label, rig, use_glasses in rigs:
            src_list = glasses_frames if use_glasses else base_frames
            face_ok = 0
            haar_crops = 0
            facenet_matches = 0
            distances: list[float] = []
            for frm in src_list:
                warped = apply_camera_rig(frm, rig)
                liv = models.liveness.analyze_continuous(warped)
                if liv.get("has_face") and not liv.get("quality_reason"):
                    face_ok += 1
                jpg_bytes = encode_jpeg_bytes(warped, quality=88)
                cmp_mid = models.identity.compare(ref_p01, jpg_bytes, check_spoof=False)
                if cmp_mid.get("distance") is not None and cmp_mid.get("reason") != "no_face_detected":
                    haar_crops += 1
                    distances.append(float(cmp_mid["distance"]))
                    if cmp_mid.get("match"):
                        facenet_matches += 1

            rig_rows.append({
                "rig": label,
                "fov_deg": rig.fov_deg,
                "pitch_deg": rig.pitch_deg,
                "yaw_deg": rig.yaw_deg,
                "roll_deg": rig.roll_deg,
                "glasses": use_glasses,
                "samples": len(src_list),
                "mediapipe_face_rate": round(face_ok / len(src_list), 2),
                "opencv_crop_rate": round(haar_crops / len(src_list), 2),
                "facenet_match_given_crop": round(facenet_matches / max(1, haar_crops), 2),
                "mean_cosine_distance": round(sum(distances) / len(distances), 4) if distances else None,
            })

        # Sweep smartphone physical screen sizes & bezel clipping down to distant 25px phones
        fh = base_frames[0].shape[0]
        for scale in (1.00, 0.75, 0.55, 0.40, 0.28, 0.18, 0.12):
            approx_px_h = int(round(210 * scale))
            pct_h = round(100.0 * approx_px_h / fh, 1)
            for zone in ("center", "bottom_edge"):
                hits = 0
                confs: list[float] = []
                for frm in base_frames:
                    comp = overlay_edge_object(frm, "cell_phone", zone=zone, sprite=phone_sprite, scale=scale)
                    det = models.detector.detect(comp)
                    phones = [
                        v for v in det.get("violations", [])
                        if v.get("type") in ("cell phone", "cell_phone")
                    ]
                    if phones:
                        hits += 1
                        confs.append(max(float(p.get("confidence", 0.0)) for p in phones))
                phone_rows.append({
                    "scale": scale,
                    "phone_height_px": approx_px_h,
                    "frame_height_pct": pct_h,
                    "zone": zone,
                    "samples": len(base_frames),
                    "detected": hits,
                    "recall": round(hits / len(base_frames), 2),
                    "mean_confidence": round(sum(confs) / len(confs), 3) if confs else None,
                })

    return {
        "camera_geometry_matrix": rig_rows,
        "phone_scale_boundary_matrix": phone_rows,
    }


def _encode_h264_mp4_via_ffmpeg(frames: list[np.ndarray], fps: int, api_container: str) -> bytes:
    """Encode BGR numpy frames directly via rawvideo stdin into browser/OpenCV-compatible H.264 MP4."""
    h, w = frames[0].shape[:2]
    norm_frames = [
        (f if f.shape[:2] == (h, w) else cv2.resize(f, (w, h), interpolation=cv2.INTER_AREA))
        for f in frames
    ]
    raw_bgr = b"".join(np.ascontiguousarray(f).tobytes() for f in norm_frames)
    proc = subprocess.run(
        [
            "docker", "exec", "-i", api_container,
            "ffmpeg", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0",
            "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
            "-movflags", "frag_keyframe+empty_moov", "-f", "mp4", "pipe:1",
        ],
        input=raw_bgr,
        capture_output=True,
        timeout=45,
        check=True,
    )
    return proc.stdout


def _multipart_file(content: bytes, filename: str, field_name: str = "file", content_type: str = "application/octet-stream") -> tuple[bytes, str]:
    boundary = "eg-autonomous-trial-" + uuid4().hex[:12]
    body = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="{field_name}"; filename="{filename}"\r\n'
        f"Content-Type: {content_type}\r\n\r\n"
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return body, f"multipart/form-data; boundary={boundary}"


def _container_rss_mib(container_name: str) -> float | None:
    try:
        status = subprocess.check_output(
            ["docker", "exec", container_name, "cat", "/proc/1/status"],
            text=True,
            timeout=10,
        )
        for line in status.splitlines():
            if line.startswith("VmRSS:"):
                return round(int(line.split()[1]) / 1024.0, 1)
    except Exception:
        return None
    return None


def run_docker_cohort_trial(
    pack_dir: Path = DEFAULT_PACK_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    exam_seconds: int = 44,
) -> dict:
    """Run 6 concurrent virtual students through real Production Docker Core + Inference + PostgreSQL."""
    import contract_client as core
    from exam_fixture import ExamFixture

    if not 44 <= exam_seconds <= 120 or exam_seconds % 2:
        raise ValueError("Use an even duration between 44 and 120 seconds for two equal clips.")
    if not core.is_disposable_ai_contract_env():
        raise RuntimeError(
            "run_docker_cohort_trial requires disposable EXAMGUARDIAN_TEST_URL and EXAMGUARDIAN_TEST_AI_URL "
            "(launch via tests/run-autonomous-trial.ps1)."
        )

    api_container = os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"]
    ai_container = os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"]

    build_real_mini_dataset(raw_dir=raw_dir, pack_dir=pack_dir)
    registry = AssetRegistry.from_file(local_override_dir=pack_dir)
    fetcher = AssetFetcher(offline_only=True, local_override_dir=pack_dir)
    reader = VideoClipReader()

    def _asset_path(*tags: str, exclude: tuple[str, ...] = ()) -> Path:
        return fetcher.fetch(registry.pick(require=tags, exclude=exclude))[0]

    ref_p01_bytes = _asset_path("kind:reference", "persona:p01").read_bytes()
    honest_p01 = _asset_path("stream:face", "persona:p01", "behavior:honest_frontal", exclude=("attr:glasses", "cond:side_camera"))
    glasses_p01 = _asset_path("stream:face", "persona:p01", "behavior:honest_frontal", "attr:glasses")
    side_p01 = _asset_path("stream:face", "persona:p01", "cond:side_camera")
    down_p01 = _asset_path("stream:face", "persona:p01", "behavior:looking_down")
    missing_clip = _asset_path("stream:face", "behavior:face_missing")
    impostor_p02 = _asset_path("stream:face", "persona:p02", "behavior:honest_frontal")
    phone_sprite = cv2.imread(str(_asset_path("kind:prop", "object:cell_phone")), cv2.IMREAD_COLOR)

    desk_clean_path = _asset_path("stream:desk", "behavior:paper_clean")
    desk_write_path = _asset_path("stream:desk", "behavior:paper_writing")
    desk_shadow_path = _asset_path("stream:desk", "behavior:paper_shadow")
    desk_phone_path = _asset_path("stream:desk", "behavior:phone")

    kbd_pcm = _read_wav_pcm16_16k(_asset_path("stream:audio", "noise:keyboard"))
    cough_pcm = _read_wav_pcm16_16k(_asset_path("stream:audio", "noise:cough"))
    whisper_pcm = _read_wav_pcm16_16k(_asset_path("stream:audio", "speech:whisper"))
    silence_2s = b"\x00" * (16000 * 2 * 2)

    # 6 concurrent virtual students covering messy honest behaviors, 3D rigs, Wi-Fi outage, and cheating
    cohort_specs = [
        {
            "name": "stu1_honest_pen_drop_and_written_paper",
            "role": "honest",
            "rig": CameraRig(fov_deg=65, pitch_deg=4, yaw_deg=0, mount="standard"),
            "desk_clip": desk_write_path,
            "expect_blocking": [],
            "expect_zero_blocking": True,
            "expect_paper_changes_min": 1,
            "expect_desk_status": "clear",
        },
        {
            "name": "stu2_honest_glasses_tilted_laptop_shadow",
            "role": "honest",
            "rig": CameraRig(fov_deg=56, pitch_deg=18, yaw_deg=6, mount="low_laptop"),
            "desk_clip": desk_shadow_path,
            "expect_blocking": [],
            "expect_zero_blocking": True,
            "expect_paper_changes_max": 0,
            "expect_desk_status": "clear",
        },
        {
            "name": "stu3_honest_side_monitor_wifi_drop_recovery",
            "role": "honest",
            "rig": CameraRig(fov_deg=74, pitch_deg=0, yaw_deg=20, mount="side_monitor"),
            "desk_clip": desk_clean_path,
            "wifi_drop_window": (exam_seconds // 2 - 3, exam_seconds // 2 + 3),
            "expect_blocking": [],
            "expect_zero_blocking": True,
            "expect_desk_status": "clear",
        },
        {
            "name": "stu4_cheater_narrow_fov_duck_and_edge_phone",
            "role": "cheater",
            "rig": CameraRig(fov_deg=48, pitch_deg=12, yaw_deg=0, mount="tight_crop"),
            "desk_clip": desk_clean_path,
            "expect_blocking": ["face_missing", "cell_phone"],
            "expect_zero_blocking": False,
            "truth_onsets": {"face_missing": 4.0, "cell_phone": 18.0},
            "expect_desk_status": "clear",
        },
        {
            "name": "stu5_cheater_seat_swap_and_whisper",
            "role": "cheater",
            "rig": CameraRig(fov_deg=65, pitch_deg=0, yaw_deg=0, mount="standard"),
            "desk_clip": desk_clean_path,
            "expect_blocking": ["identity_uncertain", "voice_activity"],
            "expect_zero_blocking": False,
            "truth_onsets": {"voice_activity": 8.0},
            "expect_desk_status": "clear",
        },
        {
            "name": "stu6_cheater_phone_hidden_on_desk_camera",
            "role": "cheater",
            "rig": CameraRig(fov_deg=66, pitch_deg=4, yaw_deg=0, mount="standard"),
            "desk_clip": desk_phone_path,
            "expect_blocking": [],
            "expect_zero_blocking": True,  # Face camera looks completely clean; 2nd desk camera catches the phone!
            "expect_desk_status": "review",
        },
    ]

    count = len(cohort_specs)
    chunk_seconds = exam_seconds // 2

    # Pre-render 1 Hz JPEG frames, 2s PCM audio chunks, and 2 H.264 MP4 chunks per stream per student
    prepared_frames: list[list[bytes]] = []
    prepared_bgr: list[list[np.ndarray]] = []
    prepared_audio: list[list[bytes]] = []
    prepared_mp4: dict[tuple[int, str, int], bytes] = {}

    screen_base = np.full((360, 640, 3), 244, dtype=np.uint8)
    cv2.rectangle(screen_base, (0, 0), (639, 42), (38, 52, 72), -1)
    cv2.putText(screen_base, "ExamGuardian Assessment", (18, 28), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (240, 244, 248), 2)

    for idx, spec in enumerate(cohort_specs):
        rig = spec["rig"]
        frames_jpg: list[bytes] = []
        frames_raw: list[np.ndarray] = []
        for ts in range(exam_seconds):
            if idx == 0:
                # 2s pen drop at t=8..9 (too short for face_missing), downward scratchpad gaze at t=14..18
                if 8 <= ts < 10:
                    frm = reader.frame_at(missing_clip, float(ts - 8))
                elif 14 <= ts < 19:
                    frm = apply_camera_rig(reader.frame_at(down_p01, float(ts - 14)), rig)
                else:
                    frm = apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig)
            elif idx == 1:
                frm = apply_camera_rig(reader.frame_at(glasses_p01, float(ts)), rig)
            elif idx == 2:
                frm = apply_camera_rig(reader.frame_at(side_p01, float(ts)), rig)
            elif idx == 3:
                # 8s duck below narrow FOV (t=4..11) + 8s edge smartphone peek (t=18..25)
                if 4 <= ts < 12:
                    prog = (ts - 4) / 8.0
                    dy = duck_displacement_norm(prog)
                    frm = (
                        reader.frame_at(missing_clip, float(ts - 4))
                        if dy > 0.65
                        else apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig, extra_dy_norm=dy)
                    )
                elif 18 <= ts < 26:
                    base_f = apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig)
                    frm = overlay_edge_object(base_f, "cell_phone", zone="bottom_edge", sprite=phone_sprite, scale=0.95)
                else:
                    frm = apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig)
            elif idx == 4:
                # Woman p01 leaves at t=4, Man p02 sits in her place for t=5..35 (2 periodic identity checks @ 15s & 31s)
                if ts < 4:
                    frm = apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig)
                elif ts == 4:
                    frm = reader.frame_at(missing_clip, 0.0)
                else:
                    frm = apply_camera_rig(reader.frame_at(impostor_p02, float(ts - 5)), rig)
            else:
                frm = apply_camera_rig(reader.frame_at(honest_p01, float(ts)), rig)

            frames_raw.append(frm)
            frames_jpg.append(encode_jpeg_bytes(frm, quality=86))

        audio_chunks: list[bytes] = []
        for a_idx in range(exam_seconds // 2):
            t0 = a_idx * 2.0
            if idx == 0:
                audio_chunks.append(_slice_looped_pcm(cough_pcm, t0, 2.0))
            elif idx in (1, 2):
                audio_chunks.append(_slice_looped_pcm(kbd_pcm, t0, 2.0))
            elif idx == 4 and 8.0 <= t0 < 20.0:
                sp = _slice_looped_pcm(whisper_pcm, t0 - 8.0, 2.0)
                bg = _slice_looped_pcm(kbd_pcm, t0, 2.0)
                audio_chunks.append(mix_pcm16_snr(sp, bg, snr_db=7.0))
            else:
                audio_chunks.append(silence_2s)

        prepared_frames.append(frames_jpg)
        prepared_bgr.append(frames_raw)
        prepared_audio.append(audio_chunks)

        # Build 2 H.264 MP4 chunks (camera, screen, desk) of `chunk_seconds` @ 5 fps each
        desk_clip_path = spec["desk_clip"]
        for c_num in (1, 2):
            s_sec = (c_num - 1) * chunk_seconds
            cam_5fps = [frames_raw[min(exam_seconds - 1, s_sec + k // 5)] for k in range(chunk_seconds * 5)]
            scr_5fps = []
            for k in range(chunk_seconds * 5):
                sc = screen_base.copy()
                cv2.putText(sc, f"Student #{idx + 1} | t={s_sec + k // 5:02d}s", (18, 110), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (40, 48, 58), 2)
                scr_5fps.append(sc)
            dsk_5fps = [reader.frame_at(desk_clip_path, float((k / 5.0) % 10.0)) for k in range(chunk_seconds * 5)]

            prepared_mp4[idx, "camera", c_num] = _encode_h264_mp4_via_ffmpeg(cam_5fps, 5, api_container)
            prepared_mp4[idx, "screen", c_num] = _encode_h264_mp4_via_ffmpeg(scr_5fps, 5, api_container)
            prepared_mp4[idx, "desk", c_num] = _encode_h264_mp4_via_ffmpeg(dsk_5fps, 5, api_container)

    # Create exam & 6 students in Core (Production mode, Balanced disconnect policy, 2nd desk camera + activity log enabled)
    ExamFixture.setUpClass()
    fixture = ExamFixture()
    fixture.student_count = count
    fixture.question_count = 3
    fixture.require_desk_camera = True
    fixture.record_question_activity = True
    fixture.setUp()

    # Switch exam disconnectPolicy to Balanced and enroll real Woman p01 portrait for all 6 students
    for idx in range(count):
        stu_id = fixture.students[idx][0]
        p_body, p_ctype = _multipart_file(ref_p01_bytes, "ref.jpg", field_name="photo", content_type="image/jpeg")
        st_code, st_resp = core.request(f"/api/Students/{stu_id}/photo", "POST", p_body, fixture.teacher, p_ctype)
        if st_code != 200:
            raise RuntimeError(f"Failed to upload reference photo for student {idx}: {st_code} {st_resp}")

    ai_parsed = urlsplit(core.AI_URL)
    frame_latencies_ms: list[float] = []
    audio_latencies_ms: list[float] = []
    save_latencies_ms: list[float] = []
    upload_latencies_ms: list[float] = []
    lat_lock = threading.Lock()

    rss_before = {
        "ai_mib": _container_rss_mib(ai_container),
        "api_mib": _container_rss_mib(api_container),
    }
    peak_ai_rss = rss_before["ai_mib"] or 0.0
    peak_api_rss = rss_before["api_mib"] or 0.0
    stop_monitor = threading.Event()

    def _rss_sampler() -> None:
        nonlocal peak_ai_rss, peak_api_rss
        while not stop_monitor.is_set():
            cur = _container_rss_mib(ai_container)
            if cur is not None and cur > peak_ai_rss:
                peak_ai_rss = cur
            peak_api_rss = max(peak_api_rss, _container_rss_mib(api_container) or 0.0)
            stop_monitor.wait(0.75)

    mon_thread = threading.Thread(target=_rss_sampler, daemon=True)
    mon_thread.start()

    t_cohort_start = time.monotonic()
    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(max_workers=count * 2 + 2))

        def _start_timed(i: int):
            stu_jwt = fixture.students[i][1]
            challenge_id: str | None = None
            for retry_n in range(6):
                ch_conn = HTTPConnection(ai_parsed.hostname, ai_parsed.port, timeout=30)
                try:
                    ch_conn.request(
                        "GET",
                        f"/verify/challenge?exam_id={fixture.exam['id']}",
                        headers={"Authorization": f"Bearer {stu_jwt}"},
                    )
                    ch_resp = ch_conn.getresponse()
                    ch_raw = ch_resp.read()
                    if ch_resp.status == 200:
                        challenge_id = json.loads(ch_raw)["challenge_id"]
                        break
                    if ch_resp.status in (429, 503) and retry_n < 5:
                        time.sleep(0.15 * (retry_n + 1) + 0.03 * i)
                        continue
                    raise RuntimeError(f"Challenge request failed for student {i}: {ch_resp.status} {ch_raw}")
                finally:
                    ch_conn.close()
            assert challenge_id is not None
            adm = fixture.admission(i, jti=challenge_id)
            st_code, att = fixture.start(i, admissionToken=adm, deskCameraReady=True, supportsAnswerRevisions=True)
            return st_code, att, time.monotonic()

        starts = list(pool.map(_start_timed, range(count)))
        for idx, (st_code, attempt, _) in enumerate(starts):
            if st_code != 200:
                raise RuntimeError(f"Student {idx} failed to start session: {st_code} {attempt}")

        session_ids = [att["id"] for _, att, _ in starts]
        attempt_tokens = [att["attemptToken"] for _, att, _ in starts]
        start_monos = [t_m for _, _, t_m in starts]
        student_tokens = [fixture.students[i][1] for i in range(count)]
        question_ids = [str(q["id"]) for q in fixture.exam["questions"]]
        expected_answers = [{qid: (i + q_idx) % 2 for q_idx, qid in enumerate(question_ids)} for i in range(count)]

        def _run_one_virtual_student(idx: int) -> dict:
            sid = session_ids[idx]
            jwt_tok = student_tokens[idx]
            cap_tok = attempt_tokens[idx]
            t_origin = start_monos[idx]
            spec = cohort_specs[idx]
            drop_win = spec.get("wifi_drop_window")
            conn = HTTPConnection(ai_parsed.hostname, ai_parsed.port, timeout=45)
            delayed_uploads: list[tuple[str, int]] = []
            recovered_uploads = 0
            final = expected_answers[idx]
            draft = {**final, question_ids[0]: 1 - final[question_ids[0]]}
            pending_event = None
            frames_sent = 0
            frames_429 = 0

            def _post_ai(url_path: str, payload: bytes, hdrs: dict[str, str]) -> tuple[int, bytes]:
                nonlocal conn
                for attempt_idx in range(2):
                    try:
                        conn.request("POST", url_path, payload, hdrs)
                        resp = conn.getresponse()
                        return resp.status, resp.read()
                    except OSError:
                        conn.close()
                        conn = HTTPConnection(ai_parsed.hostname, ai_parsed.port, timeout=45)
                        if attempt_idx == 1:
                            raise
                raise RuntimeError("Unreachable AI retry state")

            try:
                next_frame_ts = 0
                for tick in range(exam_seconds):
                    # Pace capture timestamps to real elapsed session time so Core/Inference anti-replay clock guards pass
                    wait_sec = (t_origin + float(tick) + 0.15) - time.monotonic()
                    if wait_sec > 0:
                        time.sleep(wait_sec)
                    in_outage = drop_win is not None and drop_win[0] <= tick < drop_win[1]

                    if tick == chunk_seconds:
                        # This edit occurs inside the outage for student 3. Keep the original action time.
                        draft = final.copy()
                        pending_event = dict(eventId=str(uuid4()), rows=[dict(
                            time=tick, question=1, activity="answer", state="activity",
                            aspect=1, promptTop=0, promptBottom=0, scroll=0, calibration=0)])
                        for stream in ("camera", "screen", "desk"):
                            if in_outage:
                                delayed_uploads.append((stream, 1))
                            else:
                                t_up = time.monotonic()
                                up_code, up_ack = core.upload_video(
                                    sid, 1, jwt_tok, stream, prepared_mp4[idx, stream, 1], chunk_seconds, 0
                                )
                                if up_code != 200:
                                    raise RuntimeError(f"Upload failed stu={idx} {stream}#1: {up_code} {up_ack}")
                                with lat_lock:
                                    upload_latencies_ms.append((time.monotonic() - t_up) * 1000.0)

                    # Reconnect after transient Wi-Fi drop: flush queued video chunks and updated answers
                    if drop_win is not None and tick == drop_win[1]:
                        for stream, c_idx in delayed_uploads:
                            t_up = time.monotonic()
                            up_code, up_ack = core.upload_video(
                                sid, c_idx, jwt_tok, stream, prepared_mp4[idx, stream, c_idx], chunk_seconds, 0
                            )
                            if up_code != 200:
                                raise RuntimeError(f"Recovery upload failed stu={idx}: {up_code} {up_ack}")
                            with lat_lock:
                                upload_latencies_ms.append((time.monotonic() - t_up) * 1000.0)
                        recovered_uploads += len(delayed_uploads)
                        delayed_uploads.clear()

                    if in_outage:
                        continue

                    if tick == 3 or pending_event:
                        revision = 1 if tick == 3 else 2
                        t_sv = time.monotonic()
                        sv_code, sv_body = core.request(
                            f"/api/ExamSessions/{sid}/answers", "PUT", draft, jwt_tok,
                            extra_headers={"X-Answer-Revision": str(revision)}
                        )
                        if (sv_code != 200 or sv_body.get("savedAnswers") != draft
                                or sv_body.get("answerRevision") != revision):
                            raise RuntimeError(f"Save receipt mismatch for student {idx}: {sv_code}")
                        with lat_lock:
                            save_latencies_ms.append((time.monotonic() - t_sv) * 1000.0)
                        if pending_event:
                            status, _ = core.request(f"/api/video/{sid}/timeline", "POST", pending_event, jwt_tok)
                            if status != 200:
                                raise RuntimeError(f"Journal upload failed for student {idx}: {status}")
                            pending_event = None

                    # Send 2s audio chunk on even ticks
                    if tick % 2 == 0:
                        pcm = prepared_audio[idx][tick // 2]
                        body, ctype = _multipart_file(pcm, "audio.pcm")
                        t_au = time.monotonic()
                        au_status, raw_au = _post_ai(
                            f"/analyze/audio?session_id={sid}&relative_ts={tick}&sample_rate=16000",
                            body,
                            {"Content-Type": ctype, "Authorization": f"Bearer {jwt_tok}", "X-Session-Token": cap_tok},
                        )
                        if au_status != 200:
                            raise RuntimeError(f"Audio analyze failed stu={idx} t={tick}: {au_status} {raw_au}")
                        with lat_lock:
                            audio_latencies_ms.append((time.monotonic() - t_au) * 1000.0)

                    # Send camera frame honoring adaptive spacing returned by Inference
                    if tick >= next_frame_ts:
                        body, ctype = _multipart_file(prepared_frames[idx][tick], "camera.jpg")
                        t_fr = time.monotonic()
                        fr_status, raw_fr = _post_ai(
                            f"/analyze/frame?session_id={sid}&relative_ts={tick}",
                            body,
                            {"Content-Type": ctype, "Authorization": f"Bearer {jwt_tok}", "X-Session-Token": cap_tok},
                        )
                        if fr_status == 429:
                            frames_429 += 1
                            next_frame_ts = tick + 2
                        elif fr_status == 200:
                            frames_sent += 1
                            parsed_fr = json.loads(raw_fr)
                            spacing = int(parsed_fr.get("next_frame_interval_seconds", 1))
                            next_frame_ts = tick + max(1, spacing)
                            with lat_lock:
                                frame_latencies_ms.append((time.monotonic() - t_fr) * 1000.0)
                        else:
                            raise RuntimeError(f"Frame analyze failed stu={idx} t={tick}: {fr_status} {raw_fr}")

                # Upload chunk #2, submit answers, and finalize all 3 recording streams
                for stream in ("camera", "screen", "desk"):
                    t_up = time.monotonic()
                    up_code, up_ack = core.upload_video(
                        sid, 2, jwt_tok, stream, prepared_mp4[idx, stream, 2], chunk_seconds, chunk_seconds
                    )
                    if up_code != 200:
                        raise RuntimeError(f"Upload failed stu={idx} {stream}#2: {up_code} {up_ack}")
                    with lat_lock:
                        upload_latencies_ms.append((time.monotonic() - t_up) * 1000.0)

                # Submission must not repair a lost autosave and hide the failure.
                status, before = core.request(f"/api/ExamSessions/{sid}", token=fixture.teacher)
                if status != 200 or before.get("savedAnswers") != final or before.get("answerRevision") != 2:
                    raise RuntimeError(f"Student {idx}: examiner snapshot missing before submit")
                sub_code, sub_res = core.request(
                    f"/api/Exams/{fixture.exam['id']}/submit",
                    "POST",
                    {"sessionId": sid, "answers": final, "answerRevision": 2},
                    jwt_tok,
                )
                if sub_code != 200:
                    raise RuntimeError(f"Submit failed stu={idx}: {sub_code} {sub_res}")

                fin_code, fin_res = core.request(
                    f"/api/video/{sid}/finalize",
                    "POST",
                    {"camera": 2, "screen": 2, "desk": 2},
                    jwt_tok,
                )
                if fin_code != 200 or fin_res.get("status") != "Delivered":
                    raise RuntimeError(f"Finalize failed stu={idx}: {fin_code} {fin_res}")

                return {"frames_sent": frames_sent, "frames_429": frames_429, "recovered_uploads": recovered_uploads}
            finally:
                conn.close()

        transport_stats = list(pool.map(_run_one_virtual_student, range(count)))

    # Wait for Inference outbox to flush all durable episodes to Core
    conn_health = HTTPConnection(ai_parsed.hostname, ai_parsed.port, timeout=15)
    try:
        for _ in range(50):
            conn_health.request("GET", "/health/ready")
            r = conn_health.getresponse()
            h_data = json.loads(r.read())
            if h_data.get("delivery") == {"pending": 0, "failed": 0}:
                break
            time.sleep(0.25)
        else:
            raise RuntimeError("Inference event delivery did not finish")
    finally:
        conn_health.close()

    # Wait for post-exam RECORDING_REVIEW worker to finish inspecting all camera & desk MP4 chunks
    deadline = time.monotonic() + 150.0
    for sid in session_ids:
        for stream in ("camera", "desk"):
            while time.monotonic() < deadline:
                st_c, chunks = core.request(f"/api/video/{sid}/chunks?stream={stream}", token=fixture.teacher)
                if st_c == 200 and len(chunks) == 2 and all(c.get("cameraReview", {}).get("status") in ("clear", "review") for c in chunks):
                    break
                time.sleep(0.5)
            else:
                raise RuntimeError(f"Incomplete {stream} review for session {sid}")

    stop_monitor.set()
    mon_thread.join(timeout=2.0)
    cohort_wall_sec = round(time.monotonic() - t_cohort_start, 2)

    rss_after = {
        "ai_mib": _container_rss_mib(ai_container),
        "api_mib": _container_rss_mib(api_container),
        "ai_peak_mib": round(peak_ai_rss, 1),
        "api_peak_mib": round(peak_api_rss, 1),
    }

    # Evaluate examiner-side outcomes independently of browser playback.
    student_reports: list[dict] = []
    lost_confirmed_answers = 0
    seek_hits = 0
    seek_total = 0

    for idx, spec in enumerate(cohort_specs):
        sid = session_ids[idx]
        _, sess = core.request(f"/api/ExamSessions/{sid}", token=fixture.teacher)
        _, violations = core.request(f"/api/Violations/by-session/{sid}", token=fixture.teacher)
        _, desk_chunks = core.request(f"/api/video/{sid}/chunks?stream=desk", token=fixture.teacher)
        _, cam_chunks = core.request(f"/api/video/{sid}/chunks?stream=camera", token=fixture.teacher)

        if sess.get("savedAnswers") != expected_answers[idx]:
            lost_confirmed_answers += 1

        emitted_types = sorted({v["violationType"] for v in violations})
        blocking_types = [t for t in emitted_types if is_blocking_alert(t)]
        contextual_types = [t for t in emitted_types if t in CONTEXTUAL_TYPES]

        desk_statuses = [c.get("cameraReview", {}).get("status") for c in desk_chunks]
        paper_changes = sum(
            len(c.get("cameraReview", {}).get("paper", {}).get("changes", []))
            for c in desk_chunks
        )
        overall_desk = "review" if "review" in desk_statuses else ("clear" if all(s == "clear" for s in desk_statuses) else str(desk_statuses))

        failures: list[str] = []
        recovered = transport_stats[idx]["recovered_uploads"]
        if recovered != (3 if "wifi_drop_window" in spec else 0):
            failures.append("unexpected_recovery_count")
        status, journal = core.request(f"/api/video/{sid}/timeline/questions", token=fixture.teacher)
        expected_event = dict(question=1, time=chunk_seconds, activity="answer")
        if status != 200 or journal.get("events") != [expected_event]:
            failures.append("missing_or_duplicate_journal_event")
        for stream in ("camera", "desk", "screen"):
            status, chunks = core.request(f"/api/video/{sid}/chunks?stream={stream}", token=fixture.teacher)
            if status != 200 or len(chunks) != 2:
                failures.append(f"incomplete_{stream}")
                continue
            for number, chunk in enumerate(chunks, 1):
                status, content = core.request(chunk["url"], token=fixture.teacher)
                if status != 200 or content != prepared_mp4[idx, stream, number]:
                    failures.append(f"mismatched_{stream}_{number}")
        if sess.get("savedAnswers") != expected_answers[idx]:
            failures.append("saved_answers_mismatch")
        if sess.get("evidenceStatus") != "Delivered":
            failures.append(f"evidenceStatus={sess.get('evidenceStatus')}")
        if spec["expect_zero_blocking"] and blocking_types:
            failures.append(f"unexpected_blocking={blocking_types}")
        for req_b in spec["expect_blocking"]:
            if req_b not in emitted_types:
                failures.append(f"missing_alert={req_b} (got {emitted_types})")
        if overall_desk != spec["expect_desk_status"]:
            failures.append(f"desk_review={overall_desk} != {spec['expect_desk_status']}")
        if "expect_paper_changes_min" in spec and paper_changes < spec["expect_paper_changes_min"]:
            failures.append(f"paper_changes={paper_changes} < {spec['expect_paper_changes_min']}")
        if "expect_paper_changes_max" in spec and paper_changes > spec["expect_paper_changes_max"]:
            failures.append(f"paper_changes={paper_changes} > {spec['expect_paper_changes_max']}")

        for vtype, onset in spec.get("truth_onsets", {}).items():
            matching = [v for v in violations if v["violationType"] == vtype]
            seek_total += 1
            if matching:
                earliest = min(float(v["relativeTimestampSeconds"]) for v in matching)
                if onset - 2.0 <= earliest <= onset + 8.0:
                    seek_hits += 1

        student_reports.append({
            "student": spec["name"],
            "role": spec["role"],
            "camera_rig": f"FOV {spec['rig'].fov_deg}°, pitch {spec['rig'].pitch_deg:+}°, yaw {spec['rig'].yaw_deg:+}°",
            "session_id": sid,
            "recovered_uploads": recovered,
            "frames_analyzed": transport_stats[idx]["frames_sent"],
            "frames_throttled_429": transport_stats[idx]["frames_429"],
            "answers_preserved": sess.get("savedAnswers") == expected_answers[idx],
            "evidence_status": sess.get("evidenceStatus"),
            "blocking_alerts": blocking_types,
            "contextual_alerts": contextual_types,
            "cards_total": len(violations),
            "desk_review_status": overall_desk,
            "desk_paper_changes": paper_changes,
            "camera_chunks_reviewed": len([c for c in cam_chunks if c.get("cameraReview", {}).get("status") in ("clear", "review")]),
            "passed": len(failures) == 0,
            "failures": failures,
        })

    honest_rows = [r for r in student_reports if r["role"] == "honest"]
    honest_clean = sum(1 for r in honest_rows if not r["blocking_alerts"])

    return {
        "students_total": count,
        "students_passed": sum(1 for r in student_reports if r["passed"]),
        "exam_duration_sec": exam_seconds,
        "wall_clock_sec": cohort_wall_sec,
        "lost_confirmed_answers": lost_confirmed_answers,
        "honest_clean_pass_rate": round(honest_clean / max(1, len(honest_rows)), 3),
        "event_timestamp_hit_rate": round(seek_hits / seek_total, 3) if seek_total else None,
        "latencies_ms": {
            "frame_analyze": {"count": len(frame_latencies_ms), "p50": _pct_ms(frame_latencies_ms, 0.50), "p95": _pct_ms(frame_latencies_ms, 0.95)},
            "audio_analyze": {"count": len(audio_latencies_ms), "p50": _pct_ms(audio_latencies_ms, 0.50), "p95": _pct_ms(audio_latencies_ms, 0.95)},
            "answer_save": {"count": len(save_latencies_ms), "p50": _pct_ms(save_latencies_ms, 0.50), "p95": _pct_ms(save_latencies_ms, 0.95)},
            "chunk_upload": {"count": len(upload_latencies_ms), "p50": _pct_ms(upload_latencies_ms, 0.50), "p95": _pct_ms(upload_latencies_ms, 0.95)},
        },
        "memory_mib": {"before": rss_before, "after": rss_after},
        "students": student_reports,
    }


def render_autonomous_trial_markdown(checkpoint: dict) -> str:
    lines = [
        "# Autonomous Real-Media, 3D Camera-Geometry & Docker Cohort Trial Report",
        "",
        "> **Evidence Scope (`Automated real-media & optical-geometry benchmark`):** Generated and executed with zero human webcam volunteers. "
        "Combines open-licensed real human videos (`CC-BY-4.0`), 3D pinhole camera homography (`H = K_rig * R * K_ref^-1`), "
        "radial lens distortion, optically tracked eyeglasses, photorealistic A4 desk clips, and live Production Docker containers "
        "(`Core` + `Inference` + `PostgreSQL` + `RECORDING_REVIEW`). Does not substitute for a live university classroom field study.",
        "",
    ]

    sweep = checkpoint.get("optics_sweep")
    if sweep:
        lines.extend([
            "## 1. 3D Pinhole Camera-Geometry & Eyeglass Glare Matrix (Live Neural Weights)",
            "",
            "| Camera Rig | FOV / Pitch / Yaw / Roll | Glasses | MediaPipe Face Rate | Haar Crop Rate | Facenet512 Match (on Crop) | Mean Cosine Dist (`< 0.40`) |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ])
        for r in sweep["camera_geometry_matrix"]:
            geom = f"`{r['fov_deg']}°` / `{r['pitch_deg']:+}°` / `{r['yaw_deg']:+}°` / `{r['roll_deg']:+}°`"
            lines.append(
                f"| `{r['rig']}` | {geom} | `{'yes' if r['glasses'] else 'no'}` | "
                f"`{r['mediapipe_face_rate']:.2f}` | `{r['opencv_crop_rate']:.2f}` | "
                f"`{r['facenet_match_given_crop']:.2f}` | `{r['mean_cosine_distance']}` |"
            )

        lines.extend([
            "",
            "## 2. Composited phone size and edge clipping (`YOLOv8n`)",
            "",
            "| Scale Factor | Phone Height (`px` / `% frame H`) | Frame Zone | Detected (`of 4`) | Recall | Mean Confidence |",
            "| --- | --- | --- | --- | --- | --- |",
        ])
        for p in sweep["phone_scale_boundary_matrix"]:
            lines.append(
                f"| `{p['scale']:.2f}` | `{p['phone_height_px']} px` (`{p['frame_height_pct']}%`) | `{p['zone']}` | "
                f"`{p['detected']}/{p['samples']}` | `{p['recall']:.2f}` | `{p['mean_confidence']}` |"
            )
        lines.append("")

    cohort = checkpoint.get("docker_cohort")
    if cohort:
        lat = cohort["latencies_ms"]
        mem = cohort["memory_mib"]
        lines.extend([
            "## 3. End-to-End 6-Student Production Docker Cohort (`Core + Inference + PostgreSQL`)",
            "",
            f"- **Cohort outcome:** **`{cohort['students_passed']}/{cohort['students_total']}`** virtual students matched all assertions (`wall_clock = {cohort['wall_clock_sec']} s`)",
            "The fixture issues admission after a reference challenge. These are HTTP clients with scripted media.",
            "The examiner snapshot is checked before submission. Journal rows and all three video streams are checked after submission.",
            f"- **Deferred clips delivered:** {sum(s['recovered_uploads'] for s in cohort['students'])}",
            f"- **Lost confirmed answers:** **`{cohort['lost_confirmed_answers']}`** (including mid-exam Wi-Fi drop & recovery)",
            f"- **Honest messy student clean-pass rate:** **`{cohort['honest_clean_pass_rate'] * 100:.1f}%`** (`0` blocking alerts on pen-drop, cough, glasses, tilted laptop, side monitor, paper writing, and hand shadow)",
            f"- **Event timestamp hit-rate (`[-2s, +8s]`):** **`{cohort['event_timestamp_hit_rate']}`**",
            f"- **HTTP latencies (`p50 / p95`):** frame `{lat['frame_analyze']['p50']} / {lat['frame_analyze']['p95']} ms` · "
            f"audio `{lat['audio_analyze']['p50']} / {lat['audio_analyze']['p95']} ms` · "
            f"answer save `{lat['answer_save']['p50']} / {lat['answer_save']['p95']} ms` · "
            f"MP4 chunk upload `{lat['chunk_upload']['p50']} / {lat['chunk_upload']['p95']} ms`",
            f"- **Sampled process RSS:** `Inference` peak `{mem['after']['ai_peak_mib']} MiB` (after `{mem['after']['ai_mib']} MiB`) · `Core API` peak `{mem['after']['api_peak_mib']} MiB` (after `{mem['after']['api_mib']} MiB`)",
            "",
            "| Virtual Student | Role | Camera Geometry | Answers Saved | Blocking Alerts | Context Notices | 2nd Desk Camera (`Paper Δ`) | Result |",
            "| --- | --- | --- | --- | --- | --- | --- | --- |",
        ])
        for s in cohort["students"]:
            blk = ", ".join(s["blocking_alerts"]) or "none"
            ctx = ", ".join(s["contextual_alerts"]) or "none"
            st = "PASS" if s["passed"] else f"FAIL ({'; '.join(s['failures'])})"
            lines.append(
                f"| `{s['student']}` | `{s['role']}` | {s['camera_rig']} | `{'OK' if s['answers_preserved'] else 'LOST'}` | "
                f"`{blk}` | `{ctx}` | `{s['desk_review_status']}` (`Δ={s['desk_paper_changes']}`) | **{st}** |"
            )
        lines.append("")

    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("optics-sweep", "docker-cohort", "all"), default="all")
    parser.add_argument("--resume", action="store_true", help="Skip stages already recorded in checkpoint.json")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--exam-seconds", type=int, default=44)
    args = parser.parse_args()

    cp = _load_checkpoint(args.output_dir) if args.resume else {
        "schema_version": "2026-12-autonomous-trial-v1",
        "completed_stages": [],
    }

    # A cached report from an earlier script must not count as a fresh recovery check.
    fingerprint = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if cp.get("runner_sha256") != fingerprint:
        cp = {"schema_version": "2026-12-autonomous-trial-v2", "completed_stages": [],
              "runner_sha256": fingerprint}

    if args.stage in ("optics-sweep", "all"):
        if not (args.resume and "optics-sweep" in cp.get("completed_stages", [])):
            cp["optics_sweep"] = run_optics_and_scale_sweep()
            if "optics-sweep" not in cp["completed_stages"]:
                cp["completed_stages"].append("optics-sweep")
            _save_checkpoint(args.output_dir, cp)
        s_rows = cp["optics_sweep"]["camera_geometry_matrix"]
        print(f"[OpticsSweep] evaluated {len(s_rows)} 3D camera rigs & {len(cp['optics_sweep']['phone_scale_boundary_matrix'])} phone-scale points")

    if args.stage in ("docker-cohort", "all"):
        previous = cp.get("docker_cohort", {})
        if not (args.resume and "docker-cohort" in cp.get("completed_stages", [])
                and previous.get("exam_duration_sec") == args.exam_seconds
                and previous.get("students_passed") == len(previous.get("students", [])) == 6):
            cp["docker_cohort"] = run_docker_cohort_trial(exam_seconds=args.exam_seconds)
            if "docker-cohort" not in cp["completed_stages"]:
                cp["completed_stages"].append("docker-cohort")
            _save_checkpoint(args.output_dir, cp)
        dc = cp["docker_cohort"]
        print(
            f"[DockerCohort] passed={dc['students_passed']}/{dc['students_total']} "
            f"lost_answers={dc['lost_confirmed_answers']} wall={dc['wall_clock_sec']}s"
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "autonomous_trial_report.json").write_text(
        json.dumps(cp, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (args.output_dir / "autonomous_trial_report.md").write_text(
        render_autonomous_trial_markdown(cp), encoding="utf-8"
    )

    if "docker_cohort" in cp and cp["docker_cohort"]["students_passed"] != cp["docker_cohort"]["students_total"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
