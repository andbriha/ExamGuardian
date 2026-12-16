import unittest

import cv2
import numpy as np

from models.frame_quality import _median_u8, landmark_image, quality_reason


class FrameQuality(unittest.TestCase):
    def test_exact_middle_ranks(self):
        rng = np.random.default_rng(17)
        for shape in ((1, 1), (1, 2), (9, 17), (36, 48), (360, 640)):
            for _ in range(10):
                channel = rng.integers(0, 256, shape, dtype=np.uint8)
                self.assertEqual(_median_u8(channel), np.median(channel))
        self.assertEqual(_median_u8(np.array([[0, 255]], np.uint8)), 127.5)

    def test_dark_threshold_and_exposure_match_reference(self):
        self.assertEqual(quality_reason(np.full((16, 16, 3), 39, np.uint8)), "too_dark")
        self.assertEqual(quality_reason(np.full((16, 16, 3), 40, np.uint8)), "too_blurry")
        rng = np.random.default_rng(41)
        for maximum in (10, 90, 130, 255):
            image = rng.integers(0, maximum, (96, 128, 3), dtype=np.uint8)
            original = image.copy()
            light, a, b = cv2.split(cv2.cvtColor(image, cv2.COLOR_BGR2LAB))
            expected = image
            if 25 < np.median(light) < 110:
                adjusted = cv2.createCLAHE(clipLimit=1.5, tileGridSize=(8, 8)).apply(light)
                merged = cv2.merge((cv2.addWeighted(light, .5, adjusted, .5, 0), a, b))
                expected = cv2.cvtColor(merged, cv2.COLOR_LAB2BGR)
            np.testing.assert_array_equal(landmark_image(image), expected)
            np.testing.assert_array_equal(image, original)
