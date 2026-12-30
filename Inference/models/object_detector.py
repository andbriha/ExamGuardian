# models/object_detector.py
from ultralytics import YOLO
import cv2
import numpy as np
import logging
from pathlib import Path
import threading
import os

logger = logging.getLogger(__name__)

# COCO класи які нас цікавлять
OBSERVED_CLASSES = {
    67: "cell phone",
    0:  "person",      # друга особа в кадрі
    76: "book",
    73: "laptop",
}

class ObjectDetector:

    MODEL_NAME = str(Path(__file__).resolve().parents[1] / "yolov8n.pt")  # nano — найшвидша версія

    def __init__(self, confidence: float = 0.50):
        self.confidence = confidence
        self._prediction_lock = threading.Lock()
        self.device = os.getenv("YOLO_DEVICE", "auto")
        if self.device not in ("auto", "cpu", "cuda:0"):
            raise ValueError("YOLO_DEVICE must be auto, cpu or cuda:0")
        if self.device == "cuda:0":
            import torch
            if not torch.cuda.is_available():
                raise RuntimeError("YOLO_DEVICE=cuda:0 requires a CUDA build and a visible NVIDIA GPU")
        self._model = YOLO(self.MODEL_NAME)  # завантажить автоматично
        logger.info("[ObjectDetector] YOLOv8n loaded.")

    @property
    def on_cpu(self):
        return self._model.predictor.device.type == "cpu"

    def optimize_cpu(self, threads):
        import torch
        torch.set_num_threads(threads)
        cv2.setNumThreads(1)
        if self.on_cpu:
            self._model.model.to(memory_format=torch.channels_last)

    def detect(self, image_bytes: bytes | np.ndarray) -> dict:
        img = image_bytes if isinstance(image_bytes, np.ndarray) else cv2.imdecode(
            np.frombuffer(image_bytes, np.uint8), cv2.IMREAD_COLOR)
        if img is None:
            return {"violations": [], "person_count": 0}

        options = {} if self.device == "auto" else {"device": self.device}
        # The live pipeline and the recording worker share a single YOLO predictor.
        with self._prediction_lock:
            results = self._model(img, verbose=False, **options)[0]
        if self.device == "cuda:0" and not results.boxes.data.is_cuda:
            raise RuntimeError("YOLO returned CPU predictions while CUDA was required")
        
        violations   = []
        person_count = 0

        for box in results.boxes:
            cls_id     = int(box.cls[0])
            conf       = float(box.conf[0])
            
            if conf < self.confidence:
                continue
            
            if cls_id == 0:  # person
                person_count += 1
                continue
            
            if cls_id in OBSERVED_CLASSES:
                violations.append({
                    "type":       OBSERVED_CLASSES[cls_id],
                    "confidence": round(conf, 4),
                    "bbox": [round(float(v), 1) for v in box.xyxy[0]],
                })

        # якщо в кадрі більше однієї особи — підказка
        if person_count > 1:
            violations.append({
                "type":       "extra_person",
                "confidence": 1.0,
            })

        return {
            "violations":   violations,
            "person_count": person_count,
        }
