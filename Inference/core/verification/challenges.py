"""Persist challenge state and keep the reference image fixed for each challenge."""

import asyncio
import json
import logging
import os
from pathlib import Path
import re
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
        "policy_version": "INTEGER",
        "verify_speech": "INTEGER DEFAULT 1",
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


def initialize_state(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with state_connection(path, timeout=5) as db:
        db.execute("BEGIN IMMEDIATE")
        _ensure_tables(db)


def ensure_state(db):
    """Recover after the verification file was replaced while the service was running."""
    count = db.execute("""SELECT count(*) FROM sqlite_master WHERE type='table'
                          AND name IN ('challenges', 'challenge_frames', 'reference_cleanup')""").fetchone()[0]
    if count != 3:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        _ensure_tables(db)


initialize_state(STATE_PATH)


# An issued admission can start an 8-hour attempt, plus a reconnect decision
# and extension. Only retain a cleanup key, never the challenge or audio.
_REFERENCE_GRACE = 9 * 3600


def _expire(db, references, now):
    ensure_state(db)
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
    if not key or not re.fullmatch(r"[A-Za-z0-9_-]+", key) or not path.is_file():
        return None
    try:
        # Core owns the lifetime of approved manual photos. Development tokens have no photo.
        if re.fullmatch(r"manual_[0-9a-f]{32}", key):
            return path.read_bytes()
        with state_connection(STATE_PATH, timeout=.5) as db:
            ensure_state(db)
            current = time.time() if now is None else float(now)
            row = db.execute("""
                SELECT delete_after FROM reference_cleanup WHERE id=?
                UNION ALL
                SELECT expires + ? FROM challenges WHERE id=? AND used=1
                LIMIT 1
            """, (key, _REFERENCE_GRACE, key)).fetchone()
            if not row or row[0] <= current:
                return None
            # Only take a write lock near expiry. Never shorten a concurrent renewal.
            if row[0] < current + 2 * 3600:
                db.execute("""
                    INSERT OR IGNORE INTO reference_cleanup
                    SELECT id, expires + ? FROM challenges WHERE id=? AND used=1
                """, (_REFERENCE_GRACE, key))
                renewed = db.execute("""
                    UPDATE reference_cleanup SET delete_after = max(delete_after, ?)
                    WHERE id=? AND delete_after > ?
                """, (current + 2 * 3600, key, current))
                if not renewed.rowcount:
                    return None
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _remove_orphaned_photos(db, references, now):
    # Only automatic check-ins use 32-byte URL-safe tokens. Leave Core-owned files alone.
    for path in references.glob("*.jpg"):
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", path.stem):
            continue
        try:
            if path.stat().st_mtime > now - _REFERENCE_GRACE:
                continue
            registered = db.execute("""
                SELECT 1 FROM challenges WHERE id=?
                UNION ALL SELECT 1 FROM reference_cleanup WHERE id=?
            """, (path.stem, path.stem)).fetchone()
            if not registered:
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass


def cleanup_expired(now):
    references = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references"
    with state_connection(STATE_PATH, timeout=5) as db:
        db.execute("BEGIN IMMEDIATE")
        _expire(db, references, now)
    # A lost state file must not leave untracked portraits on disk indefinitely.
    # Do directory I/O outside the writer transaction and only in the background.
    with state_connection(STATE_PATH, timeout=5) as db:
        _remove_orphaned_photos(db, references, now)


async def cleanup_loop():
    # Also expire abandoned check-ins when no further students arrive.
    while True:
        try:
            await asyncio.to_thread(cleanup_expired, time.time())
        except Exception:
            logging.getLogger(__name__).exception("Could not clean up expired verification data")
        await asyncio.sleep(300)


def create(student_id, exam_id, sequence, phrase, lobby_start=None, login_session=None, policy_version=None, verify_speech=True):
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
            "INSERT INTO challenges (id,student,exam,task,expires,sequence,phrase,lobby_start,login_session,policy_version,verify_speech) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (challenge_id, student_id, exam_id, task, expires, json.dumps(sequence), phrase, lobby_start, login_session, policy_version, int(verify_speech)),
        )
        if photo.is_file():
            (references / (challenge_id + ".jpg")).write_bytes(photo.read_bytes())
    return challenge_id, expires


def active(challenge_id, student_id, task=None, connection=None):
    if connection is None:
        with state_connection(STATE_PATH) as db:
            return active(challenge_id, student_id, task, db)
    ensure_state(connection)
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
