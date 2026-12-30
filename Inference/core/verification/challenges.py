"""Persist challenge state and keep the reference image fixed for each challenge."""

import asyncio
import json
import logging
import os
from pathlib import Path
import secrets
import sqlite3
import time

from core.verification_store import state_connection


class ChallengeConflict(Exception):
    pass


def _ensure_tables(db):
    db.execute(
        "CREATE TABLE IF NOT EXISTS challenges (id TEXT PRIMARY KEY, student TEXT, exam INTEGER, task TEXT, expires REAL, baseline_yaw REAL, baseline_pitch REAL, last_hash TEXT, target_since REAL, used INTEGER DEFAULT 0)"
    )
    columns = {row[1] for row in db.execute("PRAGMA table_info(challenges)")}
    for name, definition in {
        "lobby_start": "REAL",
        "login_session": "TEXT",
        "sequence": "TEXT",
        "step": "INTEGER DEFAULT 0",
        "motion": "TEXT DEFAULT '{}'",
        "phrase": "TEXT",
        "speech_passed": "INTEGER DEFAULT 0",
        "audio_buffer": "BLOB",
        "audio_at": "REAL DEFAULT 0",
    }.items():
        if name not in columns:
            db.execute(f"ALTER TABLE challenges ADD COLUMN {name} {definition}")
    db.execute(
        "CREATE TABLE IF NOT EXISTS challenge_frames (challenge TEXT, hash TEXT, PRIMARY KEY(challenge, hash))"
    )
    db.execute("CREATE INDEX IF NOT EXISTS idx_challenge_frames_challenge ON challenge_frames(challenge)")
    db.execute("CREATE TABLE IF NOT EXISTS reference_cleanup (id TEXT PRIMARY KEY, delete_after REAL NOT NULL)")
    db.execute("CREATE INDEX IF NOT EXISTS idx_reference_cleanup_due ON reference_cleanup(delete_after)")


STATE_PATH = Path(os.environ.get("VERIFICATION_STATE_PATH", "state/verification.sqlite3"))
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
with state_connection(STATE_PATH, timeout=5) as db:
    db.execute("BEGIN IMMEDIATE")
    _ensure_tables(db)


# An issued admission can start an 8-hour attempt, plus a reconnect decision
# and extension. Only retain a cleanup key, never the challenge or audio.
_REFERENCE_GRACE = 9 * 3600


def _expire(db, references, now):
    db.execute("CREATE TABLE IF NOT EXISTS reference_cleanup (id TEXT PRIMARY KEY, delete_after REAL NOT NULL)")
    cutoff = now - 300
    db.execute("""INSERT OR IGNORE INTO reference_cleanup
                  SELECT id, expires + ? FROM challenges WHERE used=1 AND expires < ?""",
               (_REFERENCE_GRACE, cutoff))
    for (key,) in db.execute("SELECT id FROM challenges WHERE expires < ? AND used=0", (cutoff,)):
        (references / (key + ".jpg")).unlink(missing_ok=True)
    db.execute("DELETE FROM challenge_frames WHERE challenge IN (SELECT id FROM challenges WHERE expires < ?)",
               (cutoff,))
    db.execute("DELETE FROM challenges WHERE expires < ?", (cutoff,))
    for (key,) in db.execute("SELECT id FROM reference_cleanup WHERE delete_after <= ?", (now,)).fetchall():
        (references / (key + ".jpg")).unlink(missing_ok=True)
        db.execute("DELETE FROM reference_cleanup WHERE id=?", (key,))


def read_session_reference(key, path, now=None):
    """Only called for an active session resolved by Core. Never revive an expired lease."""
    if not key or not path.is_file():
        return None
    try:
        if key.startswith(("manual_", "dev_")):
            # Manual and development references are owned by Core and have no SQLite challenge.
            return path.read_bytes()
        with state_connection(STATE_PATH, timeout=.5) as db:
            db.execute("BEGIN IMMEDIATE")
            _ensure_tables(db)
            current_now = time.time() if now is None else float(now)
            lease = db.execute("SELECT delete_after FROM reference_cleanup WHERE id=?", (key,)).fetchone()
            if lease is not None:
                if lease[0] <= current_now:
                    return None
                if lease[0] < current_now + 2 * 3600:
                    db.execute("UPDATE reference_cleanup SET delete_after=? WHERE id=?", (current_now + 2 * 3600, key))
                return path.read_bytes()
            issued = db.execute("SELECT expires, used FROM challenges WHERE id=?", (key,)).fetchone()
            if issued is not None:
                if not issued[1] or issued[0] + _REFERENCE_GRACE <= current_now:
                    return None
            return path.read_bytes()
    except FileNotFoundError:
        return None


def cleanup_expired(now):
    references = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references"
    with state_connection(STATE_PATH, timeout=5) as db:
        db.execute("BEGIN IMMEDIATE")
        _expire(db, references, now)


async def cleanup_loop():
    # Also expire abandoned check-ins when no further students arrive.
    while True:
        try:
            await asyncio.to_thread(cleanup_expired, time.time())
        except Exception:
            logging.getLogger(__name__).exception("Could not clean up expired verification data")
        await asyncio.sleep(300)


def create(student_id, exam_id, sequence, phrase, lobby_start=None, login_session=None):
    challenge_id, task = secrets.token_urlsafe(32), sequence[0]
    expires = time.time() + 240
    images = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images"))
    photo = images / (student_id + ".jpg")
    references = images / "references"
    references.mkdir(parents=True, exist_ok=True)
    with state_connection(STATE_PATH) as db:
        db.execute("BEGIN IMMEDIATE")
        _expire(db, references, time.time())
        prior = db.execute("SELECT id FROM challenges WHERE student=? AND used=0", (student_id,)).fetchall()
        for (old_id,) in prior:
            (references / (old_id + ".jpg")).unlink(missing_ok=True)
            db.execute("DELETE FROM challenge_frames WHERE challenge=?", (old_id,))
        db.execute("DELETE FROM challenges WHERE student=? AND used=0", (student_id,))
        db.execute(
            "INSERT INTO challenges (id,student,exam,task,expires,sequence,phrase,lobby_start,login_session) VALUES (?,?,?,?,?,?,?,?,?)",
            (challenge_id, student_id, exam_id, task, expires, json.dumps(sequence), phrase, lobby_start, login_session),
        )
        if photo.is_file():
            (references / (challenge_id + ".jpg")).write_bytes(photo.read_bytes())
    return challenge_id, expires


def active(challenge_id, student_id, task=None, connection=None):
    if connection is None:
        with state_connection(STATE_PATH) as db:
            return active(challenge_id, student_id, task, db)
    connection.row_factory = sqlite3.Row
    row = connection.execute("SELECT * FROM challenges WHERE id=?", (challenge_id,)).fetchone()
    if (
        not row
        or row["student"] != student_id
        or row["used"]
        or row["expires"] <= time.time()
        or (task is not None and row["task"] != task)
    ):
        message = "Challenge expired, used or invalid"
        if task is not None:
            message += ". Request a new challenge."
        raise ChallengeConflict(message)
    return row
