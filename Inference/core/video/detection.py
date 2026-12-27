"""Isolate CPU-only YOLO replicas from the web server and each other."""
import logging
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context

_detector = None


def _initialize(confidence, threads):
    # Spawn imports only this module, never the API or TensorFlow models.
    global _detector
    import numpy as np
    from models.object_detector import ObjectDetector

    _detector = ObjectDetector(confidence=confidence)
    image = np.full((480, 640, 3), 127, np.uint8)
    _detector.detect(image)
    _detector.optimize_cpu(threads)
    _detector.detect(image)


def _detect(image):
    return _detector.detect(image)


class ParallelDetector:
    def __init__(self, resources, workers, fallback, threads):
        self._fallback = fallback
        self.degraded = False
        self._pool = resources.enter_context(ProcessPoolExecutor(
            max_workers=workers, mp_context=get_context("spawn"),
            initializer=_initialize, initargs=(fallback.confidence, threads),
        ))

    def warmup(self, image):
        # Fail startup if the configured workers cannot load the model.
        return self._pool.submit(_detect, image).result()

    def detect(self, image):
        if not self.degraded:
            try:
                return self._pool.submit(_detect, image).result()
            except BrokenProcessPool:
                # Keep the current frame and future requests on the original
                # locked predictor. Restart Inference to restore parallelism.
                self.degraded = True
                logging.getLogger(__name__).exception("Detector worker lost, using the local predictor")
        return self._fallback.detect(image)
