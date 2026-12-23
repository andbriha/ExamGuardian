"""Durable, idempotent delivery of observations. Failed deliveries stay visible."""
from contextlib import contextmanager
import asyncio
import json
import logging
import os
import sqlite3
import threading
import time
from pathlib import Path
import httpx
from core.config import settings

logger = logging.getLogger(__name__)
STATE_PATH = Path(os.environ.get("OBSERVATION_STATE_PATH", "state/observations.sqlite3"))
STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
_WAL_MIN_SQLITE = (3, 51, 3)
_init_lock = threading.Lock()
_initialized_paths: set[tuple[str, int, int]] = set()


def _wal_supported(version_info=None) -> bool:
    return (version_info or sqlite3.sqlite_version_info) >= _WAL_MIN_SQLITE


@contextmanager
def connect():
    db = sqlite3.connect(STATE_PATH, timeout=10)
    try:
        db.execute("PRAGMA busy_timeout=10000")
        if _wal_supported():
            db.execute("PRAGMA journal_mode=WAL")
        resolved = str(STATE_PATH.resolve())
        stat = STATE_PATH.stat() if STATE_PATH.exists() else None
        key = (resolved, stat.st_dev if stat else 0, stat.st_ino if stat else 0)
        needs_init = False
        if key not in _initialized_paths:
            needs_init = True
        if needs_init:
            with _init_lock:
                if key not in _initialized_paths:
                    db.execute("CREATE TABLE IF NOT EXISTS outbox (id TEXT PRIMARY KEY, payload TEXT, attempts INTEGER DEFAULT 0, next_try REAL DEFAULT 0, error TEXT, dead INTEGER DEFAULT 0)")
                    db.execute("CREATE TABLE IF NOT EXISTS streaks (session INTEGER, kind TEXT, count INTEGER, last_seen REAL, last_sent REAL, PRIMARY KEY(session,kind))")
                    db.execute("CREATE TABLE IF NOT EXISTS episodes (session INTEGER PRIMARY KEY, state TEXT, touched REAL)")
                    db.execute("CREATE TABLE IF NOT EXISTS audio_windows (session INTEGER PRIMARY KEY, pcm BLOB, rate INTEGER, end REAL, touched REAL)")
                    stat = STATE_PATH.stat() if STATE_PATH.exists() else None
                    key = (resolved, stat.st_dev if stat else 0, stat.st_ino if stat else 0)
                    _initialized_paths.add(key)
        with db:
            yield db
    finally:
        db.close()

def enqueue(event_id: str, payload: dict):
    with connect() as db:
        db.execute("INSERT INTO outbox(id,payload) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, attempts=0, next_try=0, error=NULL, dead=0", (event_id, json.dumps(payload)))

def should_emit(session: int, kind: str, min_interval: float = 15.0, now: float | None = None) -> bool:
    current = float(now) if now is not None else time.time()
    with connect() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT count,last_seen,last_sent FROM streaks WHERE session=? AND kind=?", (session,kind)).fetchone()
        count = row[0]+1 if row and current-row[1] < 3 else 1
        last_sent = row[2] if row else None
        ready = count >= (3 if kind.startswith("looking_") or kind == "face_missing" else 1) and (last_sent is None or current-last_sent > min_interval)
        db.execute("INSERT OR REPLACE INTO streaks VALUES (?,?,?,?,?)", (session,kind,count,current,current if ready else (last_sent or 0.0)))
        db.execute("DELETE FROM streaks WHERE last_seen < ?", (current-3600,))
    return ready


def reschedule_emit(
    session: int,
    kind: str,
    retry_after: float = 3.0,
    min_interval: float = 15.0,
    now: float | None = None,
) -> None:
    """Allow an inconclusive biometric crop miss to retry after `retry_after`s instead of losing a full 60s window."""
    current = float(now) if now is not None else time.time()
    target_last_sent = current - max(0.0, float(min_interval) - float(retry_after))
    with connect() as db:
        db.execute("UPDATE streaks SET last_sent=? WHERE session=? AND kind=?", (target_last_sent, session, kind))

def _pending():
    with connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='audio_windows'").fetchone():
            db.execute("DELETE FROM audio_windows WHERE touched<?", (time.time() - 60,))
        return db.execute(
            "SELECT id,payload,attempts FROM outbox WHERE dead=0 AND next_try<=? ORDER BY next_try LIMIT 20",
            (time.time(),)
        ).fetchall()


def _record_result(event_id, payload, attempts, error, dead):
    # An episode can change while the HTTP request is in flight.
    with connect() as db:
        if error is None:
            db.execute("DELETE FROM outbox WHERE id=? AND payload=?", (event_id, payload))
        else:
            retry = time.time() + min(60, 2 ** min(attempts, 6))
            db.execute("UPDATE outbox SET attempts=?,next_try=?,error=?,dead=? WHERE id=? AND payload=?",
                       (attempts + 1, retry, error, int(dead), event_id, payload))


async def deliver_batch(client):
    for event_id, payload, attempts in await asyncio.to_thread(_pending):
        error, dead = None, False
        try:
            body = json.loads(payload)
        except (ValueError, TypeError):
            error, dead = "Invalid observation JSON", True
        else:
            try:
                response = await client.post(settings.core_api_url, json=body,
                                             headers={"X-Api-Key": settings.ai_api_key})
                if response.status_code >= 300:
                    error = f"HTTP {response.status_code}"
                    dead = response.status_code in (400, 401, 403, 404, 422)
            except httpx.HTTPError as exc:
                error = type(exc).__name__
        await asyncio.to_thread(_record_result, event_id, payload, attempts, error, dead)
        if error:
            logger.warning("Observation %s delivery failed: %s", event_id, error)


async def delivery_loop():
    async with httpx.AsyncClient(timeout=10) as client:
        while True:
            try:
                await deliver_batch(client)
            except sqlite3.OperationalError:
                # The row remains durable, even when the acknowledgement could not be saved.
                logger.exception("Observation storage unavailable, retrying delivery")
            await asyncio.sleep(1)


def status():
    with connect() as db:
        pending, failed = db.execute(
            "SELECT COUNT(*) FILTER (WHERE dead=0), COUNT(*) FILTER (WHERE dead=1) FROM outbox"
        ).fetchone()
    return {"pending": pending, "failed": failed}
