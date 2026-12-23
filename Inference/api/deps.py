from functools import lru_cache
from fastapi import Depends
from api.auth import get_current_user
from models.liveness_analyzer import LivenessAnalyzer
from models.identity_analyzer  import IdentityAnalyzer
from models.object_detector    import ObjectDetector
from models.audio_analyzer     import AudioAnalyzer
from core.config import settings

@lru_cache
def get_liveness_analyzer() -> LivenessAnalyzer:
    return LivenessAnalyzer(yaw_threshold=settings.yaw_threshold, pitch_threshold=settings.pitch_threshold)

@lru_cache
def get_identity_analyzer() -> IdentityAnalyzer:
    return IdentityAnalyzer(threshold=settings.identity_threshold)

@lru_cache
def get_object_detector() -> ObjectDetector:
    return ObjectDetector(confidence=settings.yolo_confidence)

@lru_cache
def get_audio_analyzer() -> AudioAnalyzer:
    return AudioAnalyzer(
        aggressiveness=settings.vad_aggressiveness,
        threshold_seconds=settings.vad_threshold_seconds,
    )
# These shared model instances are not independent inference workers. Increasing
# semaphore counts alone can race model state or multiply GPU memory use.
from core.capacity import CapacityGate
_gates = {name: CapacityGate(name, settings.inference_queue_limit, settings.inference_wait_seconds)
          for name in ("analysis", "verification", "audio")}


def capacity_status():
    return {name: gate.snapshot() for name, gate in _gates.items()}


def live_busy():
    return any(_gates[name].active or _gates[name].pending for name in ("analysis", "verification"))


_verifying = set()
_audio_active = set()


async def verification_slot(user: dict = Depends(get_current_user)):
    # A retry or a second client must not occupy multiple positions in the same queue.
    gate = _gates["verification"]
    student = user["id"]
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


def analysis_slot():
    return _gates["analysis"].slot()


def audio_gate():
    return _gates["audio"].slot()
