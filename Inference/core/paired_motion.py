"""Short-lived per-clip measurements for optional, time-aligned teacher context."""
import logging
from math import isfinite

import cv2
import numpy as np

from core.motion_models import detector

log = logging.getLogger(__name__)


class MotionSamples:
    def __init__(self, desk):
        self.desk = desk
        self.times = {}
        self.previous = self.shoulders = self.page = self.palms = None
        self.thumbnail = None
        self.last_second = None
        self.reference = None
        self.failed = False

    def observe(self, image, second, face, paper, busy):
        if self.failed:
            return
        if self.last_second is not None and second != self.last_second + 1:
            self.previous = self.shoulders = self.page = self.palms = self.thumbnail = None
            self.reference = None
        self.last_second = second
        try:
            if self.desk:
                self._desk(image, second, paper, busy)
            else:
                self._face(image, second, face, busy)
        except Exception:
            # Never discard a completed phone or absence check on detector failure.
            self.failed = True
            log.exception("Skipping motion context for the remainder of this clip")

    def mark(self, kind, second):
        self.times.setdefault(kind, []).append(second)

    def _changed(self, image):
        small = cv2.resize(image, (80, 60), interpolation=cv2.INTER_AREA)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        previous, self.thumbnail = self.thumbnail, gray
        if previous is None:
            return True
        return np.count_nonzero(cv2.absdiff(gray, previous) > 18) >= 24

    def _face(self, image, second, face, busy):
        if not face or not face.get("has_face") or face.get("quality_reason"):
            self.previous = self.shoulders = self.reference = None
            return
        pitch, yaw = face.get("pitch"), face.get("yaw")
        box = face.get("face_box")
        if not box or pitch is None or yaw is None or not all(map(isfinite, [pitch, yaw, *box])):
            self.previous = self.shoulders = self.reference = None
            return
        self.mark("face", second)
        old = self.previous
        self.previous = second, pitch, yaw
        if old and old[0] == second - 1:
            if max(abs(pitch-old[1]), abs(yaw-old[2])) >= .075:
                self.mark("headMoved", second)
            # Compare with two steady, near-frontal samples from this clip.
            # A constant high camera angle must not become a sustained tilt.
            if max(abs(yaw), abs(old[2])) < .16:
                if max(abs(pitch), abs(old[1])) < .08 and abs(pitch-old[1]) < .035:
                    self.reference = (pitch+old[1]) / 2
                elif self.reference is not None and min(pitch, old[1]) > max(.11, self.reference + .09):
                    self.mark("headLowered", second)
        # Bound pose work to one inference per three seconds. Spare the live queue.
        if busy or second % 3:
            return
        if not self._changed(image[image.shape[0]//2:]):
            self.shoulders = None
            return
        model = detector(False)
        points = model(image, box) if model else None
        old = self.shoulders
        self.shoulders = (second, points) if points is not None else None
        if old and points is not None and second - old[0] == 3:
            shift = np.linalg.norm(points - old[1], axis=1)
            if .045 < max(shift) < .23:
                self.mark("shouldersMoved", second)

    def _desk(self, image, second, paper, busy):
        if paper is None or busy:
            self.page = self.palms = self.thumbnail = None
            return
        self.mark("desk", second)
        # A hand can temporarily conceal a page corner. Retain the last clear
        # outline for the same short interval used for ink comparisons.
        if paper.corners is not None:
            self.mark("page", second)
            recovered = getattr(paper, "recovered", False) is True
            if self.page is None:
                self.page = second, paper.corners
            else:
                shift = np.linalg.norm(paper.corners - self.page[1], axis=1).max()
                if shift <= .04 * min(image.shape[:2]):
                    self.page = second, (self.page[1] if recovered else paper.corners)
                elif not recovered or second - self.page[0] > 4:
                    self.palms = None
                    self.page = second, paper.corners
        if self.page is None or second - self.page[0] > 4:
            self.palms = None
            return
        if not self._changed(image):
            self.palms = None
            return
        model = detector(True)
        points = model(image, self.page[1]) if model else []
        old = self.palms
        self.palms = (second, points) if points else None
        if not points:
            return
        self.mark("handNearPage", second)
        if not old or old[0] != second - 1 or len(old[1]) != len(points):
            return
        # Match each palm to its nearest neighbour, independent of score order.
        distances = np.linalg.norm(np.array(points)[:, None] - old[1], axis=2)
        nearest = distances.argmin(axis=1)
        if len(set(nearest)) == len(points) and .045 < max(distances.min(axis=1)) < .23:
            self.mark("handMoved", second)
