import cv2
import numpy as np
from core.outbox import should_emit
from core.episodes import observe, face_observations, VIDEO_TYPES
from core.challenges import frontal
from core.observation_policy import apply_policy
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


def process_frame(contents, session, session_id, relative_ts, liveness, detector, identity, faces):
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

    # 1. Face / gaze / micro-earpiece violations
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
                         "bbox": obj_v.get('bbox'), "source": "object_detector",
                         "rule": "object_not_allowed" if v_type in ('cell_phone', 'book', 'laptop') else "review_context"}
        })

    violations = apply_policy(violations, session)
    # Periodic identity matching is separate from face presence.
    evaluated = set(VIDEO_TYPES)
    unknown = set()
    if face_analysis.get('quality_reason') not in (None, 'no_face', 'multiple_faces'):
        unknown = {'face_missing', 'multiple_faces', 'looking_down', 'looking_away_left', 'looking_away_right', 'identity_uncertain'}
        evaluated -= unknown
    if not face_analysis.get('quality_reason') and face_analysis.get('has_face') and frontal(face_analysis) and should_emit(session_id,"identity_check"):
        evaluated.add('identity_uncertain')
        reference = storage.read_reference(session.get("referenceId"))
        match = (identity.compare(reference, decoded) if reference is not None
                 else {"match": False, "reason": "reference_missing"})
        if not match.get("match"):
            violations.append({"type": "identity_uncertain", "confidence": 0.0, "metadata": {"distance": match.get("distance"), "reason": match.get("reason"), "score_kind": "uncalibrated"}})

    storage.save_preview(session_id)
    episodes = observe(session_id, violations, relative_ts, evaluated, unknown, storage.save_evidence)

    return {
        "violation":    len(episodes) > 0,
        "violations":   episodes,
        "eyes": gaze_features(face_analysis) if session.get("estimateGaze") else None,
        "person_count": objects.get("person_count", 0),
        "has_face":     face_analysis.get("has_face", False),
        "yaw":          face_analysis.get("yaw", 0.0),
        "pitch":        face_analysis.get("pitch", 0.0),
        "relative_ts":  relative_ts,
        "status":       "processed",
    }
