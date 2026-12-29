"""One lazily loaded detector per background lane. No coordinates leave this process."""
from functools import lru_cache
import logging

import cv2
import numpy as np

from download_motion_models import ROOT, verified


class Shoulders:
    def __init__(self, graph):
        import mediapipe as mp
        from mediapipe.tasks import python
        from mediapipe.tasks.python import vision

        self.mp = mp
        options = vision.PoseLandmarkerOptions(
            base_options=python.BaseOptions(model_asset_buffer=graph),
            min_pose_detection_confidence=.65)
        self.model = vision.PoseLandmarker.create_from_options(options)

    def __call__(self, image, face_box):
        h, w = image.shape[:2]
        scale = min(1., 384 / max(h, w))
        if scale < 1:
            image = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        poses = self.model.detect(self.mp.Image(image_format=self.mp.ImageFormat.SRGB, data=rgb))
        if not poses.pose_landmarks:
            return None
        body = poses.pose_landmarks[0]
        nose, left, right = body[0], body[11], body[12]
        if any(p.visibility < .8 or p.presence < .8 or not (.02 < p.x < .98 and .02 < p.y < .98)
               for p in (nose, left, right)):
            return None
        x1, y1, x2, y2 = face_box
        if not (x1 < nose.x < x2 and y1 < nose.y < y2 and min(left.y, right.y) > nose.y):
            return None
        if abs(left.x - right.x) < .16:
            return None
        return np.array([[p.x, p.y] for p in (left, right)])


class Palms:
    def __init__(self, graph):
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = opts.inter_op_num_threads = 1
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        self.model = ort.InferenceSession(graph, opts, providers=["CPUExecutionProvider"])
        # Same 192 px letterbox and anchor layout as Client/src/media/palm_detector.cpp.
        self.anchors = np.float32([((x+.5)*stride, (y+.5)*stride)
                                   for stride, count in ((8, 2), (16, 6))
                                   for y in range(192 // stride) for x in range(192 // stride)
                                   for _ in range(count)])

    def __call__(self, image, corners):
        h, w = image.shape[:2]
        scale = 192 / max(h, w)
        crop = cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        rows, cols = crop.shape[:2]
        x, y = (192-cols)//2, (192-rows)//2
        tensor = np.zeros((1, 192, 192, 3), np.float32)
        tensor[0, y:y+rows, x:x+cols] = crop[:, :, ::-1] / np.float32(255)
        boxes, scores = self.model.run(["Identity", "Identity_1"], {"input_1": tensor})
        scores = scores.ravel()
        palms = []
        for idx in scores.argsort()[-12:][::-1]:
            if scores[idx] < 1.1:  # logit equivalent to ~75%
                break
            box = boxes[0, idx]
            center = self.anchors[idx] + box[:2]
            if min(box[2:4]) < 7 or not (x <= center[0] < x+cols and y <= center[1] < y+rows):
                continue
            point = (center - [x, y]) / scale
            # Allow a palm beside the sheet when the pen tip is on the page.
            if cv2.pointPolygonTest(corners, tuple(point), True) < -.12 * min(h, w):
                continue
            xy = point / [w, h]
            if all(np.linalg.norm(xy - p) > .13 for p in palms):
                palms.append(xy)
            if len(palms) == 2:
                break
        return palms


@lru_cache(maxsize=2)
def detector(desk):
    name = "palm.onnx" if desk else "pose.task"
    try:
        return (Palms if desk else Shoulders)(verified(name, (ROOT / name).read_bytes()))
    except Exception:
        logging.exception("Optional paired review unavailable for %s", name)
        return None
