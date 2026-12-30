"""Monitor thumbnails and per-event evidence for one decoded camera frame."""
import os
from pathlib import Path

import cv2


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


def _write_atomic(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(".upload")
    temporary.write_bytes(data)
    temporary.replace(target)


class FrameStorage:
    def __init__(self, image):
        self._root = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images"))
        self._image = image
        self._evidence = None

    @staticmethod
    def read_reference(reference_id, now=None):
        root = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images"))
        path = root / "references" / ((reference_id or "missing") + ".jpg")
        from core.verification.challenges import read_session_reference
        return read_session_reference(reference_id, path, now=now)

    def save_preview(self, session_id):
        preview = encode_preview(self._image)
        _write_atomic(self._root / "previews" / f"{session_id}.jpg", preview)
        height, width = self._image.shape[:2]
        if width <= PREVIEW_WIDTH and height <= PREVIEW_HEIGHT:
            self._evidence = preview

    def save_evidence(self, observation):
        event_id = observation["event_id"]
        target = self._root / "evidence" / f"{event_id}.jpg"
        if not target.exists():
            # Multiple observations on the same frame share a single full-size JPEG.
            if self._evidence is None:
                self._evidence = cv2.imencode(".jpg", self._image)[1].tobytes()
            _write_atomic(target, self._evidence)
        return f"/api/violations/evidence/{event_id}"
