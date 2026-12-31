from fastapi import APIRouter, BackgroundTasks, Depends, File, Header, HTTPException, Query, UploadFile
from fastapi.concurrency import run_in_threadpool

from api.auth import acknowledge_analysis, get_continuous_user, require_active_session, validate_relative_ts
from api.deps import audio_gate, get_audio_analyzer
from core.audio.pipeline import process_audio
from core.capacity import StudentSlotGuard
from models.audio_analyzer import AudioAnalyzer
from models.speech_analyzer import get_speech_analyzer

router = APIRouter()
_audio_students = StudentSlotGuard("audio")


@router.post("/analyze/audio")
async def analyze_audio(
    background_tasks: BackgroundTasks,
    session_token: str = Header(..., alias="X-Session-Token"),
    user_info: dict = Depends(get_continuous_user),
    student_id: str | None = Query(default=None),
    session_id: int = Query(..., gt=0),
    relative_ts: int | None = Query(default=0),
    sample_rate: int = Query(default=16000),
    file: UploadFile = File(...),
    analyzer: AudioAnalyzer = Depends(get_audio_analyzer),
):
    # Validate lease, timestamp and payload before occupying the shared audio slot.
    async with _audio_students.slot(user_info.get("id")):
        if relative_ts is None or not 0 <= relative_ts <= 86400:
            raise HTTPException(400, "Invalid capture time")
        if sample_rate not in (8000, 16000, 32000, 48000):
            raise HTTPException(400, "Invalid audio format or time")
        pcm_bytes = await file.read(2 * 1024 * 1024 + 1)
        if len(pcm_bytes) > sample_rate * 2 * 10 or len(pcm_bytes) % 2:
            raise HTTPException(400, "Invalid PCM payload")
        if not pcm_bytes:
            raise HTTPException(400, "Empty PCM payload")
        session = await require_active_session(
            user_info, session_id, session_token, capture_seconds=relative_ts
        )
        if session.get("proctoring", {}).get("microphone", "RecordAndFlagSpeech") != "RecordAndFlagSpeech":
            raise HTTPException(403, "Analysis is disabled for this channel.")
        validate_relative_ts(relative_ts, session)
        async with audio_gate(user_info.get("id")):
            result = await run_in_threadpool(
                process_audio,
                session_id,
                session,
                pcm_bytes,
                sample_rate,
                relative_ts,
                analyzer,
                get_speech_analyzer,
            )
        if result is None:
            return {"status": "duplicate"}
        await acknowledge_analysis(
            user_info, session_id, "audio", observed_at=session.get("serverTimeUtc")
        )
        return {
            "status": "processed",
            "window_start": result["window_start"],
            "window_end": result["window_end"],
        }
