"""Category D: Multi-student concurrent biometric load test using real/tagged faces and audio."""
from __future__ import annotations

import concurrent.futures
import math
import time
from typing import Callable

from ..composer import TimelineComposer
from ..runtime import REPLAY_START
from .structured_real import build_structured_scenarios


def _percentile(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, math.ceil(len(ordered) * fraction) - 1)
    return round(ordered[idx], 2)


def run_biometric_load_benchmark(
    composer: TimelineComposer,
    frame_runner: Callable[[int, dict, bytes, int, int, float], dict],
    students: int = 6,
    duration_sec: int = 20,
    seed: int = 2026,
) -> dict:
    """Drive `students` concurrent sessions with real face JPEGs so identity & landmark paths fire."""
    base_spec = build_structured_scenarios()[0]
    composed = composer.compose(base_spec, seed=seed)
    frames = [f for f in composed.frames if f.relative_ts < duration_sec]

    latencies_ms: list[float] = []
    identity_checks = 0
    processed_frames = 0
    errors = 0

    def student_worker(student_idx: int) -> tuple[list[float], int, int, int]:
        session_id = 90000 + student_idx
        session_policy = {
            "allowSpeech": False,
            "flagHeadMovement": True,
            "allowedObjects": [],
            "estimateGaze": False,
            "referenceId": f"bench_ref_{session_id}",
        }
        local_lat: list[float] = []
        local_id_checks = 0
        local_ok = 0
        local_err = 0
        for item in frames:
            t0 = time.perf_counter()
            try:
                res = frame_runner(
                    session_id,
                    session_policy,
                    item.jpeg_bytes,
                    item.relative_ts,
                    item.sample_interval,
                    REPLAY_START + float(item.relative_ts),
                )
                elapsed = (time.perf_counter() - t0) * 1000.0
                local_lat.append(elapsed)
                local_ok += 1
                if res.get("identity_checked"):
                    local_id_checks += 1
            except Exception:
                local_err += 1
        return local_lat, local_id_checks, local_ok, local_err

    wall_start = time.perf_counter()
    with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, min(students, 16))) as pool:
        futures = [pool.submit(student_worker, i) for i in range(students)]
        for fut in concurrent.futures.as_completed(futures):
            lat, id_c, ok_c, err_c = fut.result()
            latencies_ms.extend(lat)
            identity_checks += id_c
            processed_frames += ok_c
            errors += err_c
    wall_sec = time.perf_counter() - wall_start

    return {
        "students": students,
        "duration_sec_per_student": duration_sec,
        "scheduled_frames": students * len(frames),
        "processed_frames": processed_frames,
        "errors": errors,
        "identity_checks_executed": identity_checks,
        "wall_clock_seconds": round(wall_sec, 3),
        "effective_fps_throughput": round(processed_frames / max(wall_sec, 1e-6), 2),
        "frame_latency_ms": {
            "p50": _percentile(latencies_ms, 0.50),
            "p95": _percentile(latencies_ms, 0.95),
            "max": round(max(latencies_ms), 2) if latencies_ms else None,
        },
    }
