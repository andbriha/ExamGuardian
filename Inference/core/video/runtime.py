"""Execution resources shared by camera requests for one application lifespan."""
import asyncio
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack

import cv2
import numpy as np

from core.video import pipeline
from models.gaze import gaze_features


class FrameRuntime:
    def __enter__(self):
        with ExitStack() as resources:
            self._faces = resources.enter_context(
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="landmarks")
            )
            self._frames = resources.enter_context(
                ThreadPoolExecutor(max_workers=1, thread_name_prefix="frames")
            )
            # Drain frame jobs before closing the landmark worker they depend on.
            self._resources = resources.pop_all()
        return self

    def __exit__(self, *exc):
        self._resources.close()

    async def warmup(self, liveness, detector):
        await asyncio.get_running_loop().run_in_executor(self._frames, _warmup, liveness, detector)

    async def calibrate(self, contents, liveness):
        def extract():
            result = liveness.analyze_continuous(pipeline.decode_frame(contents))
            return {"eyes": gaze_features(result), "quality": result.get("quality_reason") or "ready"}

        return await _finish_inference(asyncio.get_running_loop().run_in_executor(self._faces, extract))

    async def analyze(self, contents, session, session_id, relative_ts, liveness, detector, identity, sample_interval=1):
        work = asyncio.get_running_loop().run_in_executor(
            self._frames, pipeline.process_frame, contents, session, session_id, relative_ts,
            liveness, detector, identity, self._faces, sample_interval
        )
        return await _finish_inference(work)


def _warmup(liveness, detector):
    image = cv2.imencode(".jpg", np.full((480, 640, 3), 127, np.uint8))[1].tobytes()
    liveness.analyze_continuous(image)
    detector.detect(image)
    # Model setup can override thread-local OpenMP settings.
    if os.environ.get("INFERENCE_CPU_THREADS"):
        import torch
        threads = int(os.environ["INFERENCE_CPU_THREADS"])
        if not 1 <= threads <= 64:
            raise ValueError("INFERENCE_CPU_THREADS must be between 1 and 64")
        torch.set_num_threads(threads)
        cv2.setNumThreads(1)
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
