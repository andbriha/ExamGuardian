"""One CPU model owner shared by admission and periodic checks."""

from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from multiprocessing import get_context
import os

_model = None


def _initialize(threshold):
    threads = os.environ.get("INFERENCE_CPU_THREADS") or "2"
    os.environ.setdefault("TF_NUM_INTRAOP_THREADS", threads)
    os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", threads)
    import cv2
    from models.identity_analyzer import IdentityAnalyzer

    cv2.setNumThreads(1)
    global _model
    _model = IdentityAnalyzer(threshold=threshold)


def _ready():
    return _model is not None


def _compare(reference, current, check_spoof, alignment):
    return _model.compare(reference, current, check_spoof, alignment=alignment)


class IdentityProcess:
    """Only two producers submit work, each with a single in-flight request."""

    def __init__(self, threshold):
        self._pool = ProcessPoolExecutor(
            max_workers=1,
            mp_context=get_context("spawn"),
            initializer=_initialize,
            initargs=(threshold,),
        )
        self.failed = False

    def warmup(self):
        if not self._pool.submit(_ready).result():
            raise RuntimeError("Identity worker unavailable")

    def compare(self, reference, current, check_spoof=True, *, alignment=None):
        try:
            return self._pool.submit(_compare, reference, current, check_spoof, alignment).result()
        except BrokenProcessPool:
            self.failed = True
            return {"match": False, "reason": "identity_unavailable"}

    def close(self):
        self._pool.shutdown(wait=True)
