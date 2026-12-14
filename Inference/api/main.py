import os
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "16000000")
from api.auth import close_auth_clients
from core.model_integrity import verify_weights
import cv2
import numpy as np
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from core.outbox import delivery_loop, status
from core.recording_review import run_reviews
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from api.routes import frame, audio, verify_session
from api.deps   import (get_liveness_analyzer, get_identity_analyzer,
                         get_object_detector, get_audio_analyzer, capacity_status, live_busy)
from models.phoneme_analyzer import get_phoneme_analyzer
from fastapi.concurrency import run_in_threadpool

logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(app: FastAPI):
    verify_weights()
    # Прогрів усіх моделей до першого запиту
    liveness = get_liveness_analyzer()
    get_identity_analyzer()
    detector = get_object_detector()
    get_audio_analyzer()
    # Load the optional large model before readiness, not on the first student's
    # challenge. Failure retains the existing explicit visual-task fallback.
    app.state.phoneme_available = (await run_in_threadpool(get_phoneme_analyzer)).available
    def warmup():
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

    try:
        with (
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="frames") as frames,
            ThreadPoolExecutor(max_workers=1, thread_name_prefix="landmarks") as faces,
        ):
            await asyncio.get_running_loop().run_in_executor(frames, warmup)
            app.state.model_hashes=verify_weights(require_all=True)
            worker = asyncio.create_task(delivery_loop())
            reviews = asyncio.create_task(run_reviews(liveness, live_busy))
            try:
                yield {"frames": frames, "faces": faces}
            finally:
                reviews.cancel()
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await reviews
                with suppress(asyncio.CancelledError):
                    await worker
    finally:
        liveness._detector.close()
        await close_auth_clients()

app = FastAPI(
    title       = "Inference API",
    description = "Мікросервіс інтелектуального аналізу системи прокторингу",
    version     = "2.0.0",
    lifespan    = lifespan,
)

app.include_router(frame.router)
app.include_router(audio.router)
app.include_router(verify_session.router)

@app.get("/")
async def root():
    return {"status": "running", "version": "2.0.0"}
@app.get("/health/ready")
async def ready():
    delivery = await asyncio.to_thread(status)
    return {"ready": True, "delivery": delivery, "degraded": delivery["failed"]>0,
            "models": app.state.model_hashes, "speech_recognition": app.state.phoneme_available,
            "capacity": capacity_status()}
