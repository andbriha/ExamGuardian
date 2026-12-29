"""Replay two local streams concurrently. No webcam access, downloads or uploaded frames."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import threading

import cv2
import numpy as np

from ..runtime import INFERENCE_DIR, inspect_clip
from core.motion_models import detector


def duration(path):
    video = cv2.VideoCapture(str(path))
    try:
        if not video.isOpened() or video.get(cv2.CAP_PROP_FPS) <= 0:
            raise ValueError(f"Cannot open {path}")
        return video.get(cv2.CAP_PROP_FRAME_COUNT) / video.get(cv2.CAP_PROP_FPS)
    finally:
        video.release()


def replay(camera, desk, seconds, paired):
    from models.liveness_analyzer import LivenessAnalyzer
    from models.object_detector import ObjectDetector

    # Both lanes must be ready before decoding starts on short recordings.
    objects = ObjectDetector()
    objects.detect(np.zeros((320, 480, 3), np.uint8))
    objects.optimize_cpu(2)
    with LivenessAnalyzer() as face, ThreadPoolExecutor(2) as pool:
        stopped = threading.Event()
        front = pool.submit(inspect_clip, camera, seconds, face, stopped, paired=paired)
        sheet = pool.submit(inspect_clip, desk, seconds, None, stopped, desk_detector=objects, paired=paired)
        return [front.result(), sheet.result()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("camera", type=Path)
    parser.add_argument("desk", type=Path)
    parser.add_argument("--compare", action="store_true", help="Require identical base reviews with motion disabled")
    phones = parser.add_mutually_exclusive_group()
    phones.add_argument("--no-phone", action="store_true", help="Fail on a phone interval in a known negative")
    phones.add_argument("--expect-phone", action="store_true", help="Require a phone interval on the desk")
    parser.add_argument("--no-marks", action="store_true", help="Check a clear page without new marks")
    args = parser.parse_args()
    camera, desk = args.camera.resolve(), args.desk.resolve()
    seconds = min(duration(camera), duration(desk))
    if not 1 <= seconds <= 180:
        parser.error("Use aligned clips with 1 to 180 seconds in common, starting at the same instant")
    os.chdir(INFERENCE_DIR)
    cv2.setNumThreads(1)
    if detector(True) is None or detector(False) is None:
        raise RuntimeError("Install both motion models before testing paired review")
    results = replay(camera, desk, seconds, True)
    clips = [dict(metadata=dict(stream=stream, startOffsetSeconds=0, durationSeconds=seconds),
                  cameraReview=result) for stream, result in zip(("camera", "desk"), results)]
    print("pairedReplay", json.dumps(clips), flush=True)
    if args.compare:
        baseline = replay(camera, desk, seconds, False)
        for clip, original in zip(results, baseline):
            if {k: v for k, v in clip.items() if k != "motion"} != original:
                raise AssertionError("Motion context changed the base review")
    phone = any(row["reason"] == "cell_phone" for row in results[1]["intervals"])
    if args.no_phone and phone:
        raise AssertionError("Unexpected phone interval")
    if args.expect_phone and not phone:
        raise AssertionError("Missing phone interval")
    if args.no_marks:
        paper = results[1].get("paper")
        if not paper or not paper["comparisons"]:
            raise AssertionError("No usable page comparison for the negative control")
        if paper["changes"]:
            raise AssertionError("Unexpected paper change")


if __name__ == "__main__":
    main()
