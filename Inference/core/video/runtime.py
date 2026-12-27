"""Execution resources shared by camera requests for one application lifespan."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import cv2
import numpy as np

from core.video import pipeline
from core.video.identity import IdentityQueue
from core.video.detection import ParallelDetector
from models.gaze import gaze_features


class FrameRuntime:
    def __init__(self, workers=1):
        self.workers = workers

    def __enter__(self):
        with ExitStack() as resources:
            self.identity_queue = IdentityQueue()
            resources.callback(self.identity_queue.close)
            self._faces = resources.enter_context(
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="landmarks")
            )
            self._frames = resources.enter_context(
                ThreadPoolExecutor(max_workers=self.workers, thread_name_prefix="frames")
            )
            self._detector = None
            self._resources = resources.pop_all()
        return self

    def __exit__(self, *exc):
        self._resources.close()

    @property
    def degraded(self):
        return self._detector is not None and self._detector.degraded

    async def warmup(self, liveness, detector):
        loop = asyncio.get_running_loop()
        await loop.run_in_executor(self._frames, _warmup, liveness, detector)
        if self.workers > 1:
            if not detector.on_cpu:
                raise ValueError("Use one frame worker on GPU")
            threads = int(os.environ.get("INFERENCE_CPU_THREADS") or 2)
            self._detector = ParallelDetector(self._resources, self.workers, detector, threads)
            image = np.full((480, 640, 3), 127, np.uint8)
            await asyncio.gather(*(loop.run_in_executor(self._frames, self._detector.warmup, image)
                                   for _ in range(self.workers)))

    async def calibrate(self, contents, liveness):
        def extract():
            result = liveness.analyze_continuous(pipeline.decode_frame(contents))
            return {"eyes": gaze_features(result), "quality": result.get("quality_reason") or "ready"}

        return await _finish_inference(asyncio.get_running_loop().run_in_executor(self._faces, extract))

    async def analyze(self, contents, session, session_id, relative_ts, liveness, detector, identity, sample_interval=1):
        work = asyncio.get_running_loop().run_in_executor(
            self._frames, pipeline.process_frame, contents, session, session_id, relative_ts,
            liveness, self._detector or detector, identity, self._faces, sample_interval, None, self.identity_queue
        )
        return await _finish_inference(work)


def _warmup(liveness, detector):
    image = cv2.imencode(".jpg", np.full((480, 640, 3), 127, np.uint8))[1].tobytes()
    liveness.analyze_continuous(image)
    detector.detect(image)
    # Model setup can override thread-local OpenMP settings.
    if os.environ.get("INFERENCE_CPU_THREADS"):
        threads = int(os.environ["INFERENCE_CPU_THREADS"])
        if not 1 <= threads <= 64:
            raise ValueError("INFERENCE_CPU_THREADS must be between 1 and 64")
        detector.optimize_cpu(threads)
    for _ in range(2):
        liveness.analyze_continuous(image)
        detector.detect(image)


async def _finish_inference(work):
    """Keep the model slot until native code returns, including on repeated cancellation."""
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not work.cancelled():
            work.exception()  # Retrieve any failure without masking the caller's cancellation.
        raise
