"""Capture-time episodes with time-based sliding windows and hysteresis closure."""
import json
import time
from uuid import uuid4
from core.outbox import connect, write

OBJECT_TYPES = frozenset({"cell_phone", "book", "laptop"})
VIDEO_TYPES = frozenset({
    "face_missing", "multiple_faces", "extra_person", "looking_down",
    "looking_away_left", "looking_away_right", "cell_phone", "book", "laptop",
    "analysis_unavailable", "camera_off_center",
})


def _rules(kind: str, sample_interval: int, identity_interval: int):
    step = max(1, int(sample_interval or 1))
    id_step = max(15, int(identity_interval or 60))
    if kind == "voice_activity":
        return 2, 25, 0, 20, 25
    if kind == "identity_uncertain":
        return 2, max(90, 2 * id_step + 30), 0, max(id_step + 15, 75), max(150, 2 * id_step + 45)
    if kind == "analysis_unavailable":
        return 3, max(15, 5 * step), 10, max(10, 2 * step), max(12, 3 * step)
    if kind in OBJECT_TYPES:
        return 3, max(6, 5 * step), 2, max(10, 2 * step), max(12, 3 * step)
    return 4, max(6, 5 * step), 2, max(10, 2 * step), max(12, 3 * step)


def advance(state, candidates, evaluated, capture_time, unknown=(), sample_interval=1, identity_interval=60):
    """Pure reducer; emits initial, periodic and closing updates with one event id."""
    updates = []
    watermarks = state.setdefault("_watermarks", {})
    for kind in set(evaluated) | set(unknown):
        if capture_time < watermarks.get(kind, -1) or (capture_time == watermarks.get(kind, -1) and kind not in unknown):
            continue
        watermarks[kind] = capture_time
        if kind == "camera_off_center":
            if kind in unknown:
                continue
            candidate = candidates.get(kind)
            if candidate is not None and not state.get("_camera_off_center_sent"):
                state["_camera_off_center_sent"] = True
                entry = {
                    "id": str(uuid4()), "start": capture_time, "seen": capture_time,
                    "count": 1, "sent": True, "revision": 0, "candidate": candidate,
                }
                updates.append(event(kind, entry, "observed"))
            continue

        old = state.get(kind)
        if kind in unknown:
            if old and old.get("sent"):
                updates.append(event(kind, old, "coverage_gap"))
            state.pop(kind, None)
            continue

        required_hits, window, min_duration, close_quiet, gap_limit = _rules(
            kind, sample_interval, identity_interval
        )
        candidate = candidates.get(kind)

        if old and capture_time - old.get("last_eval", old["seen"]) > gap_limit:
            if old.get("sent"):
                updates.append(event(kind, old, "coverage_gap"))
            state.pop(kind, None)
            old = None

        if old and old.get("sent"):
            if candidate is None:
                if capture_time - old["seen"] >= close_quiet:
                    updates.append(event(kind, old, "ended"))
                    state.pop(kind, None)
                else:
                    old["last_eval"] = capture_time
                continue
            old.update(
                seen=capture_time,
                last_eval=capture_time,
                count=old["count"] + 1,
                candidate=candidate,
            )
            if capture_time - old["published"] >= 15:
                old["published"] = capture_time
                updates.append(event(kind, old, "observed"))
            continue

        if old is None:
            if candidate is None:
                continue
            old = state[kind] = {
                "id": str(uuid4()),
                "start": capture_time,
                "seen": capture_time,
                "last_eval": capture_time,
                "count": 0,
                "hits": [],
                "sent": False,
                "revision": 0,
            }

        hits = [t for t in old.get("hits", []) if capture_time - t <= window]
        old["last_eval"] = capture_time
        if candidate is None:
            if not hits:
                state.pop(kind, None)
                continue
            old["hits"] = hits
            old["start"] = hits[0]
            old["count"] = len(hits)
            continue

        hits.append(capture_time)
        old["hits"] = hits
        old["start"] = hits[0]
        old["seen"] = capture_time
        old["count"] = len(hits)
        old["candidate"] = candidate
        duration = capture_time - old["start"]
        if len(hits) >= required_hits and duration >= min_duration:
            old["sent"] = True
            old["published"] = capture_time
            old.pop("hits", None)
            updates.append(event(kind, old, "observed"))
    return updates


def event(kind, state, status):
    state["revision"] += 1
    return {**state["candidate"], "type": kind, "event_id": state["id"],
            "relative_ts": int(state["start"]),
            "metadata": {**state["candidate"].get("metadata", {}), "review_required": True,
                "episode": {"revision": state["revision"], "start": state["start"],
                            "last_observed": state["seen"], "samples": state["count"], "status": status}}}


def read_session_meta(session):
    """Read compact baseline and identity-coverage metadata without modifying state."""
    with connect() as db:
        row = db.execute("SELECT state FROM episodes WHERE session=?", (session,)).fetchone()
    if not row:
        return {}, {}
    state = json.loads(row[0])
    return state.get("_pose_baseline") or {}, state.get("_identity_coverage") or {}


def observe(
    session,
    observations,
    capture_time,
    evaluated=VIDEO_TYPES,
    unknown=(),
    evidence_writer=None,
    sample_interval=1,
    identity_interval=60,
    state_updater=None,
    identity_receipt=None,
):
    # Separate domain keys prevent video from erasing audio/identity histories.
    def persist(db):
        row = db.execute("SELECT state FROM episodes WHERE session=?", (session,)).fetchone()
        state = json.loads(row[0]) if row else {}
        if state_updater is not None:
            state_updater(state)
        candidates = {}
        for value in observations:
            kind = value["type"]
            if kind not in candidates or value.get("confidence", 0) > candidates[kind].get("confidence", 0):
                candidates[kind] = value
        updates = advance(
            state, candidates, evaluated, capture_time, unknown,
            sample_interval=sample_interval, identity_interval=identity_interval,
        )
        # Episode state and its latest delivery payload commit together. A crash
        # cannot mark an episode published without putting it in the outbox.
        for update in updates:
            url = evidence_writer(update) if evidence_writer else None
            payload = {"eventId": update["event_id"], "examSessionId": session,
                       "violationType": update["type"], "confidence": update.get("confidence", 0),
                       "relativeTimestampSeconds": int(update["metadata"].get("window_start", update["relative_ts"])),
                       "evidenceUrl": url, "metadata": json.dumps(update["metadata"])}
            db.execute("INSERT INTO outbox(id,payload) VALUES (?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload, attempts=0, next_try=0, error=NULL, dead=0", (update["event_id"], json.dumps(payload)))
        if identity_receipt is not None:
            key = f"identity:{session}:{identity_receipt['identityChecks']}"
            db.execute("INSERT INTO outbox(id,payload) VALUES (?,?)",
                       (key, json.dumps({**identity_receipt, "examSessionId": session})))
        db.execute("INSERT OR REPLACE INTO episodes VALUES (?,?,?)", (session, json.dumps(state), time.time()))
        db.execute("DELETE FROM episodes WHERE touched<?", (time.time() - 86400,))
        return updates
    return write(persist)


def face_observations(face):
    reason = face.get("quality_reason")
    if reason and reason not in ("no_face", "multiple_faces"):
        return [{"type": "analysis_unavailable", "confidence": 0.0,
                 "metadata": {"reason": reason, "desc": "Якість кадру недостатня для перевірки обличчя. Це технічний стан, не порушення."}}]
    return face.get("violations", [])
