import cv2
import numpy as np
from core.config import settings
from core.episodes import observe, read_session_meta, face_observations, VIDEO_TYPES
from core.observation_policy import apply_policy
from core.outbox import reschedule_emit, should_emit
from core.pose_coordinates import evaluate_baseline_pose, frontal_relative, update_pose_baseline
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


def process_frame(contents, session, session_id, relative_ts, liveness, detector, identity, faces, sample_interval=1, virtual_now=None):
    """Keep codecs, model inference, SQLite and file I/O off the event loop."""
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

    id_interval = _identity_interval(relative_ts, sample_interval)
    identity_checked = False
    identity_verified = False
    if has_clean_face:
        coverage["face_frames"] += 1
        yaw0 = float(baseline_state.get("yaw0", 0.0)) if baseline_state.get("ready") else 0.0
        is_frontal = frontal_relative(face_analysis, yaw0)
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
        if is_frontal or starvation_fallback:
            if should_emit(session_id, "identity_check", min_interval=id_interval, now=virtual_now):
                coverage["non_frontal_streak"] = 0
                evaluated.add("identity_uncertain")
                identity_checked = True
                coverage["checks"] += 1
                reference = storage.read_reference(session.get("referenceId"))
                # Gate/Lobby runs passive MiniFASNet (`check_spoof=True`) on high-quality verification frames;
                # periodic mid-exam seat-swap checks compare Facenet512 embeddings without recompression spoof FPs.
                match = (identity.compare(reference, decoded, False) if reference is not None
                         else {"match": False, "reason": "reference_missing"})
                reason = match.get("reason")
                if match.get("match"):
                    identity_verified = True
                    coverage["matches"] += 1
                    coverage["last_verified_ts"] = int(relative_ts)
                elif reason in ("no_face_in_frame", "face_too_small", "identity_unavailable"):
                    # OpenCV Haar crop miss on a MediaPipe-confirmed face is inconclusive: retry in ~3s instead of
                    # either falsely accusing an honest student or letting an impostor skip a 60s check window.
                    evaluated.discard("identity_uncertain")
                    coverage["skipped_non_frontal"] += 1
                    reschedule_emit(
                        session_id, "identity_check", retry_after=3.0, min_interval=id_interval, now=virtual_now
                    )
                else:
                    coverage["mismatches"] += 1
                    violations.append({
                        "type": "identity_uncertain",
                        "confidence": 0.0,
                        "metadata": {
                            "distance": match.get("distance"),
                            "reason": reason,
                            "score_kind": "uncalibrated",
                        },
                    })

    def update_meta(state):
        state["_pose_baseline"] = baseline_state
        state["_identity_coverage"] = coverage

    storage.save_preview(session_id)
    episodes = observe(
        session_id, violations, relative_ts, evaluated, unknown, storage.save_evidence,
        sample_interval=sample_interval, identity_interval=id_interval, state_updater=update_meta,
    )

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
