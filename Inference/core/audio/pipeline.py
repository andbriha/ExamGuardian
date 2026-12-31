"""Continuous speech analysis, independent of the HTTP request and receipt."""

import logging

from core.audio.window import append_audio
from core.config import settings
from core.episodes import observe


def process_audio(session_id, session, pcm_bytes, sample_rate, relative_ts, analyzer, speech_provider):
    if session.get("proctoring", {}).get("microphone", "RecordAndFlagSpeech") != "RecordAndFlagSpeech":
        return None
    window = append_audio(session_id, pcm_bytes, sample_rate, relative_ts)
    if window is None:
        return None
    pcm_bytes, window_start, window_end, continuous = window
    if session.get("allowSpeech", False):
        # Keep continuity and delivery receipts, skip both classifiers and ASR.
        observe(session_id, [], window_end, set(), {"voice_activity"})
        return {"violation": False, "type": None, "window_start": window_start,
                "window_end": window_end, "continuous": continuous}

    result = analyzer.analyze(pcm_bytes, sample_rate)
    result.update(window_start=window_start, window_end=window_end, continuous=continuous)
    metadata = {
        "speech_seconds": result.get("speech_seconds", 0),
        "review_required": True,
        "speaker_identified": False,
        "duration_seconds": len(pcm_bytes) / (sample_rate * 2),
        "window_start": window_start,
        "window_end": window_end,
        "speech_detector": result.get("detector", "webrtc"),
        "desc": "Speech-like audio in a window of up to 10 seconds. Listen to the recording. The source and speaker are unknown.",
    }
    if result.get("violation") and settings.live_audio_transcription:
        speech = speech_provider()
        if speech.available:
            try:
                recognized = speech.transcribe(pcm_bytes, sample_rate)
                metadata.update(
                    transcript=recognized["transcript"], transcription_confidence=recognized["confidence"]
                )
            except Exception:
                logging.getLogger(__name__).exception("Incident transcription unavailable")
                metadata["transcription_unavailable"] = True
    observations = (
        [{"type": "voice_activity", "confidence": 0.0, "metadata": metadata}]
        if result.get("violation")
        else []
    )
    if not continuous:
        observe(session_id, [], relative_ts, set(), {"voice_activity"})
    observe(session_id, observations, window_end, {"voice_activity"})

    return result
