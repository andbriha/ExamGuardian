"""Advisory page changes from already decoded desk samples, scoped to one clip."""
import cv2 as cv
import numpy as np


def _ink(image):
    """Return a normalized stroke mask only for an unobstructed, upright light sheet."""
    if not isinstance(image, np.ndarray) or image.ndim != 3:
        return None
    orig_height, orig_width = image.shape[:2]
    scale = min(1., 640 / max(orig_height, orig_width))
    detect_img = cv.resize(image, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else image
    gray = cv.cvtColor(detect_img, cv.COLOR_BGR2GRAY)
    height, width = gray.shape
    threshold = min(220, max(145, gray.mean() + 24))
    _, bright = cv.threshold(gray, threshold, 255, cv.THRESH_BINARY)
    contours, _ = cv.findContours(bright, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    if not contours:
        return None
    outline = max(contours, key=cv.contourArea)
    if cv.contourArea(outline) < gray.size * .08:
        return None
    quad = cv.approxPolyDP(outline, .015 * cv.arcLength(outline, True), True)
    if len(quad) != 4 or not cv.isContourConvex(quad):
        return None
    points = quad.reshape(4, 2).astype(np.float32)
    if np.any(points < 3) or np.any(points >= np.array([width, height]) - 3):
        return None
    sums, diffs = points.sum(axis=1), points[:, 0] - points[:, 1]
    order = [sums.argmin(), diffs.argmax(), sums.argmax(), diffs.argmin()]
    if len(set(order)) != 4:
        return None
    target = np.float32([[0, 0], [639, 0], [639, 831], [0, 831]])
    corners = points[order]
    edges = np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1)
    aspect = (edges[1] + edges[3]) / (edges[0] + edges[2])
    corners_full = (corners / scale).astype(np.float32) if scale < 1 else corners
    orig_gray = cv.cvtColor(image, cv.COLOR_BGR2GRAY) if scale < 1 else gray
    transform = cv.getPerspectiveTransform(corners_full, target)
    page = cv.warpPerspective(orig_gray, transform, (640, 832))
    # Large solid dark areas are more likely hands, objects or shadows than ink.
    dark = (page < np.median(page) - 55).astype(np.uint8)
    if cv.erode(dark, np.ones((21, 21), np.uint8)).mean() > .012:
        return None
    strokes = cv.adaptiveThreshold(page, 255, cv.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv.THRESH_BINARY_INV, 61, 18)[20:-20, 20:-20]
    # Ink has lighter paper on both sides. A shadow or palm usually has
    # just one bright edge, even when it stays still for several samples.
    contrast = cv.morphologyEx(page, cv.MORPH_BLACKHAT, _STROKE_WINDOW)
    strokes[contrast[20:-20, 20:-20] < 26] = 0
    if cv.countNonZero(strokes) >= strokes.size * .18:
        return None
    return strokes, aspect


def _added(current, previous):
    # Allow minor registration differences at the edges of existing marks.
    return cv.bitwise_and(current, cv.bitwise_not(cv.dilate(previous, _MARGIN)))


_STROKE_WINDOW = np.ones((21, 21), np.uint8)
_MARGIN = np.ones((9, 9), np.uint8)
_MIN_INK = 380


class PaperReview:
    """Compare clear frames. Confirm new marks in a second sample before reporting."""
    def __init__(self):
        self.reference = self.candidate = None
        self.previous_time = None
        self.aspect = None
        self.pending_reset = False
        self.visible = self.compared = 0
        self.changes = []

    def observe(self, image, second):
        sample = _ink(image)
        if sample is None:
            self.candidate = None
            self.pending_reset = False
            return
        strokes, aspect = sample
        self.visible += 1
        # A folded or partly visible page can still have four corners.
        if (self.reference is None or second - self.previous_time > 4
                or abs(aspect / self.aspect - 1) > .20):
            self.reference = strokes
            self.aspect = aspect
            self.pending_reset = False
            self.candidate = None
        else:
            self.compared += 1
            added = _added(strokes, self.reference)
            removed = cv.countNonZero(_added(self.reference, strokes))
            count = cv.countNonZero(added)
            if removed >= _MIN_INK or count > strokes.size * .05:
                # Keep the old reference through a single dropout. Otherwise
                # uncovering existing writing looks like a fresh addition.
                self.candidate = None
                if self.pending_reset:
                    self.reference = strokes
                    self.aspect = aspect
                    self.previous_time = second
                self.pending_reset = not self.pending_reset
                return
            self.pending_reset = False
            if count < _MIN_INK:
                self.candidate = None
            elif self.candidate is not None and cv.countNonZero(
                    cv.bitwise_and(added, cv.dilate(self.candidate, _MARGIN))) >= _MIN_INK:
                self.changes.append({"before": self.before, "after": self.previous_time})
                self.reference, self.candidate = strokes, None
                self.aspect = aspect
            else:
                self.candidate = added
                self.before = self.previous_time
        self.previous_time = second

    def report(self):
        return {"visibleSamples": self.visible, "comparisons": self.compared,
                "changes": self.changes}
