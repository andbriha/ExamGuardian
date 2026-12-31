"""A completed challenge stays in the lobby until a fresh match after opening."""

import hashlib
import json
import os
from pathlib import Path
import time

from core.face_alignment import alignment_for, compare_frame
from core.pose_coordinates import identity_pose_ready
from core.challenges import frontal
from core.verification_store import state_connection
from .admission import issue_admission
from .challenges import active, ChallengeConflict, STATE_PATH


def check_presence(row, frame, identity, liveness, exam_open):
    now = time.time()
    state = json.loads(row["motion"])
    if now - state["last_seen"] > 35:
        raise ChallengeConflict("Presence expired. Verify again.")
    pose = liveness.analyze_continuous(frame)
    if not pose.get("has_face") or pose.get("quality_reason") or not identity_pose_ready(pose) or not frontal(pose):
        return {"verified": False, "stage": "lobby", "reason": "face_forward"}

    # Cheap presence samples between periodic identity checks. Never reuse a
    # pre-start match to issue the token, even if it was only seconds ago.
    if exam_open or now - state["matched"] >= 60:
        photo = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references" / (row["id"] + ".jpg")
        if not photo.is_file() or not compare_frame(identity, photo.read_bytes(), frame, True, alignment_for(pose)).get("match"):
            raise ChallengeConflict("Identity could not be confirmed. Verify again.")
        state["matched"] = now

    state["last_seen"] = time.time()
    with state_connection(STATE_PATH) as db:
        db.execute("BEGIN IMMEDIATE")
        current = active(row["id"], row["student"], "lobby", db)
        if current["motion"] != row["motion"]:
            raise ChallengeConflict("Waiting room check changed.")
        inserted = db.execute("INSERT OR IGNORE INTO challenge_frames VALUES (?,?)",
                              (row["id"], hashlib.sha256(frame).hexdigest()))
        if not inserted.rowcount:
            return {"verified": False, "stage": "lobby", "reason": "face_forward"}
        db.execute("UPDATE challenges SET motion=?, used=? WHERE id=?",
                   (json.dumps(state), int(exam_open), row["id"]))
        if exam_open:
            token = issue_admission(row["student"], row["exam"], row["id"], time.time(), row)
            return {"verified": True, "stage": "ok", "reason": "Passed", "admission_token": token}
    return {"verified": False, "stage": "lobby", "reason": "waiting"}
