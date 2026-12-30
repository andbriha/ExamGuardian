"""Head direction in the subject's frame, from an unmirrored camera image."""
import math
import statistics


def eye_roll_degrees(left, right, width, height):
    """Image-space eye line. Landmark coordinates have different horizontal and vertical scales."""
    dx = (right.x - left.x) * width
    dy = (right.y - left.y) * height
    if not math.isfinite(dx) or not math.isfinite(dy) or dx <= 0 or math.hypot(dx, dy) < 12:
        return None
    return math.degrees(math.atan2(dy, dx))


def identity_pose_ready(pose):
    # Strong roll can hide part of the face and make the embedding unreliable.
    angle = pose.get("roll_degrees", 0.0)
    return isinstance(angle, (float, int)) and math.isfinite(angle) and abs(angle) <= 45


def anatomical_yaw(nose_x: float, edge_a_x: float, edge_b_x: float) -> float:
    # Subject-left projects toward image-right: negative yaw is anatomical left.
    return ((edge_a_x + edge_b_x) / 2.0 - nose_x) / max(abs(edge_a_x - edge_b_x), 0.05)


def relative_pitch(nose_y: float, forehead_y: float, chin_y: float) -> float:
    """Face-height units: moving towards the camera does not mimic a nod."""
    return (nose_y - (forehead_y + chin_y) / 2) / max(abs(chin_y - forehead_y), .05)


def _baseline_summary(state: dict, base_yaw: float, base_pitch: float) -> dict:
    if state.get("frozen"):
        return state
    yaws = state.get("yaws") or []
    pitches = state.get("pitches") or []
    if len(yaws) < 10 or len(pitches) < 10:
        return {
            "ready": False,
            "frozen": False,
            "samples": len(yaws),
            "yaw0": 0.0,
            "sigma_yaw": 0.0,
            "yaw_threshold": float(base_yaw),
            "pitch0": 0.0,
            "sigma_pitch": 0.0,
            "pitch_threshold": float(base_pitch),
            "camera_off_center": False,
        }
    yaw0 = float(statistics.median(yaws))
    pitch0 = float(statistics.median(pitches))
    mad_yaw = float(statistics.median(abs(y - yaw0) for y in yaws))
    mad_pitch = float(statistics.median(abs(p - pitch0) for p in pitches))
    sigma_yaw = 1.4826 * mad_yaw
    sigma_pitch = 1.4826 * mad_pitch
    return {
        "ready": True,
        "frozen": False,
        "samples": len(yaws),
        "yaw0": round(yaw0, 4),
        "sigma_yaw": round(sigma_yaw, 4),
        "yaw_threshold": round(min(float(base_yaw) + 0.07, max(float(base_yaw), 3.0 * sigma_yaw)), 4),
        "pitch0": round(pitch0, 4),
        "sigma_pitch": round(sigma_pitch, 4),
        "pitch_threshold": round(min(float(base_pitch) + 0.06, max(float(base_pitch), 3.0 * sigma_pitch)), 4),
        "camera_off_center": abs(yaw0) > 0.25 or abs(pitch0) > 0.22,
    }


def update_pose_baseline(
    baseline_state: dict | None,
    yaw: float,
    pitch: float,
    capture_time: int | float,
    base_yaw: float = 0.19,
    base_pitch: float = 0.17,
) -> dict:
    """Update a per-session resting head-pose baseline using robust median/MAD."""
    state = dict(baseline_state or {})
    if state.get("frozen"):
        return state
    if not (isinstance(yaw, (int, float)) and isinstance(pitch, (int, float))
            and math.isfinite(yaw) and math.isfinite(pitch)):
        return _baseline_summary(state, base_yaw, base_pitch)
    yaws = list(state.get("yaws") or [])
    pitches = list(state.get("pitches") or [])
    if len(yaws) < 60:
        yaws.append(round(float(yaw), 4))
        pitches.append(round(float(pitch), 4))
    state["yaws"] = yaws
    state["pitches"] = pitches
    summary = _baseline_summary(state, base_yaw, base_pitch)
    if len(yaws) >= 60 or (capture_time >= 60 and len(yaws) >= 10):
        summary["frozen"] = True
        return summary
    state.update(summary)
    return state


def evaluate_baseline_pose(yaw: float, pitch: float, summary: dict) -> list[dict]:
    """Evaluate head deviation relative to the student's resting camera geometry."""
    if not summary or not summary.get("ready"):
        return []
    if not (isinstance(yaw, (int, float)) and isinstance(pitch, (int, float))
            and math.isfinite(yaw) and math.isfinite(pitch)):
        return []
    yaw0 = float(summary.get("yaw0", 0.0))
    pitch0 = float(summary.get("pitch0", 0.0))
    effective_pitch0 = max(-0.18, min(0.16, pitch0))
    yaw_threshold = float(summary.get("yaw_threshold", 0.19))
    pitch_threshold = float(summary.get("pitch_threshold", 0.17))
    delta_yaw = yaw - yaw0
    delta_pitch = pitch - effective_pitch0
    violations: list[dict] = []

    if summary.get("camera_off_center"):
        violations.append({
            "type": "camera_off_center",
            "confidence": 0.0,
            "metadata": {
                "score_kind": "uncalibrated",
                "yaw0": round(yaw0, 3),
                "samples": int(summary.get("samples", 0)),
                "desc": f"Camera appears mounted off-center (resting yaw {round(yaw0, 2)}). Head-turn observations are paused.",
            },
        })
    elif delta_yaw < -yaw_threshold:
        violations.append({
            "type": "looking_away_left",
            "confidence": 0.0,
            "metadata": {
                "direction": "left",
                "yaw": round(float(yaw), 3),
                "yaw0": round(yaw0, 3),
                "delta_yaw": round(float(delta_yaw), 3),
                "pitch": round(float(pitch), 3),
                "pitch0": round(pitch0, 3),
                "threshold": round(yaw_threshold, 3),
                "score_kind": "uncalibrated",
                "desc": f"Head turned left relative to baseline (delta yaw: {round(float(delta_yaw), 2)})",
            },
        })
    elif delta_yaw > yaw_threshold:
        violations.append({
            "type": "looking_away_right",
            "confidence": 0.0,
            "metadata": {
                "direction": "right",
                "yaw": round(float(yaw), 3),
                "yaw0": round(yaw0, 3),
                "delta_yaw": round(float(delta_yaw), 3),
                "pitch": round(float(pitch), 3),
                "pitch0": round(pitch0, 3),
                "threshold": round(yaw_threshold, 3),
                "score_kind": "uncalibrated",
                "desc": f"Head turned right relative to baseline (delta yaw: {round(float(delta_yaw), 2)})",
            },
        })

    if delta_pitch > pitch_threshold:
        violations.append({
            "type": "looking_down",
            "confidence": 0.0,
            "metadata": {
                "direction": "down",
                "yaw": round(float(yaw), 3),
                "yaw0": round(yaw0, 3),
                "pitch": round(float(pitch), 3),
                "pitch0": round(pitch0, 3),
                "delta_pitch": round(float(delta_pitch), 3),
                "threshold": round(pitch_threshold, 3),
                "score_kind": "uncalibrated",
                "desc": f"Head tilted down relative to baseline (delta pitch: {round(float(delta_pitch), 2)})",
            },
        })
    return violations


def frontal_relative(observation: dict, yaw0: float = 0.0) -> bool:
    """Frontal check adjusted for modest off-center camera placement."""
    limits = {"eyes_closed": 0.5, "mouth": 0.4}
    yaw = observation.get("yaw")
    if not isinstance(yaw, (int, float)) or not math.isfinite(yaw):
        return False
    if abs(yaw - yaw0) >= 0.16 or abs(yaw) >= 0.28:
        return False
    return all(
        isinstance(observation.get(k), (int, float))
        and math.isfinite(observation[k])
        and abs(observation[k]) < limit
        for k, limit in limits.items()
    )
