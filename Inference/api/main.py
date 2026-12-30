import os
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", "16000000")
from api.auth import close_auth_clients
from core.model_integrity import verify_weights
import asyncio
from core.video.runtime import FrameRuntime
from core.verification.challenges import cleanup_loop
from core.video.identity_process import IdentityProcess
from core.config import settings
from contextlib import ExitStack, suppress
from core.outbox import delivery_loop, status
from core.recording_review import run_reviews
import logging
from contextlib import asynccontextmanager
from fastapi import FastAPI
from api.routes import frame, audio, verify_session, opening_check
from api.deps   import (get_liveness_analyzer, get_identity_analyzer,
                         get_object_detector, get_audio_analyzer, capacity_status, review_delay_ms)
from models.phoneme_analyzer import get_phoneme_analyzer
from fastapi.concurrency import run_in_threadpool

logging.basicConfig(level=logging.INFO)
logging.getLogger("httpx").setLevel(logging.WARNING)

@asynccontextmanager
async def lifespan(app: FastAPI):
    verify_weights()
    with ExitStack() as resources:
        liveness = get_liveness_analyzer()
        resources.callback(get_liveness_analyzer.cache_clear)
        resources.callback(liveness._detector.close)
        identity = get_identity_analyzer()
        resources.callback(get_identity_analyzer.cache_clear)
        if isinstance(identity, IdentityProcess):
            resources.callback(identity.close)
            await run_in_threadpool(identity.warmup)
        app.state.identity = identity
        detector = get_object_detector()
        app.state.audio_confirmation = get_audio_analyzer().confirmation is not None
        app.state.phoneme_available = (await run_in_threadpool(get_phoneme_analyzer)).available
        runtime = resources.enter_context(FrameRuntime(settings.inference_frame_workers))
        await runtime.warmup(liveness, detector)
        app.state.frame_runtime = runtime
        app.state.model_hashes = verify_weights(require_all=True)

        review_faces = liveness
        if settings.inference_frame_workers > 1 and os.getenv("RECORDING_REVIEW_PATH"):
            from models.liveness_analyzer import LivenessAnalyzer
            review_faces = LivenessAnalyzer(yaw_threshold=settings.yaw_threshold,
                                             pitch_threshold=settings.pitch_threshold)
            resources.callback(review_faces._detector.close)
        cleanup = asyncio.create_task(cleanup_loop())
        worker = asyncio.create_task(delivery_loop())
        reviews = asyncio.create_task(run_reviews(review_faces, review_delay_ms, detector))
        try:
            yield {"frame_runtime": runtime}
        finally:
            reviews.cancel()
            worker.cancel()
            cleanup.cancel()
            with suppress(asyncio.CancelledError):
                await cleanup
            with suppress(asyncio.CancelledError):
                await reviews
            with suppress(asyncio.CancelledError):
                await worker
            await close_auth_clients()


_enable_docs = os.environ.get("INFERENCE_ENABLE_DOCS", "").strip().lower() in ("1", "true", "yes")
app = FastAPI(
    title       = "Inference API",
    description = "Live exam analysis and recording review",
    version     = "2.0.0",
    lifespan    = lifespan,
    docs_url    = "/docs" if _enable_docs else None,
    redoc_url   = "/redoc" if _enable_docs else None,
    openapi_url = "/openapi.json" if _enable_docs else None,
)

app.include_router(frame.router)
app.include_router(audio.router)
app.include_router(verify_session.router)
app.include_router(opening_check.router)

@app.get("/")
async def root():
    return {"status": "running", "version": "2.0.0"}
@app.get("/health/ready")
async def ready():
    delivery = await asyncio.to_thread(status)
    fallback = app.state.frame_runtime.degraded
    identity = app.state.frame_runtime.identity_queue.snapshot()
    identity["unavailable"] = getattr(app.state.identity, "failed", False)
    degraded = delivery["failed"] > 0 or fallback or identity["failed"] > 0 or identity["unavailable"]
    return {"ready": True, "delivery": delivery, "degraded": degraded,
            "detector_fallback": fallback,
            "audio_confirmation": app.state.audio_confirmation,
            "models": app.state.model_hashes, "speech_recognition": app.state.phoneme_available,
            "identity": identity,
            "capacity": capacity_status()}
