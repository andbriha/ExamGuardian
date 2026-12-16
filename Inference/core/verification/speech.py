"""Speech challenges require a recent live face before collecting or committing PCM."""

import hashlib
import json
import time

from core.syllable_challenges import score_transcript
from core.verification_store import state_connection
from .challenges import active, ChallengeConflict, STATE_PATH


class SpeechUnavailable(Exception):
    pass


def check_audio(row, data, analyzer, speech_provider, reset_audio):
    challenge_id = row["id"]
    student_id = row["student"]
    result = analyzer.analyze(data, 16000)
    active(challenge_id, student_id)
    if row["task"] == "say_phrase" and row["phrase"]:
        speech = speech_provider()
        if not speech.available:
            raise SpeechUnavailable("Speech recognition unavailable; retry later")
        # Only collect audio after a live frontal anchor for this step.
        motion = json.loads(row["motion"] or "{}")
        if (
            motion.get("live_until", 0) <= time.time()
            or time.time() - motion.get("last_seen", 0) > 5
            or "baseline" not in motion
        ):
            return {
                "speech_detected": result["speech_detected"],
                "speech_seconds": result["speech_seconds"],
                "speech_ready": False,
            }
        if row["speech_passed"]:
            return {
                "speech_detected": result["speech_detected"],
                "speech_seconds": result["speech_seconds"],
                "speech_ready": True,
                "phrase_matched": True,
            }
        previous = (
            bytes(row["audio_buffer"] or b"")
            if not reset_audio and time.time() - row["audio_at"] < 12
            else b""
        )
        buffer = (previous + data)[-320000:]  # ten seconds including pauses and a repeated utterance
        transcript = speech.transcribe(buffer)
        matched = score_transcript(transcript, row["phrase"])
        with state_connection(STATE_PATH) as db:
            db.execute("BEGIN IMMEDIATE")
            current = active(challenge_id, student_id, connection=db)
            live = json.loads(current["motion"] or "{}")
            if (
                current["task"] != "say_phrase"
                or current["audio_at"] != row["audio_at"]
                or live.get("anchor_id") != motion.get("anchor_id")
                or live.get("live_until", 0) <= time.time()
                or time.time() - live.get("last_seen", 0) > 5
                or "baseline" not in live
            ):
                raise ChallengeConflict("Audio step changed")
            digest = "audio:" + hashlib.sha256(data).hexdigest()
            inserted = db.execute(
                "INSERT OR IGNORE INTO challenge_frames VALUES (?,?)", (challenge_id, digest)
            )
            if not inserted.rowcount:
                return {
                    "speech_detected": result["speech_detected"],
                    "speech_seconds": result["speech_seconds"],
                    "speech_ready": True,
                    "phrase_matched": bool(current["speech_passed"]),
                }
            db.execute(
                "UPDATE challenges SET audio_buffer=?,audio_at=?,speech_passed=MAX(speech_passed,?) WHERE id=?",
                (buffer, time.time(), int(matched), challenge_id),
            )
        return {
            **transcript,
            "speech_detected": result["speech_detected"],
            "speech_seconds": result["speech_seconds"],
            "speech_ready": True,
            "phrase_matched": matched or bool(row["speech_passed"]),
        }
    # Microphone feedback is never identity proof and cannot grant admission.
    return {"speech_detected": result["speech_detected"], "speech_seconds": result["speech_seconds"]}
