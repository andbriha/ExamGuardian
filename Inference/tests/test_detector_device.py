import importlib.util
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import Mock, patch

import numpy as np


class DetectorDevice(unittest.TestCase):
    def setUp(self):
        self.torch = Mock()
        self.yolo = Mock()
        self.boxes = Mock()
        self.boxes.data.is_cuda = True
        self.boxes.__iter__ = Mock(return_value=iter(()))
        self.yolo.return_value.return_value = [Mock(boxes=self.boxes)]
        self.enterContext(patch.dict(sys.modules, {
            "ultralytics": Mock(YOLO=self.yolo), "torch": self.torch}))
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("YOLO_DEVICE", None)
        path = Path(__file__).resolve().parents[1] / "models/object_detector.py"
        spec = importlib.util.spec_from_file_location("detector_under_test", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.detector = module.ObjectDetector
        self.frame = np.zeros((32, 32, 3), np.uint8)

    def test_worker_loss_reuses_parent_for_current_and_later_frames(self):
        from concurrent.futures.process import BrokenProcessPool
        from core.video.detection import ParallelDetector

        resources, fallback = Mock(), Mock()
        with patch("core.video.detection.ProcessPoolExecutor"):
            detector = ParallelDetector(resources, 2, fallback, 2)
        pool = resources.enter_context.return_value
        pool.submit.side_effect = BrokenProcessPool()
        with self.assertRaises(BrokenProcessPool):
            detector.warmup(self.frame)
        with self.assertLogs("core.video.detection", level="ERROR"):
            self.assertIs(detector.detect(self.frame), fallback.detect.return_value)
        self.assertTrue(detector.degraded)
        detector.detect(self.frame)
        self.assertEqual(fallback.detect.call_count, 2)
        self.assertEqual(pool.submit.call_count, 2)

    def test_default_preserves_automatic_selection(self):
        self.detector().detect(self.frame)
        self.yolo.return_value.assert_called_once_with(self.frame, verbose=False)

    def test_missing_cuda_stops_before_model_load(self):
        os.environ["YOLO_DEVICE"] = "cuda:0"
        self.torch.cuda.is_available.return_value = False
        with self.assertRaisesRegex(RuntimeError, "visible NVIDIA"):
            self.detector()
        self.yolo.assert_not_called()

    def test_gpu_predictions_required_even_for_empty_results(self):
        os.environ["YOLO_DEVICE"] = "cuda:0"
        self.torch.cuda.is_available.return_value = True
        detector = self.detector()
        detector.detect(self.frame)
        self.yolo.return_value.assert_called_once_with(self.frame, verbose=False, device="cuda:0")
        self.boxes.data.is_cuda = False
        with self.assertRaisesRegex(RuntimeError, "CPU predictions"):
            detector.detect(self.frame)
