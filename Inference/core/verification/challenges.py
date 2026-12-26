"""Persist challenge state and keep the reference image fixed for each challenge."""

import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from core.verification_store import state_connection


class ChallengeConflict(Exception):
    pass


STATE_PATH = Path(os.environ.get("VERIFICATION_STATE_PATH", "state/verification.sqlite3"))
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
with state_connection(STATE_PATH, timeout=5) as db:
    db.execute("BEGIN IMMEDIATE")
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


def create(student_id, exam_id, sequence, phrase, lobby_start=None, login_session=None):
    challenge_id, task = secrets.token_urlsafe(32), sequence[0]
    expires = time.time() + 240
    images = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images"))
    photo = images / (student_id + ".jpg")
    references = images / "references"
    references.mkdir(parents=True, exist_ok=True)
    if photo.is_file():
        (references / (challenge_id + ".jpg")).write_bytes(photo.read_bytes())
    with state_connection(STATE_PATH) as db:
        expired = db.execute("SELECT id FROM challenges WHERE expires < ?", (time.time() - 300,)).fetchall()
        for (old_id,) in expired:
            (references / (old_id + ".jpg")).unlink(missing_ok=True)
            db.execute("DELETE FROM challenge_frames WHERE challenge=?", (old_id,))
        db.execute("DELETE FROM challenges WHERE expires < ?", (time.time() - 300,))
        prior = db.execute("SELECT id FROM challenges WHERE student=? AND used=0", (student_id,)).fetchall()
        for (old_id,) in prior:
            (references / (old_id + ".jpg")).unlink(missing_ok=True)
            db.execute("DELETE FROM challenge_frames WHERE challenge=?", (old_id,))
        db.execute("DELETE FROM challenges WHERE student=? AND used=0", (student_id,))
        db.execute(
            "INSERT INTO challenges (id,student,exam,task,expires,sequence,phrase,lobby_start,login_session) VALUES (?,?,?,?,?,?,?,?,?)",
            (challenge_id, student_id, exam_id, task, expires, json.dumps(sequence), phrase, lobby_start, login_session),
        )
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
