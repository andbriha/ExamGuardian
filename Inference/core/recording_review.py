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


def inspect_clip(path, duration, analyzer, stopped, live_busy=None, desk_detector=None):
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
            # Reuse the live models. Yield at sample boundaries while live work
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


def process_job(job, recordings, analyzer, stopped, live_busy=None, detector=None):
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
        result = inspect_clip(path, duration, analyzer, stopped, live_busy, detector if desk else None)
        if result is None:
            return
    except (ValueError, cv2.error, RuntimeError):
        log.exception("Camera review failed for %s", job.name)
        result = {"status": "unavailable", "samples": 0, "intervals": []}
    temporary = job.with_suffix(".tmp")
    temporary.write_text(json.dumps(result))
    temporary.replace(job.with_suffix(".json"))
    job.unlink(missing_ok=True)


def _pending_jobs(queue: Path):
    return sorted(queue.glob("*.pending"), key=lambda p: (0 if "-desk-" in p.name else 1, p.stat().st_mtime))


def review_loop(analyzer, stopped, live_busy, detector):
    recordings = Path(os.environ["RECORDING_REVIEW_PATH"])
    queue = Path(os.environ["INFERENCE_IMAGES_PATH"]) / "recording-review"
    while not stopped.is_set():
        try:
            for job in _pending_jobs(queue):
                if stopped.is_set():
                    return
                try:
                    process_job(job, recordings, analyzer, stopped, live_busy, detector)
                except Exception:
                    log.exception("Will retry recording review for %s", job.name)
        except Exception:
            log.exception("Recording review worker will retry")
        stopped.wait(2)


async def run_reviews(analyzer, live_busy, detector):
    if not os.getenv("RECORDING_REVIEW_PATH"):
        return
    stopped = threading.Event()
    worker = asyncio.create_task(asyncio.to_thread(review_loop, analyzer, stopped, live_busy, detector))
    try:
        await asyncio.shield(worker)
    finally:
        stopped.set()
        await worker
