"""Evaluate a camera sample, then commit only if the challenge still matches."""

import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import time

from core.face_alignment import alignment_for, compare_frame
from core.pose_coordinates import identity_pose_ready
from core.challenges import advance, frontal
from core.verification_store import state_connection
from .admission import issue_admission
from .challenges import ChallengeConflict, STATE_PATH, ensure_state


def check_frame(row, cur_bytes, identity, liveness, started):
    challenge_id = row["id"]
    task = row["task"]
    frame_hash = hashlib.sha256(cur_bytes).hexdigest()
    photo = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references" / (challenge_id + ".jpg")
    if not photo.is_file():
        return {
            "verified": False,
            "stage": "identity",
            "reason": "no_photo_on_server",
            "identity_confirmed": False,
        }
    pose = liveness.analyze_continuous(cur_bytes)
    quality = pose.get("quality_reason") or (None if pose.get("has_face") else "no_face")
    # Identity and passive anti-spoofing bracket a short, continuous motion
    # window. Intermediate frames run only the fast landmark/quality pipeline.
    now = time.time()
    previous_motion = row["motion"] or "{}"
    state = json.loads(previous_motion)
    continuous = now - state.get("last_seen", now) <= 5
    anchored = state.get("live_until", 0) > now and continuous
    if not continuous:
        state = {}
    pose_ready = identity_pose_ready(pose)
    neutral = pose_ready and frontal(pose, task)
    if quality:
        result = {"match": False, "reason": quality}
    elif not pose_ready or (not anchored and not neutral):
        result = {"match": False, "reason": "look_forward_first"}
    elif anchored:
        result = {"match": True, "cached_anchor": True}
    else:
        result = compare_frame(identity, photo.read_bytes(), cur_bytes, True, alignment_for(pose))
    response = {
        "verified": False,
        "stage": "quality" if quality else "identity",
        "reason": result.get("reason") or "face_mismatch",
        "id_distance": result.get("distance"),
        "identity_confirmed": result.get("match", False),
        "identity_checkpoint": not anchored and not quality and neutral,
    }
    if response["reason"] == "look_forward_first":
        response["stage"] = "liveness"
    now = time.time()
    complete = False
    if result.get("match"):
        if not anchored:
            # A refreshed identity checkpoint need not erase a continuously
            # observed gesture. Face loss and identity failure still clear it.
            state.update(live_until=now + 30, anchor_id=secrets.token_hex(8), last_seen=now)
        complete, reason = advance(state, task, pose, now)
        if task == "say_phrase" and "baseline" in state:
            complete = bool(row["speech_passed"] and neutral and result.get("match"))
            reason = "confirm_live_face" if row["speech_passed"] else "say_phrase"
        response.update(stage="liveness", reason=reason)
        if complete:
            response["identity_checkpoint"] = True
            final = (
                result
                if not anchored
                else compare_frame(identity, photo.read_bytes(), cur_bytes, True, alignment_for(pose))
            )
            response["id_distance"] = final.get("distance")
            if not final.get("match"):
                complete = False
                response.update(reason="confirm_live_face", identity_confirmed=False)
                if final.get("reason") != "spoof_suspected":
                    # Preserve the completed movement while retrying a frontal
                    # checkpoint. Admission still requires a fresh live match.
                    state.setdefault("confirm_since", now)
                    if now - state["confirm_since"] > 15:
                        state = {}
                        response.update(stage="identity", reason=final.get("reason") or "face_mismatch")
            else:
                state.update(live_until=time.time() + 30, last_seen=time.time())
                state.pop("confirm_since", None)
    else:
        # Short blur/exposure fluctuations pause, never advance, a gesture.
        if continuous and "baseline" in state and result.get("reason") == "look_forward_first":
            state["last_seen"] = now
            response.update(stage="liveness", reason="refresh_identity")
        elif anchored and "baseline" in state and quality in ("too_blurry", "too_dark", "too_bright"):
            state.setdefault("quality_since", now)
            if now - state["quality_since"] > 2:
                state = {}
            if state:
                response.update(stage="liveness", reason="quality_paused")
        else:
            state = {}
    if not quality:
        state.pop("quality_since", None)
        if state and result.get("match"):
            # Inference time is not a camera interruption. The next fresh
            # frame has five seconds after this response to maintain continuity.
            state["last_seen"] = time.time()
    if complete and state.get("live_until", 0) <= time.time():
        complete = False
        state = {}
        response.update(reason="look_forward_first", identity_confirmed=False)
    response["processing_ms"] = round((time.perf_counter() - started) * 1000, 1)
    return _commit(challenge_id, task, frame_hash, previous_motion, state, complete, response, now)


def _commit(challenge_id, task, frame_hash, previous_motion, state, complete, response, now):
    with state_connection(STATE_PATH) as db:
        db.row_factory = sqlite3.Row
        db.execute("BEGIN IMMEDIATE")
        ensure_state(db)
        # Reload after inference: another worker may have advanced/consumed this challenge.
        row = db.execute("SELECT * FROM challenges WHERE id=?", (challenge_id,)).fetchone()
        if (
            not row
            or row["used"]
            or row["expires"] < time.time()
            or row["task"] != task
            or (row["motion"] or "{}") != previous_motion
        ):
            raise ChallengeConflict("Challenge changed or expired. Request a new challenge.")
        inserted = db.execute(
            "INSERT OR IGNORE INTO challenge_frames VALUES (?,?)", (challenge_id, frame_hash)
        )
        if not inserted.rowcount:
            response.update(stage="liveness", reason="fresh_frame_required")
            return response
        sequence = json.loads(row["sequence"]) if row["sequence"] else [task]
        response.update(step=row["step"] + 1, total_steps=len(sequence))
        db.execute("UPDATE challenges SET motion=? WHERE id=?", (json.dumps(state), challenge_id))
        if not state:
            db.execute(
                "UPDATE challenges SET speech_passed=0,audio_buffer=NULL WHERE id=?", (challenge_id,)
            )
        if not complete:
            return response
        step = row["step"] + 1
        if step < len(sequence):
            # The successful final checkpoint is also the next task's anchor.
            # Calibrate the next gesture separately, without repeating identity.
            next_state = {
                "live_until": state["live_until"],
                "last_seen": time.time(),
                "anchor_id": state.get("anchor_id"),
            }
            db.execute(
                "UPDATE challenges SET step=?,task=?,motion=?,speech_passed=0,audio_buffer=NULL,audio_at=0 WHERE id=?",
                (step, sequence[step], json.dumps(next_state), challenge_id),
            )
            response.update(
                reason="next_action",
                next_task=sequence[step],
                step=step + 1,
                phrase=row["phrase"] if sequence[step] == "say_phrase" else None,
            )
            return response
        if row["lobby_start"] is not None:
            # Extend only the completed challenge, never the lifetime of an admission.
            seen = time.time()
            db.execute(
                "UPDATE challenges SET task='lobby', motion=?, expires=?, audio_buffer=NULL WHERE id=?",
                (json.dumps({"last_seen": seen, "matched": seen}), row["lobby_start"] + 240, challenge_id),
            )
            return {**response, "stage": "lobby", "reason": "waiting", "next_task": "lobby"}
        db.execute("UPDATE challenges SET used=1,audio_buffer=NULL WHERE id=? AND used=0", (challenge_id,))
    admission = issue_admission(row["student"], row["exam"], challenge_id, now, row)
    return {**response, "verified": True, "stage": "ok", "reason": "Passed", "admission_token": admission}
