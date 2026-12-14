"""Process one recorded camera clip at a time, independently of live requests."""
import asyncio
import json
import logging
import math
import os
from pathlib import Path
import re
import threading

import cv2

log = logging.getLogger(__name__)


def inspect_clip(path, duration, analyzer, stopped, live_busy=None):
    video = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    intervals = []
    samples = 0
    try:
        fps = video.get(cv2.CAP_PROP_FPS)
        if not video.isOpened() or not math.isfinite(fps) or not 0 < fps <= 120:
            raise ValueError("Unreadable camera recording")
        # Decode sequentially. Retain only the current sample and compact intervals.
        for frame in range(math.ceil(fps * duration)):
            if stopped.is_set():
                return None
            if not video.grab():
                break
            if frame < round(samples * fps):
                continue
            # Share one face detector. Yield at sample boundaries while live work
            # queues up, but still make progress during a sustained busy exam.
            if live_busy:
                for _ in range(10):
                    if not live_busy():
                        break
                    if stopped.wait(.025):
                        return None
            ok, image = video.retrieve()
            if not ok:
                raise ValueError("Frame unavailable")
            result = analyzer.analyze_continuous(image)
            reason = result.get("quality_reason")
            if reason not in ("no_face", "multiple_faces"):
                reason = "unclear" if reason or not result.get("has_face") else None
            if reason:
                if intervals and intervals[-1]["reason"] == reason and intervals[-1]["end"] == samples:
                    intervals[-1]["end"] += 1
                else:
                    intervals.append({"start": samples, "end": samples + 1, "reason": reason})
            samples += 1
        if not samples or samples < math.floor(duration):
            raise ValueError("Incomplete camera recording")
        return {"status": "review" if intervals else "clear", "samples": samples, "intervals": intervals}
    finally:
        video.release()


def process_job(job, recordings, analyzer, stopped, live_busy=None):
    match = re.fullmatch(r"([1-9]\d*)-([1-9]\d*)\.pending", job.name)
    if not match:
        return
    session, index = match.groups()
    path = recordings / session / f"chunk_{int(index):06d}.mp4"
    try:
        duration = float(job.read_text())
        if not 0 < duration <= 180:
            raise ValueError("Invalid duration")
        result = inspect_clip(path, duration, analyzer, stopped, live_busy)
        if result is None:
            return
    except (ValueError, cv2.error, RuntimeError):
        log.exception("Camera review failed for %s", job.name)
        result = {"status": "unavailable", "samples": 0, "intervals": []}
    temporary = job.with_suffix(".tmp")
    temporary.write_text(json.dumps(result))
    temporary.replace(job.with_suffix(".json"))
    job.unlink(missing_ok=True)


def review_loop(analyzer, stopped, live_busy):
    recordings = Path(os.environ["RECORDING_REVIEW_PATH"])
    queue = Path(os.environ["INFERENCE_IMAGES_PATH"]) / "recording-review"
    while not stopped.is_set():
        try:
            for job in queue.glob("*.pending"):
                if stopped.is_set():
                    return
                try:
                    process_job(job, recordings, analyzer, stopped, live_busy)
                except Exception:
                    log.exception("Will retry recording review for %s", job.name)
        except Exception:
            log.exception("Recording review worker will retry")
        stopped.wait(2)


async def run_reviews(analyzer, live_busy):
    if not os.getenv("RECORDING_REVIEW_PATH"):
        return
    stopped = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(review_loop, analyzer, stopped, live_busy))
    try:
        await asyncio.shield(worker)
    finally:
        stopped.set()
        await worker
