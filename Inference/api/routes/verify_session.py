import secrets
import time

from fastapi import APIRouter, BackgroundTasks, Depends, File, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from api.auth import get_current_user
from api.lobby import check_window, report_presence, lobby_window
from core.verification.lobby import check_presence
from api.deps import (
    audio_slot,
    get_audio_analyzer,
    get_identity_analyzer,
    get_liveness_analyzer,
    verification_slot,
)
from core.challenges import TASKS, new_sequence
from core.syllable_challenges import new_phrase
from core.verification import challenges
from core.verification.admission import SigningUnavailable
from core.verification.speech import check_audio, SpeechUnavailable
from core.verification.visual import check_frame
from models.phoneme_analyzer import get_phoneme_analyzer

router = APIRouter()


async def _verify(operation, *args):
    try:
        return await run_in_threadpool(operation, *args)
    except challenges.ChallengeConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except (SigningUnavailable, SpeechUnavailable) as exc:
        raise HTTPException(503, str(exc)) from exc


@router.get("/verify/challenge")
async def request_challenge(
    exam_id: int = Query(..., gt=0),
    user_info: dict = Depends(get_current_user),
    client_protocol: int | None = None,
    lobby: bool = False,
):
    window = await check_window(exam_id, user_info["id"])
    start = None if window["open"] else window["start"] / 1000
    if start and (not lobby or client_protocol != 4):
        raise HTTPException(409, "Update the desktop client or wait for the scheduled start.")
    return await get_challenge(exam_id, user_info, client_protocol, start)


async def get_challenge(
    exam_id: int,
    user_info: dict,
    client_protocol: int | None = None,
    lobby_start: float | None = None,
):
    if client_protocol not in (None, 2, 3, 4):
        raise HTTPException(426, "Verification requires client protocol 2, 3 or 4")
    sequence = new_sequence()
    phrase = None
    if client_protocol == 4 and (await run_in_threadpool(get_phoneme_analyzer)).available:
        # Keep both a pose and expression challenge, followed by speech.
        sequence = [secrets.choice(TASKS[:4]), secrets.choice(TASKS[4:]), "say_phrase"]
        phrase = new_phrase()
    challenge_id, expires = await run_in_threadpool(
        challenges.create, user_info["id"], exam_id, sequence, phrase, lobby_start, user_info.get("sid")
    )
    task = sequence[0]
    return {
        "challenge_id": challenge_id,
        "task": task,
        "expires_at": expires,
        "step": 1,
        "total_steps": len(sequence),
        "protocol_version": client_protocol or 2,
        "speech_recognition": phrase is not None,
    }


@router.get("/verify/capabilities")
async def verification_capabilities():
    return {
        "protocol_version": 2,
        "tasks": list(TASKS),
        "total_steps": 3,
        "supported_protocols": [2, 3, 4],
        "automatic_frames": True,
        "audio_activity": True,
        "pipeline_version": "fast-motion-1",
        "recommended_frame_interval_ms": 125,
        "speech_mode": "latin-syllables-v1",
        "speech_recognition": (await run_in_threadpool(get_phoneme_analyzer)).available,
    }


@router.post("/verify/audio")
async def verification_audio(
    challenge_id: str,
    file: UploadFile = File(...),
    user_info: dict = Depends(get_current_user),
    analyzer=Depends(get_audio_analyzer),
    _slot=Depends(audio_slot),
    reset_audio: bool = False,
):
    row = await _verify(challenges.active, challenge_id, user_info["id"])
    if row["login_session"] and row["login_session"] != user_info["sid"]:
        raise HTTPException(409, "Please verify again after signing in.")
    if row["task"] == "lobby":
        raise HTTPException(409, "Audio verification has ended.")
    # Up to two seconds, little-endian signed PCM16, mono, 16 kHz.
    data = await file.read(64001)
    if not 960 <= len(data) <= 64000 or len(data) % 2:
        raise HTTPException(400, "Expected 30ms to 2s PCM16 mono at 16000 Hz")
    return await _verify(check_audio, row, data, analyzer, get_phoneme_analyzer, reset_audio)


@router.post("/verify/identity-and-liveness")
async def verify_identity_and_liveness(
    task: str,
    challenge_id: str,
    current: UploadFile = File(...),
    user_info: dict = Depends(get_current_user),
    identity=Depends(get_identity_analyzer),
    liveness=Depends(get_liveness_analyzer),
    background: BackgroundTasks = None,
    window=Depends(lobby_window),
    _slot=Depends(verification_slot, scope="function"),
):
    started = time.perf_counter()
    row = await _verify(challenges.active, challenge_id, user_info["id"], task)
    data = await current.read(4 * 1024 * 1024 + 1)
    if len(data) > 4 * 1024 * 1024:
        raise HTTPException(413, "Image too large")
    if row["login_session"] and row["login_session"] != user_info["sid"]:
        raise HTTPException(409, "Please verify again after signing in.")
    if task == "lobby":
        result = await _verify(check_presence, row, data, identity, liveness, window["open"])
        if result["reason"] == "waiting":
            background.add_task(report_presence, row["exam"], row["student"])
        return result
    return await _verify(check_frame, row, data, identity, liveness, started)
