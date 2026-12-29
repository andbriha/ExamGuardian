"""Reproducible paired-motion controls. No camera access or student recordings."""
import argparse
import hashlib
import os
from pathlib import Path
import threading
import time
import urllib.request

import cv2
import numpy as np

from ..runtime import INFERENCE_DIR, REPO_ROOT, inspect_clip
from core.motion_models import detector
from core.paired_motion import MotionSamples
from core.paper_review import PaperReview

HAND_URL = "https://storage.googleapis.com/mediapipe-assets/right_hands.jpg"
HAND_DIGEST = "4b5134daa4cb60465535239535f9f74c2842aba3aa5fd30bf04ef5678f93d87f"


def hand_control(path):
    if path:
        data = path.read_bytes()
    else:
        with urllib.request.urlopen(HAND_URL, timeout=30) as response:
            data = response.read(1_000_000)
    if hashlib.sha256(data).hexdigest() != HAND_DIGEST:
        raise ValueError("Unexpected hand fixture")
    photo = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    patch = cv2.resize(photo, (320,170))
    for shift, expected in ((0, []), (35, [3])):
        motion, paper = MotionSamples(True), PaperReview()
        for second in range(7):
            img = np.full((540,720,3), 65, np.uint8)
            img[25:515,200:505] = 230
            if second in (2,3):
                left = 300 + (second-2)*shift
                img[140:310,left:left+320] = patch
            if second >= 4:
                cv2.putText(img, "x = 3", (240,180), cv2.FONT_HERSHEY_SIMPLEX, 1, (40,)*3, 2)
            paper.observe(img, second)
            motion.observe(img, second, None, paper, False)
        print("Composite shift", shift, motion.times, paper.report())
        if motion.times.get("handMoved", []) != expected or paper.changes != [{"before":1, "after":4}]:
            raise AssertionError("Incorrect composite context")


def review_controls():
    from models.liveness_analyzer import LivenessAnalyzer
    from models.object_detector import ObjectDetector

    root = REPO_ROOT / ".cache/ai_realism/real_mini_dataset"
    os.chdir(INFERENCE_DIR)
    desk = ObjectDetector()
    desk.detect(np.zeros((320,480,3),np.uint8))
    desk.optimize_cpu(2)
    names = ["face_honest_p01", "face_head_turn_p01", "face_looking_down_p01",
             "desk_paper_writing", "desk_paper_shadow", "desk_paper_clean", "desk_paper_phone"]

    def run(name, paired):
        path = root / f"real_{name}.mp4"
        video = cv2.VideoCapture(str(path))
        try:
            if not video.isOpened():
                raise FileNotFoundError(path)
            seconds = video.get(cv2.CAP_PROP_FRAME_COUNT) / video.get(cv2.CAP_PROP_FPS)
        finally:
            video.release()
        start = time.perf_counter()
        result = inspect_clip(path, seconds, face, threading.Event(),
                              desk_detector=desk if name.startswith("desk") else None, paired=paired)
        return (time.perf_counter()-start)*1000/result["samples"], result

    def rss():
        status = Path("/proc/self/status")
        if status.exists():
            return int(status.read_text().split("VmRSS:")[1].split()[0])
        return 0

    with LivenessAnalyzer() as face:
        baseline = {name:run(name, False)[1] for name in names}
        memory = rss()
        for name in names:
            _, result = run(name, True)
            cues = result.pop("motion")
            print(name, cues, flush=True)
            if result != baseline[name]:
                raise AssertionError(f"Paired review changed the underlying result for {name}")
            if name in ("desk_paper_shadow","desk_paper_clean") and cues.get("handMoved"):
                raise AssertionError(name)
            if name == "face_honest_p01" and cues.get("headLowered"):
                raise AssertionError(name)
            if name == "face_looking_down_p01" and not cues.get("headLowered"):
                raise AssertionError(name)
        if memory:
            print("Process RSS change (KiB)", rss()-memory)
        for name in (names[0], names[3]):
            for paired in (False, True, True, False):
                print(name, "paired", paired, "ms/sample", round(run(name, paired)[0], 2), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hands", type=Path, help="Local copy of the MediaPipe right_hands.jpg asset")
    args = parser.parse_args()
    if args.hands:
        args.hands = args.hands.resolve()
    cv2.setNumThreads(1)
    review_controls()
    if detector(True) is None or detector(False) is None:
        raise RuntimeError("Install both motion models before running these checks")
    hand_control(args.hands)
