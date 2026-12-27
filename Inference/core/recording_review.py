"""Independent FIFO workers for face and desk recordings."""
import asyncio
from multiprocessing import get_context
import json
import logging
import math
import os
from pathlib import Path
import re
import threading

import cv2

from core.paper_review import PaperReview

log = logging.getLogger(__name__)


def sample_reason(image, analyzer, desk_detector):
    if desk_detector is not None:
        objects = desk_detector.detect(image)["violations"]
        return "cell_phone" if any(obj["type"] in ("cell phone", "cell_phone") for obj in objects) else None
    result = analyzer.analyze_continuous(image)
    reason = result.get("quality_reason")
    if reason in ("no_face", "multiple_faces"):
        return reason
    return "unclear" if reason or not result.get("has_face") else None


def inspect_clip(path, duration, analyzer, stopped, review_delay_ms=None, desk_detector=None):
    video = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    intervals = []
    samples = 0
    last_sec = -1
    next_sec = 0
    first_pos_ms = None
    use_pos_msec = False
    target_seconds = math.ceil(duration)
    paper = PaperReview() if desk_detector is not None else None
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        if not video.isOpened() or not math.isfinite(fps) or not 0 < fps <= 120:
            raise ValueError("Unreadable camera recording")
        # Decode sequentially. Retain only the current sample and compact intervals.
        frame_limit = max(math.ceil(fps * duration * 3) + 10, target_seconds * 120)
        cfr_limit = math.ceil(fps * duration)
        for frame in range(frame_limit):
            if stopped.is_set():
                return None
            if not use_pos_msec and frame >= cfr_limit:
                break
            if next_sec >= target_seconds:
                break
            if not video.grab():
                break
            pos_ms = video.get(cv2.CAP_PROP_POS_MSEC)
            pos_valid = isinstance(pos_ms, (int, float)) and math.isfinite(pos_ms) and pos_ms >= 0
            if frame == 0:
                first_pos_ms = pos_ms if pos_valid else None
                sample_sec = 0
            elif pos_valid and first_pos_ms is not None and pos_ms > first_pos_ms + 1.0:
                use_pos_msec = True
                elapsed_sec = (pos_ms - first_pos_ms) / 1000.0
                if elapsed_sec < next_sec - 1e-3:
                    continue
                sample_sec = max(next_sec, int(round(elapsed_sec)))
            else:
                if use_pos_msec:
                    continue
                if frame < round(samples * fps):
                    continue
                sample_sec = samples
            # Throttle decoding and model calls together. Resume at the same
            # sample, even when the live queue stays saturated for minutes.
            delay = review_delay_ms() if review_delay_ms else 0
            if delay and stopped.wait(delay / 1000):
                return None
            ok, image = video.retrieve()
            if not ok:
                raise ValueError("Frame unavailable")
            reason = sample_reason(image, analyzer, desk_detector)
            if paper is not None:
                try:
                    paper.observe(image, sample_sec)
                except Exception:
                    # An optional page estimate must never suppress phone evidence.
                    log.exception("Paper analysis unavailable for this clip")
                    paper = None
            if reason:
                if intervals and intervals[-1]["reason"] == reason and intervals[-1]["end"] == sample_sec:
                    intervals[-1]["end"] = sample_sec + 1
                else:
                    intervals.append({"start": sample_sec, "end": sample_sec + 1, "reason": reason})
            samples += 1
            last_sec = sample_sec
            next_sec = sample_sec + 1
        if not samples or max(samples, last_sec + 1) < math.floor(duration):
            raise ValueError("Incomplete camera recording")
        result = {"status": "review" if intervals else "clear", "samples": samples, "intervals": intervals}
        if paper is not None:
            result["paper"] = paper.report()
        return result
    finally:
        video.release()


def process_job(job, recordings, analyzer, stopped, review_delay_ms=None, detector=None):
    match = re.fullmatch(r"([1-9]\d*)-(desk-)?([1-9]\d*)\.pending", job.name)
    if not match:
        return
    session, desk, index = match.groups()
    folder = recordings / session
    path = (folder / "desk" if desk else folder) / f"chunk_{int(index):06d}.mp4"
    try:
        if desk and detector is None:
            raise RuntimeError("Desk detector unavailable")
        duration = float(job.read_text())
        if not 0 < duration <= 180:
            raise ValueError("Invalid duration")
        result = inspect_clip(path, duration, analyzer, stopped, review_delay_ms, detector if desk else None)
        if result is None:
            return
    except (ValueError, cv2.error, RuntimeError):
        log.exception("Camera review failed for %s", job.name)
        result = {"status": "unavailable", "samples": 0, "intervals": []}
    temporary = job.with_suffix(".tmp")
    temporary.write_text(json.dumps(result))
    temporary.replace(job.with_suffix(".json"))
    job.unlink(missing_ok=True)


def _pending_jobs(queue: Path, desk: bool):
    jobs = []
    for path in queue.glob("*.pending"):
        if ("-desk-" in path.name) != desk:
            continue
        try:
            jobs.append((path.stat().st_mtime_ns, path))
        except FileNotFoundError:
            continue
    return [path for _, path in sorted(jobs)]


def review_loop(analyzer, stopped, review_delay_ms, detector, desk):
    recordings = Path(os.environ["RECORDING_REVIEW_PATH"])
    queue = Path(os.environ["INFERENCE_IMAGES_PATH"]) / "recording-review"
    while not stopped.is_set():
        try:
            jobs = _pending_jobs(queue, desk)
            for job in jobs:
                if stopped.is_set():
                    return
                try:
                    process_job(job, recordings, analyzer, stopped, review_delay_ms, detector)
                except Exception:
                    log.exception("Will retry recording review for %s", job.name)
            if jobs:
                stopped.wait(.2)
                continue
        except Exception:
            log.exception("Recording review worker will retry")
        stopped.wait(1)


def _desk_worker(stopped, delay_ms, confidence, threads):
    # Decode inside the worker. Only the stop signal and pacing hint are shared.
    if hasattr(os, "nice"):
        os.nice(5)
    os.environ.setdefault("OMP_NUM_THREADS", str(threads))
    import numpy as np
    from models.object_detector import ObjectDetector

    detector = ObjectDetector(confidence=confidence)
    detector.detect(np.full((480, 640, 3), 127, np.uint8))
    detector.optimize_cpu(threads)
    review_loop(None, stopped, lambda: delay_ms.value, detector, desk=True)


async def _run_desk(stopped, review_delay_ms, detector):
    from core.config import settings

    if settings.inference_frame_workers > 1:
        context = get_context("spawn")
        halt = context.Event()
        delay_ms = context.RawValue("i", review_delay_ms())
        threads = int(os.environ.get("INFERENCE_CPU_THREADS") or 2)
        process = context.Process(target=_desk_worker, name="desk-review", daemon=True,
                                  args=(halt, delay_ms, detector.confidence, threads))
        try:
            process.start()
            try:
                while process.is_alive() and not stopped.is_set():
                    delay_ms.value = review_delay_ms()
                    await asyncio.sleep(.25)
            finally:
                halt.set()
                await asyncio.to_thread(process.join, 10)
                if process.is_alive():
                    process.terminate()
                    await asyncio.to_thread(process.join)
                process.close()
            if stopped.is_set():
                return
            log.error("Desk worker exited, continuing with the local detector")
        except OSError:
            log.exception("Desk process unavailable, using local detector")
    await asyncio.to_thread(review_loop, None, stopped, review_delay_ms, detector, True)


async def run_reviews(analyzer, review_delay_ms, detector):
    if not os.getenv("RECORDING_REVIEW_PATH"):
        return
    stopped = threading.Event()
    worker = asyncio.gather(asyncio.to_thread(review_loop, analyzer, stopped, review_delay_ms, None, False),
                            _run_desk(stopped, review_delay_ms, detector))
    try:
        await asyncio.shield(worker)
    finally:
        stopped.set()
        await worker
