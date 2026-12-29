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
from core.recording_quality import RecordingQuality
from core.paired_motion import MotionSamples

log = logging.getLogger(__name__)


def _phone_reason(image, objects):
    # A cropped pen or wristwatch may resemble part of a phone. A nearly
    # square box near a border is also compatible with a foreshortened phone.
    height, width = image.shape[:2]
    candidate = None
    for obj in objects:
        if obj["type"] not in ("cell phone", "cell_phone"):
            continue
        box = obj.get("bbox")
        if not box or obj.get("confidence", 1) >= .75:
            return "cell_phone"
        x1, y1, x2, y2 = box
        margin = min(x1 / width, y1 / height, (width - x2) / width, (height - y2) / height)
        w, h = x2 - x1, y2 - y1
        clipped = min(x1, y1, width - x2, height - y2) <= 1
        if not clipped and not (margin <= .02 and max(w, h) <= 1.4 * min(w, h)):
            return "cell_phone"
        candidate = "edge_candidate"
    return candidate


def _append_interval(intervals, second, reason):
    last = intervals[-1] if intervals and intervals[-1]["end"] == second else None
    if last and last["reason"] == reason:
        last["end"] = second + 1
    else:
        intervals.append({"start": second, "end": second + 1, "reason": reason})


def sample_reason(image, analyzer, desk_detector, face=None):
    if desk_detector is not None:
        return _phone_reason(image, desk_detector.detect(image)["violations"])
    result = face if face is not None else analyzer.analyze_continuous(image)
    reason = result.get("quality_reason")
    if reason in ("no_face", "multiple_faces"):
        return reason
    return "unclear" if reason or not result.get("has_face") else None


def inspect_clip(path, duration, analyzer, stopped, review_delay_ms=None, desk_detector=None, *, paired=False):
    video = cv2.VideoCapture(str(path), cv2.CAP_FFMPEG, [cv2.CAP_PROP_N_THREADS, 1])
    intervals = []
    samples = 0
    last_sec = -1
    next_sec = 0
    first_pos_ms = None
    use_pos_msec = False
    target_seconds = math.ceil(duration)
    paper = PaperReview() if desk_detector is not None else None
    quality = RecordingQuality(desk_detector is not None)
    motion = MotionSamples(desk_detector is not None) if paired else None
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
            face = analyzer.analyze_continuous(image) if desk_detector is None else None
            reason = sample_reason(image, analyzer, desk_detector, face)
            quality.observe(image, sample_sec)
            if paper is not None:
                try:
                    paper.observe(image, sample_sec)
                except Exception:
                    # An optional page estimate must never suppress phone evidence.
                    log.exception("Paper analysis unavailable for this clip")
                    paper = None
            if motion is not None:
                motion.observe(image, sample_sec, face, paper, busy=delay >= 600)
            if reason:
                _append_interval(intervals, sample_sec, reason)
            samples += 1
            last_sec = sample_sec
            next_sec = sample_sec + 1
        if not samples or max(samples, last_sec + 1) < math.floor(duration):
            raise ValueError("Incomplete camera recording")
        # Keep repeated ambiguous objects available for manual inspection.
        # Repetition alone cannot identify what the object is.
        intervals = [row for row in intervals
                     if row["reason"] != "edge_candidate" or row["end"] - row["start"] >= 2]
        intervals.extend(quality.intervals)
        intervals.sort(key=lambda item: item["start"])
        result = {"status": "review" if intervals else "clear", "samples": samples, "intervals": intervals}
        if motion is not None:
            result["motion"] = motion.times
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
        payload = json.loads(job.read_text())
        paired = isinstance(payload, dict) and payload.get("paired") is True
        duration = payload.get("duration") if isinstance(payload, dict) else payload
        if type(duration) not in (int, float):
            raise ValueError("Invalid review job")
        if not 0 < duration <= 180:
            raise ValueError("Invalid duration")
        result = inspect_clip(path, duration, analyzer, stopped, review_delay_ms, detector if desk else None,
                              paired=paired)
        if result is None:
            return
    except (ValueError, TypeError, OverflowError, cv2.error, RuntimeError):
        log.exception("Camera review failed for %s", job.name)
        result = {"status": "unavailable", "samples": 0, "intervals": []}
    temporary = job.with_suffix(".tmp")
    temporary.write_text(json.dumps(result))
    temporary.replace(job.with_suffix(".json"))
    job.unlink(missing_ok=True)


def _pending_jobs(queue: Path, desk: bool):
    by_session: dict[str, list[tuple[int, Path]]] = {}
    for path in queue.glob("*.pending"):
        if ("-desk-" in path.name) != desk:
            continue
        try:
            mtime_ns = path.stat().st_mtime_ns
        except FileNotFoundError:
            continue
        session_key = path.stem.split("-desk-", 1)[0] if desk else path.stem.split("-", 1)[0]
        by_session.setdefault(session_key, []).append((mtime_ns, path))
    ranked = []
    for items in by_session.values():
        for rank, (mtime_ns, path) in enumerate(sorted(items)):
            ranked.append((rank, mtime_ns, path))
    return [path for _, _, path in sorted(ranked)]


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
