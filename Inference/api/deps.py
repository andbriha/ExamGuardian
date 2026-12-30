from functools import lru_cache
from contextlib import asynccontextmanager
from fastapi import Depends
from api.auth import get_current_user
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector    import ObjectDetector
from models.audio_analyzer     import AudioAnalyzer
from models.speech_confirmation import load_confirmation
from core.config import settings
from core.capacity import CapacityGate

@lru_cache
def get_liveness_analyzer() -> LivenessAnalyzer:
    return LivenessAnalyzer(yaw_threshold=settings.yaw_threshold, pitch_threshold=settings.pitch_threshold)

@lru_cache
def get_identity_analyzer():
    if settings.inference_frame_workers > 1:
        from core.video.identity_process import IdentityProcess
        return IdentityProcess(settings.identity_threshold)
    from models.identity_analyzer import IdentityAnalyzer
    return IdentityAnalyzer(threshold=settings.identity_threshold, liveness=get_liveness_analyzer())

@lru_cache
def get_object_detector() -> ObjectDetector:
    return ObjectDetector(confidence=settings.yolo_confidence)

@lru_cache
def get_audio_analyzer() -> AudioAnalyzer:
    return AudioAnalyzer(
        aggressiveness=settings.vad_aggressiveness,
        threshold_seconds=settings.vad_threshold_seconds,
        confirmation=load_confirmation(),
    )


_gates = {
    name: CapacityGate(name, settings.inference_queue_limit, settings.inference_wait_seconds, workers)
    for name, workers in (("analysis", settings.inference_frame_workers), ("audio", 4), ("verification", 1))
}


def capacity_status():
    return {name: gate.snapshot() for name, gate in _gates.items()}


def review_delay_ms():
    """Give live requests priority, without stopping either recording queue."""
    camera = _gates["analysis"]
    if (camera.pending >= 3 * camera.workers or _gates["verification"].pending
            or _gates["audio"].pending >= _gates["audio"].workers):
        return 600
    return 100 if any(gate.active or gate.pending for gate in _gates.values()) else 0


_verifying = set()
_audio_active = set()


async def verification_slot(user: dict = Depends(get_current_user)):
    async with identity_slot(user["id"]):
        yield


@asynccontextmanager
async def identity_slot(student: str):
    # Share the bounded queue with manual waiting-room confirmations.
    gate = _gates["verification"]
    if student in _verifying:
        raise gate.overloaded()
    _verifying.add(student)
    try:
        async with gate.slot():
            yield
    finally:
        _verifying.discard(student)


async def audio_slot(user: dict = Depends(get_current_user)):
    gate = _gates["audio"]
    student = user["id"]
    if student in _audio_active:
        raise gate.overloaded()
    _audio_active.add(student)
    try:
        async with gate.slot():
            yield
    finally:
        _audio_active.discard(student)


def first_camera_turn(student):
    return settings.inference_stagger_camera_start and not _gates["analysis"].served_recently(student)


def analysis_slot(student=None):
    return _gates["analysis"].slot(student)


def audio_gate(student=None):
    return _gates["audio"].slot(student)
