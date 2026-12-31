import time

import cv2
import numpy as np
from core.config import settings
from core.episodes import observe, read_session_meta, face_observations, VIDEO_TYPES
from core.observation_policy import apply_policy
from core.outbox import reschedule_emit, should_emit
from core.face_alignment import alignment_for
from core.pose_coordinates import evaluate_baseline_pose, frontal_relative, identity_pose_ready, update_pose_baseline
from core.video.identity import IdentitySample, INCONCLUSIVE, apply_match, compare
from core.video.storage import FrameStorage
from models.gaze import gaze_features


class InvalidFrame(ValueError):
    """The uploaded bytes cannot be used as a camera frame."""


def decode_frame(contents):
    try:
        image = cv2.imdecode(np.frombuffer(contents, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        raise InvalidFrame("Invalid image dimensions") from exc
    if image is None or max(image.shape[:2]) > 4096:
        raise InvalidFrame("Invalid image")
    return image


def _identity_interval(relative_ts: int, sample_interval: int) -> int:
    if relative_ts < settings.identity_check_warmup_seconds:
        return settings.identity_check_warmup_interval_seconds
    if sample_interval >= 3:
        return max(settings.identity_check_interval_seconds, 120)
    return settings.identity_check_interval_seconds


def process_frame(contents, session, session_id, relative_ts, liveness, detector, identity, faces, sample_interval=1, virtual_now=None, identity_queue=None):
    """Keep codecs, model inference, SQLite and file I/O off the event loop."""
    policy = session.get("proctoring", {})
    if policy.get("faceCamera", "RecordAndAnalyze") != "RecordAndAnalyze":
        return {"status": "disabled"}
    match_identity = policy.get("identity", "VerifiedProfile") == "VerifiedProfile"
    decoded = decode_frame(contents)
    storage = FrameStorage(decoded)

    # Both models read the same BGR array. Join before writing any evidence,
    # even on failure, so the next frame cannot overlap this model call.
    face = faces.submit(liveness.analyze_continuous, decoded)
    try:
        objects = detector.detect(decoded)
    finally:
        face_analysis = face.result()

    violations: list[dict] = []
    quality_reason = face_analysis.get("quality_reason")
    has_clean_face = quality_reason is None and bool(face_analysis.get("has_face"))
    baseline_state, coverage_state = read_session_meta(session_id)
    coverage = {
        "checks": int(coverage_state.get("checks", 0)),
        "matches": int(coverage_state.get("matches", 0)),
        "reference_missing": int(coverage_state.get("reference_missing", 0)),
        "mismatches": int(coverage_state.get("mismatches", 0)),
        "last_verified_ts": coverage_state.get("last_verified_ts"),
        "skipped_non_frontal": int(coverage_state.get("skipped_non_frontal", 0)),
        "non_frontal_streak": int(coverage_state.get("non_frontal_streak", 0)),
        "face_frames": int(coverage_state.get("face_frames", 0)),
    }

    # 1. Face / baseline-relative head pose observations
    if has_clean_face:
        yaw = float(face_analysis.get("yaw", 0.0) or 0.0)
        pitch = float(face_analysis.get("pitch", 0.0) or 0.0)
        baseline_state = update_pose_baseline(
            baseline_state, yaw, pitch, relative_ts,
            base_yaw=settings.yaw_threshold, base_pitch=settings.pitch_threshold,
        )
        non_pose = [v for v in face_analysis.get("violations", []) if not v["type"].startswith("looking_")]
        violations.extend(non_pose)
        if session.get("flagHeadMovement", True):
            violations.extend(evaluate_baseline_pose(yaw, pitch, baseline_state))
    else:
        violations.extend(face_observations(face_analysis))

    # 2. Object violations: phone, additional person, etc
    for obj_v in objects.get("violations", []):
        v_type = obj_v["type"]
        if v_type == "cell phone":
            v_type = "cell_phone"

        violations.append({
            "type": v_type,
            "confidence": obj_v.get("confidence", 1.0),
            "metadata": {"desc": f"Object detected: {obj_v['type']}. Review the context.",
                         "bbox": obj_v.get("bbox"), "source": "object_detector",
                         "rule": "object_not_allowed" if v_type in ("cell_phone", "book", "laptop") else "review_context"}
        })

    violations = apply_policy(violations, session)
    # Periodic identity matching is separate from face presence.
    evaluated = set(VIDEO_TYPES)
    unknown = set()
    if quality_reason not in (None, "no_face", "multiple_faces"):
        unknown = {"face_missing", "multiple_faces", "looking_down", "looking_away_left",
                   "looking_away_right", "camera_off_center", "identity_uncertain"}
        evaluated -= unknown
        if identity_queue is not None:
            unknown.discard("identity_uncertain")  # Only the identity worker advances its watermark.

    eligible = is_frontal = False
    id_interval = _identity_interval(relative_ts, sample_interval)
    identity_checked = False
    identity_verified = False
    if not match_identity:
        evaluated.discard("identity_uncertain")
        unknown.discard("identity_uncertain")
    if match_identity and has_clean_face:
        coverage["face_frames"] += 1
        yaw0 = float(baseline_state.get("yaw0", 0.0)) if baseline_state.get("ready") else 0.0
        pose_ready = identity_pose_ready(face_analysis)
        is_frontal = pose_ready and frontal_relative(face_analysis, yaw0)
        if not is_frontal:
            coverage["skipped_non_frontal"] += 1
            coverage["non_frontal_streak"] += 1
        else:
            coverage["non_frontal_streak"] = 0

        starved_sec = coverage["non_frontal_streak"] * max(1, int(sample_interval or 1))
        starvation_fallback = (
            not is_frontal
            and starved_sec >= min(15, max(6, id_interval // 2))
            and abs(float(face_analysis.get("yaw", 0.0) or 0.0)) < 0.42
        )
        eligible = pose_ready and (is_frontal or starvation_fallback)
        if eligible and identity_queue is None:
            # Offline scripts advance a virtual clock and consume the result inline.
            if should_emit(session_id, "identity_check", min_interval=id_interval, now=virtual_now):
                coverage["non_frontal_streak"] = 0
                ref_bytes = (
                    storage.read_reference(session.get("referenceId"))
                    if virtual_now is None
                    else storage.read_reference(session.get("referenceId"), now=virtual_now)
                )
                identity_checked = ref_bytes is not None
                match = compare(identity, ref_bytes, decoded, alignment_for(face_analysis))
                violations.extend(apply_match(coverage, match, relative_ts))
                identity_verified = bool(match.get("match"))
                if match.get("reason") in INCONCLUSIVE:
                    reschedule_emit(session_id, "identity_check", retry_after=3.0,
                                    min_interval=id_interval, now=virtual_now)
                else:
                    evaluated.add("identity_uncertain")

    def update_meta(state):
        state["_pose_baseline"] = baseline_state
        if not match_identity:
            return
        if identity_queue is None:
            state["_identity_coverage"] = coverage
            return
        # The comparison worker may have committed since read_session_meta().
        current = state.setdefault("_identity_coverage", {})
        current["face_frames"] = current.get("face_frames", 0) + int(has_clean_face)
        current["non_frontal_streak"] = coverage["non_frontal_streak"]
        if has_clean_face and not is_frontal:
            current["skipped_non_frontal"] = current.get("skipped_non_frontal", 0) + 1
        coverage.update(current)

    storage.save_preview(session_id)
    episodes = observe(
        session_id, violations, relative_ts, evaluated, unknown, storage.save_evidence,
        sample_interval=sample_interval, identity_interval=id_interval, state_updater=update_meta,
    )

    if identity_queue is not None and has_clean_face and eligible:
        delay = 3 if coverage.get("retry") else id_interval
        if time.time() - coverage.get("last_check_at", 0) >= delay:
            identity_queue.submit(IdentitySample(
                session_id, relative_ts, id_interval, session["studentId"], session.get("referenceId"),
                session["serverTimeUtc"], contents, alignment_for(face_analysis),
            ), identity)

    return {
        "violation": len(episodes) > 0,
        "violations": episodes,
        "eyes": gaze_features(face_analysis) if session.get("estimateGaze") else None,
        "person_count": objects.get("person_count", 0),
        "has_face": face_analysis.get("has_face", False),
        "yaw": face_analysis.get("yaw", 0.0),
        "pitch": face_analysis.get("pitch", 0.0),
        "relative_ts": relative_ts,
        "identity_coverage": coverage,
        "identity_checked": identity_checked,
        "identity_verified": identity_verified,
        "status": "processed",
    }
