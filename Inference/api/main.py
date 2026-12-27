import os
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "16000000")
from api.auth import close_auth_clients
from core.model_integrity import verify_weights
import asyncio
from core.video.runtime import FrameRuntime
from core.config import settings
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
logging.getLogger("httpx").setLevel(logging.WARNING)

@asynccontextmanager
async def lifespan(app: FastAPI):
    verify_weights()
    liveness = get_liveness_analyzer()
    get_identity_analyzer()
    detector = get_object_detector()
    get_audio_analyzer()
    # Load the optional large model before readiness, not on the first student's
    # challenge. Failure retains the existing explicit visual-task fallback.
    app.state.phoneme_available = (await run_in_threadpool(get_phoneme_analyzer)).available

    try:
        with FrameRuntime(settings.inference_frame_workers) as runtime:
            await runtime.warmup(liveness, detector)
            app.state.frame_runtime = runtime
            app.state.model_hashes = verify_weights(require_all=True)
            worker = asyncio.create_task(delivery_loop())
            reviews = asyncio.create_task(run_reviews(liveness, live_busy, detector))
            try:
                yield {"frame_runtime": runtime}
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

_enable_docs = os.environ.get("INFERENCE_ENABLE_DOCS", "").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title       = "Inference API",
    description = "Мікросервіс інтелектуального аналізу системи прокторингу",
    version     = "2.0.0",
    lifespan    = lifespan,
    docs_url    = "/docs" if _enable_docs else None,
    redoc_url   = "/redoc" if _enable_docs else None,
    openapi_url = "/openapi.json" if _enable_docs else None,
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
    fallback = app.state.frame_runtime.degraded
    return {"ready": True, "delivery": delivery, "degraded": delivery["failed"] > 0 or fallback,
            "detector_fallback": fallback,
            "models": app.state.model_hashes, "speech_recognition": app.state.phoneme_available,
            "capacity": capacity_status()}
