import os
import cv2
import numpy as np
from pathlib import Path
from core.outbox import should_emit
from core.episodes import observe, face_observations, VIDEO_TYPES
from core.challenges import frontal
from core.observation_policy import apply_policy
from fastapi import HTTPException


PREVIEW_WIDTH, PREVIEW_HEIGHT = 480, 270


def encode_preview(image):
    """Bound the monitor image without resizing the model input or evidence."""
    height, width = image.shape[:2]
    scale = min(PREVIEW_WIDTH / width, PREVIEW_HEIGHT / height)
    if scale >= 1:
        return cv2.imencode(".jpg", image)[1].tobytes()
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    interpolation = cv2.INTER_AREA if scale <= .5 else cv2.INTER_LINEAR
    small = cv2.resize(image, size, interpolation=interpolation)
    return cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes()


def process_frame(contents, session, session_id, relative_ts, liveness, detector, identity, faces):
    """Keep codecs, model inference, SQLite and file I/O off the event loop."""
    try: decoded = cv2.imdecode(np.frombuffer(contents, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error: raise HTTPException(400, "Invalid image dimensions")
    if decoded is None or max(decoded.shape[:2])>4096: raise HTTPException(400, "Invalid image")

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
            "metadata": {"desc": f"Виявлено об'єкт: {obj_v['type']}; потрібна перевірка контексту",
                         "bbox": obj_v.get('bbox'), "source": "object_detector",
                         "rule": "object_not_allowed" if v_type in ('cell_phone', 'book', 'laptop') else "review_context"}
        })

    violations = apply_policy(violations, session)
    # Periodic identity matching is separate from face presence.
    reference = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references" / ((session.get("referenceId") or "missing") + ".jpg")
    evaluated = set(VIDEO_TYPES)
    unknown = set()
    if face_analysis.get('quality_reason') not in (None, 'no_face', 'multiple_faces'):
        unknown = {'face_missing', 'multiple_faces', 'looking_down', 'looking_away_left', 'looking_away_right', 'identity_uncertain'}
        evaluated -= unknown
    if not face_analysis.get('quality_reason') and face_analysis.get('has_face') and frontal(face_analysis) and should_emit(session_id,"identity_check"):
        evaluated.add('identity_uncertain')
        match = identity.compare(reference.read_bytes(), decoded) if reference.is_file() else {"match":False,"reason":"reference_missing"}
        if not match.get("match"):
            violations.append({"type": "identity_uncertain", "confidence": 0.0, "metadata": {"distance": match.get("distance"), "reason": match.get("reason"), "score_kind": "uncalibrated"}})
    previews = Path(os.environ.get("INFERENCE_IMAGES_PATH","images")) / "previews"
    previews.mkdir(parents=True,exist_ok=True)
    target_preview = previews / f"{session_id}.jpg"
    temporary_preview = target_preview.with_suffix(".upload")
    preview = encode_preview(decoded)
    temporary_preview.write_bytes(preview)
    temporary_preview.replace(target_preview)
    # Persist frame and enqueue observations before acknowledging this frame.

    height, width = decoded.shape[:2]
    evidence = preview if width <= PREVIEW_WIDTH and height <= PREVIEW_HEIGHT else None

    def evidence_writer(v):
        nonlocal evidence
        event_id = v['event_id']
        evidence_dir = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "evidence"
        evidence_dir.mkdir(parents=True, exist_ok=True)
        target = evidence_dir / (event_id + ".jpg")
        temporary = target.with_suffix(".upload")
        if not target.exists():
            if evidence is None:
                evidence = cv2.imencode(".jpg", decoded)[1].tobytes()
            temporary.write_bytes(evidence)
            temporary.replace(target)
        return f"/api/violations/evidence/{event_id}"
    episodes = observe(session_id, violations, relative_ts, evaluated, unknown, evidence_writer)

    return {
        "violation":    len(episodes) > 0,
        "violations":   episodes,
        "person_count": objects.get("person_count", 0),
        "has_face":     face_analysis.get("has_face", False),
        "yaw":          face_analysis.get("yaw", 0.0),
        "pitch":        face_analysis.get("pitch", 0.0),
        "relative_ts":  relative_ts,
        "status":       "processed",
    }
