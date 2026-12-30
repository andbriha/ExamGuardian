"""Use landmarks from this exact frame only. Never rotate recordings or pose observations."""
import cv2

from core.pose_coordinates import identity_pose_ready


def alignment_for(pose):
    """Only these three numbers travel to the identity worker, never the landmark array."""
    if not pose.get("has_face") or pose.get("quality_reason") or not identity_pose_ready(pose):
        return None
    angle = pose.get("roll_degrees", 0.0)
    box = pose.get("face_box")
    if abs(angle) < 15 or not box:
        return None
    x1, y1, x2, y2 = box
    if not (0 < x1 < x2 < 1 and 0 < y1 < y2 < 1):
        return None
    return (float(angle), (x1 + x2) / 2, (y1 + y2) / 2)


def align_frame(image, alignment):
    if alignment is None:
        return image
    angle, x, y = alignment
    if not (15 <= abs(angle) <= 45 and 0 < x < 1 and 0 < y < 1):
        raise ValueError("Invalid face alignment")
    h, w = image.shape[:2]
    matrix = cv2.getRotationMatrix2D((x * w, y * h), angle, 1.0)
    return cv2.warpAffine(image, matrix, (w, h), borderMode=cv2.BORDER_CONSTANT)


def compare_frame(identity, reference, frame, check_spoof, alignment=None):
    # One full-frame detection with the usual threshold and anti-spoofing policy.
    if alignment is None:
        return identity.compare(reference, frame, check_spoof)
    return identity.compare(reference, frame, check_spoof=check_spoof, alignment=alignment)
