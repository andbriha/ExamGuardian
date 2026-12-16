"""Evaluate phone localization on a fixed COCO validation subset. See web-site/reference/desk-camera.md."""
import argparse
import hashlib
import json
import math
import random
import statistics
import time
from pathlib import Path
from zipfile import ZipFile

import cv2
import psutil
import torch
import ultralytics
from ultralytics import YOLO


def sample(archive):
    with ZipFile(archive) as labels:
        rows = {
            Path(key).stem: [
                list(map(float, line.split()[1:]))
                for line in labels.read(key).splitlines() if line.startswith(b"67 ")
            ]
            for key in labels.namelist()
            if "labels/val2017/" in key and key.endswith(".txt")
        }
    positives = sorted(k for k in rows if rows[k])
    negatives = random.Random(42).sample(sorted(k for k in rows if not rows[k]), 100)
    if len(positives) != 214:
        raise ValueError("Expected 214 phone-positive COCO validation images")
    return {k: rows[k] for k in positives + negatives}


def overlap(prediction, label):
    left, top, right, bottom = prediction
    x, y, w, h = label
    width = max(0, min(right, x + w / 2) - max(left, x - w / 2))
    height = max(0, min(bottom, y + h / 2) - max(top, y - h / 2))
    intersection = width * height
    return intersection / ((right - left) * (bottom - top) + w * h - intersection)


def evaluate(args, rows):
    torch.set_num_threads(4)
    model = YOLO(str(args.weights.resolve(strict=True)))
    if model.names.get(67) != "cell phone":
        raise ValueError("Expected COCO class 67 to be cell phone")
    process = psutil.Process()
    elapsed = []
    memory = []
    counts = {key: [0, 0] for key in ("small", "medium", "large", "negative")}
    for key, truth in rows.items():
        image = cv2.imread(str(args.images / (key + ".jpg")))
        if image is None:
            raise ValueError(f"Cannot decode {key}.jpg")
        if not elapsed:
            for _ in range(3):
                model(image, device="cpu", imgsz=args.size, verbose=False)
        start = time.perf_counter()
        boxes = model(image, device="cpu", imgsz=args.size, verbose=False)[0].boxes
        phones = boxes.xyxyn[(boxes.cls == 67) & (boxes.conf >= 0.5)].tolist()
        elapsed.append(1000 * (time.perf_counter() - start))
        memory.append(process.memory_info().rss)
        if truth:
            area = max(w * h for _, _, w, h in truth)
            group = "small" if area < .01 else "medium" if area < .05 else "large"
            detected = any(overlap(p, t) >= .5 for p in phones for t in truth)
        else:
            group = "negative"
            detected = bool(phones)
        counts[group][0] += int(detected)
        counts[group][1] += 1
    return dict(weights=args.weights.name, sha256=hashlib.sha256(args.weights.read_bytes()).hexdigest(),
                size=args.size, counts=counts, median_ms=round(statistics.median(elapsed), 1),
                p95_ms=round(sorted(elapsed)[math.ceil(.95 * len(elapsed)) - 1], 1), max_sampled_rss_mib=round(max(memory) / 2**20),
                torch=torch.__version__, ultralytics=ultralytics.__version__)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--labels", type=Path, required=True)
    parser.add_argument("--images", type=Path, required=True)
    parser.add_argument("--weights", type=Path)
    parser.add_argument("--size", type=int, default=640)
    args = parser.parse_args()
    rows = sample(args.labels)
    if args.weights:
        print(json.dumps(evaluate(args, rows)))
    else:
        for key in rows:
            print(key + ".jpg")
