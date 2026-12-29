"""Advisory page changes from already decoded desk samples, scoped to one clip."""
import cv2 as cv
import numpy as np
from core.page_outline import ordered, recover_outline


def _locate(image):
    """Use the inexpensive four-corner path first, then try interrupted borders."""
    if not isinstance(image, np.ndarray) or image.ndim != 3:
        return None, False, None
    orig_height, orig_width = image.shape[:2]
    scale = min(1., 640 / max(orig_height, orig_width))
    detect_img = cv.resize(image, None, fx=scale, fy=scale, interpolation=cv.INTER_AREA) if scale < 1 else image
    gray = cv.cvtColor(detect_img, cv.COLOR_BGR2GRAY)
    threshold = min(220, max(145, gray.mean() + 24))
    _, bright = cv.threshold(gray, threshold, 255, cv.THRESH_BINARY)
    contours, _ = cv.findContours(bright, cv.RETR_EXTERNAL, cv.CHAIN_APPROX_SIMPLE)
    corners = None
    if contours:
        outline = max(contours, key=cv.contourArea)
        if cv.contourArea(outline) >= gray.size * .08:
            quad = cv.approxPolyDP(outline, .015 * cv.arcLength(outline, True), True)
            if len(quad) == 4:
                corners = ordered(quad.reshape(4, 2), gray.shape)
    recovered = corners is None
    if recovered:
        corners = recover_outline(detect_img, gray)
        if corners is None:
            return None, False, None
    corners /= scale
    return corners, recovered, _ink(image, corners, recovered)


def _ink(image, corners, recovered):
    target = np.float32([[0, 0], [639, 0], [639, 831], [0, 831]])
    edges = np.linalg.norm(corners - np.roll(corners, 1, axis=0), axis=1)
    aspect = (edges[1] + edges[3]) / (edges[0] + edges[2])
    transform = cv.getPerspectiveTransform(corners, target)
    rectified = cv.warpPerspective(image, transform, (640, 832))
    page = cv.cvtColor(rectified, cv.COLOR_BGR2GRAY)
    # Large solid dark areas are more likely hands, objects or shadows than ink.
    median = int(np.median(page[::4, ::4]))
    dark = (page < median - 55).astype(np.uint8)
    hidden = None
    if recovered or cv.erode(dark, _STROKE_WINDOW).mean() > .012:
        # Mark broad shadows, fingers and objects, leaving a buffer around
        # their edges. Never infer marks on freshly uncovered pixels.
        warm = cv.subtract(rectified[:, :, 2], rectified[:, :, 0]) > 32
        # A thick stroke junction can fill the smaller finger window after
        # perspective correction. Use the same scale as ink extraction for
        # neutral dark regions so the edge buffer does not erase nearby text.
        solid = cv.morphologyEx((page < median - 33).astype(np.uint8),
                                cv.MORPH_OPEN, _STROKE_WINDOW)
        solid |= cv.morphologyEx(warm.astype(np.uint8), cv.MORPH_OPEN, _FINGER_WINDOW)
        hidden = cv.dilate(solid, np.ones((61, 61), np.uint8))[20:-20, 20:-20]
        if hidden.mean() > .22 or (not recovered and not warm.any()):
            return None
    strokes = cv.adaptiveThreshold(page, 255, cv.ADAPTIVE_THRESH_GAUSSIAN_C,
                                   cv.THRESH_BINARY_INV, 61, 18)[20:-20, 20:-20]
    # Ink has lighter paper on both sides. A shadow or palm usually has
    # just one bright edge, even when it stays still for several samples.
    contrast = cv.morphologyEx(page, cv.MORPH_BLACKHAT, _STROKE_WINDOW)
    strokes[contrast[20:-20, 20:-20] < (36 if recovered else 26)] = 0
    if cv.countNonZero(strokes) >= strokes.size * .18:
        return None
    return strokes, aspect, hidden


def _added(current, previous):
    # Allow minor registration differences at the edges of existing marks.
    return cv.bitwise_and(current, cv.bitwise_not(cv.dilate(previous, _MARGIN)))


_STROKE_WINDOW = np.ones((21, 21), np.uint8)
_FINGER_WINDOW = np.ones((11, 11), np.uint8)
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
        self.corners = None
        self.recovered = False
        self.hidden = None

    def observe(self, image, second):
        self.corners, recovered, sample = _locate(image)
        self.recovered = bool(recovered or sample is None)
        if sample is None:
            self.candidate = None
            self.pending_reset = False
            return
        strokes, aspect, hidden = sample
        self.visible += 1
        # A folded or partly visible page can still have four corners.
        if (self.reference is None or second - self.previous_time > 4
                or abs(aspect / self.aspect - 1) > .20):
            self.reference = strokes
            self.hidden = hidden
            self.aspect = aspect
            self.pending_reset = False
            self.candidate = None
        else:
            self.compared += 1
            added = _added(strokes, self.reference)
            lost = _added(self.reference, strokes)
            for mask in (hidden, self.hidden):
                if mask is not None:
                    added[mask > 0] = 0
                    lost[mask > 0] = 0
            removed = cv.countNonZero(lost)
            count = cv.countNonZero(added)
            if count >= _MIN_INK and (hidden is not None or self.hidden is not None):
                # Compression noise around faint preprinted lines is dispersed.
                # Require at least one connected stroke on a reconstructed page.
                _, _, stats, _ = cv.connectedComponentsWithStats(added)
                if stats[1:, cv.CC_STAT_AREA].max() < 80:
                    count = 0
            if removed >= _MIN_INK or count > strokes.size * .05:
                # Keep the old reference through a single dropout. Otherwise
                # uncovering existing writing looks like a fresh addition.
                self.candidate = None
                if self.pending_reset:
                    self.reference = strokes
                    self.hidden = hidden
                    self.aspect = aspect
                    self.previous_time = second
                self.pending_reset = not self.pending_reset
                return
            self.pending_reset = False
            if count < _MIN_INK:
                self.candidate = None
                if self.hidden is not None and hidden is None:
                    self.reference, self.hidden = strokes, None
            elif self.candidate is not None and cv.countNonZero(
                    cv.bitwise_and(added, cv.dilate(self.candidate, _MARGIN))) >= _MIN_INK:
                self.changes.append({"before": self.before, "after": self.previous_time})
                self.reference, self.candidate = strokes, None
                self.hidden = hidden
                self.aspect = aspect
            else:
                self.candidate = added
                self.before = self.previous_time
        self.previous_time = second

    def report(self):
        return {"visibleSamples": self.visible, "comparisons": self.compared,
                "changes": self.changes}
