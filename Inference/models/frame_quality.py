"""Conservative exposure correction for landmarks, never for spoof detection."""
import cv2
import numpy as np


def _median_u8(channel):
    """Exact middle ranks without copying and partitioning the pixel array."""
    if channel.dtype != np.uint8 or channel.size > 2**24 or not channel.size:
        return float(np.median(channel))
    hist = cv2.calcHist([channel], [0], None, [256], [0, 256])
    cumulative = hist.cumsum(dtype=np.int64)
    middle = channel.size // 2
    left, right = cumulative.searchsorted([(channel.size - 1) // 2, middle], side="right")
    return (int(left) + int(right)) / 2


def quality_reason(image):
    if image.size == 0:
        return "face_too_small"
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    if _median_u8(gray) < 40:
        return "too_dark"
    if cv2.countNonZero(cv2.compare(gray, 245, cv2.CMP_GT)) / gray.size > .45:
        return "too_bright"
    # The default four-neighbour kernel on uint8 has range [-1020, 1020].
    edges = cv2.Laplacian(gray, cv2.CV_16S)
    deviation = cv2.meanStdDev(edges)[1][0, 0]
    variance = deviation * deviation
    if abs(variance - 12) < 1e-9:
        variance = edges.var()  # preserve the original decision at the threshold
    if variance < 12:
        return "too_blurry"
    return None


def landmark_image(image):
    # Correct luminance only; avoid amplifying noise in severely dark frames.
    lab = cv2.cvtColor(image, cv2.COLOR_BGR2LAB)
    light = cv2.extractChannel(lab, 0)
    if 25 < _median_u8(light) < 110:
        corrected = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8)).apply(light)
        light = cv2.addWeighted(light, .5, corrected, .5, 0)
        cv2.insertChannel(light, lab, 0)
        return cv2.cvtColor(lab, cv2.COLOR_LAB2BGR)
    return image
