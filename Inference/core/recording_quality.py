"""Technical review hints from the frames already decoded by the recording worker."""
from collections import deque

import cv2
import numpy as np


class RecordingQuality:
    # At most 180 32x24 luminance samples per clip. Retain no images on disk.
    def __init__(self, desk):
        self.desk = desk
        self.samples = deque(maxlen=180)
        self.obscured = 0
        self.last_second = None
        self.repeat_reported = False
        self.intervals = []

    def observe(self, image, second):
        small = cv2.resize(image, (32, 24), interpolation=cv2.INTER_AREA)
        thumb = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        if self.last_second is not None and second != self.last_second + 1:
            self.samples.clear()
            self.obscured = 0
        self.last_second = second
        if self.desk and (thumb.max() < 24 or thumb.min() > 240 or thumb.std() < 2):
            self.obscured += 1
            if self.obscured == 3:
                self.intervals.append({"start": second - 2, "end": second + 1, "reason": "desk_obscured"})
            elif self.obscured > 3:
                self.intervals[-1]["end"] = second + 1
        else:
            self.obscured = 0
        if self.repeat_reported:
            return
        self.samples.append((second, thumb))
        if len(self.samples) < 8:
            return
        # Require a moving sequence in both spans. A student sitting still or
        # a stationary sheet is not evidence of a loop.
        frames = [pair[1] for pair in self.samples]
        recent = frames[-4:]
        if any(cv2.norm(a, b, cv2.NORM_L1) < 4 * thumb.size for a, b in zip(recent, recent[1:])):
            return
        if any(frame.std() < 10 for frame in recent):
            return
        for start in range(len(frames) - 7):
            if all(cv2.norm(frames[start + k], ref, cv2.NORM_L1) <= 1.5 * thumb.size
                   for k, ref in enumerate(recent)):
                self.intervals.append({"start": second - 3, "end": second + 1, "reason": "repeated_motion",
                                       "earlierStart": self.samples[start][0]})
                self.repeat_reported = True
                break
