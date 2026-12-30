# models/identity_analyzer.py
from deepface import DeepFace
import numpy as np
import cv2
from core.face_alignment import align_frame, alignment_for
from core.pose_coordinates import identity_pose_ready
import logging
from collections import OrderedDict
from hashlib import sha256
from threading import Lock

try:
    from deepface.modules.exceptions import SpoofDetected as _SpoofDetected
except Exception:
    class _SpoofDetected(Exception):
        pass

logger = logging.getLogger(__name__)

class IdentityAnalyzer:

    def __init__(self, model_name: str = "Facenet512", threshold: float = 0.40, *, liveness=None):
        self.model_name = model_name
        self.threshold  = threshold
        self._references = OrderedDict()
        self._reference_lock = Lock()
        self._compare_lock = Lock()
        self._liveness = liveness
        self._warmup()
        DeepFace.build_model(model_name="Fasnet", task="spoofing")

    def _warmup(self):
        dummy = np.zeros((160, 160, 3), dtype=np.uint8)
        try:
            DeepFace.represent(
                img_path          = dummy,
                model_name        = self.model_name,
                detector_backend  = "skip",
                enforce_detection = False,
            )
            print(f"[IdentityAnalyzer] Model {self.model_name} warmed up.")
        except Exception:
            pass

    def _prepare_image(self, img):
        if isinstance(img, np.ndarray) and img.ndim == 3:
            h, w = img.shape[:2]
            longest = max(h, w)
            if longest > 640:
                scale = 640.0 / longest
                return cv2.resize(img, (max(1, round(w * scale)), max(1, round(h * scale))),
                                  interpolation=cv2.INTER_AREA)
        return img

    def compare(self, reference_bytes: bytes, current_bytes: bytes | np.ndarray, check_spoof: bool = True, *, alignment=None) -> dict:
        # Face verification and periodic checks use the same DeepFace backend.
        with self._compare_lock:
            return self._compare(reference_bytes, current_bytes, check_spoof, alignment)

    def _compare(self, reference_bytes, current_bytes, check_spoof, alignment=None):
        try:
            raw_cur = current_bytes if isinstance(current_bytes, np.ndarray) else self._decode(current_bytes)
            cur_img = align_frame(self._prepare_image(raw_cur), alignment)
            ref_rep = self._reference(reference_bytes)

            # MediaPipe landmarks handle head-roll alignment; OpenCV haarcascade_eye misaligns open mouths during speech.
            cur_rep = DeepFace.represent(
                img_path          = cur_img,
                anti_spoofing     = check_spoof,
                model_name        = self.model_name,
                detector_backend  = "opencv",
                align             = False,
                enforce_detection = True,
            )

            if not ref_rep or not cur_rep:
                return {
                    "match": False,
                    "distance": None,
                    "threshold": self.threshold,
                    "reason": "no_face_detected",
                }
            if len(ref_rep) > 1:
                ref_valid = [
                    r for r in ref_rep
                    if "facial_area" not in r
                    or (r["facial_area"].get("w", 0) >= 60 and r["facial_area"].get("h", 0) >= 60)
                ]
                if ref_valid:
                    ref_rep = ref_valid

            # Filter out sub-60px OpenCV Haar background/collar false-positive boxes before checking face count.
            cur_valid = [
                r for r in cur_rep
                if r.get("facial_area", {}).get("w", 0) >= 60
                and r.get("facial_area", {}).get("h", 0) >= 60
            ]
            if not cur_valid:
                return {"match": False, "distance": None, "threshold": self.threshold, "reason": "face_too_small"}
            if len(ref_rep) != 1 or len(cur_valid) != 1:
                return {
                    "match": False,
                    "distance": None,
                    "threshold": self.threshold,
                    "reason": "no_face_detected",
                }
            ref_embedding = ref_rep[0]["embedding"]
            cur_embedding = cur_valid[0]["embedding"]

            ref_vec = np.array(ref_embedding)
            cur_vec = np.array(cur_embedding)
            cosine  = 1 - np.dot(ref_vec, cur_vec) / (
                np.linalg.norm(ref_vec) * np.linalg.norm(cur_vec)
            )
            if not np.isfinite(cosine):
                return {"match": False, "distance": None, "reason": "identity_unavailable"}
            distance = round(float(cosine), 4)
            match    = bool(np.isfinite(cosine) and cosine < self.threshold)

            print(f"[IdentityAnalyzer] Compared: distance={distance}, threshold={self.threshold}, match={match}")

            return {
                "match":     match,
                "distance":  distance,
                "threshold": self.threshold,
                "reason":    None if match else "face_mismatch",
            }

        except _SpoofDetected:
            logger.info("Identity frame rejected: spoof_suspected (anti-spoof checkpoint=%s)", check_spoof)
            return {"match": False, "distance": None, "threshold": self.threshold, "reason": "spoof_suspected"}
        except ValueError as e:
            reason = "spoof_suspected" if "spoof" in str(e).lower() else "no_face_in_frame"
            logger.info("Identity frame rejected: %s (anti-spoof checkpoint=%s)", reason, check_spoof)
            return {"match": False, "distance": None, "threshold": self.threshold, "reason": reason}
        except Exception as e:
            print(f"[IdentityAnalyzer] Exception in compare: {e}")
            logger.exception("Identity inference failed")
            return {"match": False, "distance": None, "threshold": self.threshold, "reason": "identity_unavailable"}

    def _reference(self, reference_bytes):
        # Cache only the digest and representation. Never retain JPEGs as keys.
        key = sha256(reference_bytes).digest()
        with self._reference_lock:
            if key in self._references:
                self._references.move_to_end(key)
                return self._references[key]
        # The isolated CPU worker has no live detector to share. Load one only
        # on the first cache miss, under the same serialization as compare().
        if self._liveness is None:
            from models.liveness_analyzer import LivenessAnalyzer
            self._liveness = LivenessAnalyzer()
        image = self._prepare_image(self._decode(reference_bytes))
        pose = self._liveness.analyze_continuous(image)
        if pose.get("quality_reason") == "multiple_faces" or not identity_pose_ready(pose):
            return []
        aligned = align_frame(image, alignment_for(pose))
        result = DeepFace.represent(img_path=aligned,
                                    model_name=self.model_name,
                                    detector_backend="opencv", align=False, enforce_detection=True)
        with self._reference_lock:
            self._references[key] = result
            self._references.move_to_end(key)
            if len(self._references) > 64:
                self._references.popitem(last=False)
        return result

    def _decode(self, img_bytes: bytes) -> np.ndarray:
        arr = np.frombuffer(img_bytes, np.uint8)
        bgr = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError("Failed to decode image: corrupted or unsupported format")
        # DeepFace expects BGR numpy array
        return bgr
