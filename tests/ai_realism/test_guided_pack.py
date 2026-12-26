"""Check local capture selection and runtime wiring without opening a camera or loading heavy AI models."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import cv2
import numpy as np

from . import runtime as ai_runtime
from .scripts import evaluate_webcam
from .scripts.evaluate_webcam import evaluate, verified_shots
from .scripts.record_my_webcam import SHOT_LIST


class GuidedPackTests(unittest.TestCase):
    def test_only_manifest_matched_shots_are_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = []
            for template, _, _ in SHOT_LIST:
                path = root / template.format(persona="p01")
                content = path.name.encode()
                path.write_bytes(content)
                assets.append(dict(id=path.stem, sha256=hashlib.sha256(content).hexdigest()))
            (root / "catalog_patch.json").write_text(json.dumps(dict(assets=assets)))
            shots = verified_shots(root, "p01")
            self.assertEqual(len(shots), 6)
            self.assertEqual(shots[4]["file"], "face_p01_phone_peek.mp4")
            phone = root / shots[4]["file"]
            phone.write_bytes(b"replacement")
            with self.assertRaises(ValueError):
                verified_shots(root, "p01")
            phone.unlink()
            with self.assertRaises(FileNotFoundError):
                verified_shots(root, "p01")

    def test_evaluate_executes_against_runtime_sandbox(self):
        short_shots = [(tmpl, 0.0 if dur == 0.0 else 1.0, prompt) for tmpl, dur, prompt in SHOT_LIST]
        real_benchmark_models = ai_runtime.BenchmarkModels

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            assets = []
            frame = np.full((120, 160, 3), 130, dtype=np.uint8)
            frame[::8, :] = 180
            for template, dur, _ in short_shots:
                path = root / template.format(persona="p01")
                if dur == 0.0:
                    self.assertTrue(cv2.imwrite(str(path), frame))
                else:
                    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 15.0, (160, 120))
                    self.assertTrue(writer.isOpened())
                    for _ in range(15):
                        writer.write(frame)
                    writer.release()
                assets.append(dict(id=path.stem, sha256=hashlib.sha256(path.read_bytes()).hexdigest()))
            (root / "catalog_patch.json").write_text(json.dumps(dict(assets=assets)), encoding="utf-8")

            with patch.object(evaluate_webcam, "SHOT_LIST", short_shots), \
                 patch.object(ai_runtime, "BenchmarkModels", lambda backend="real": real_benchmark_models(backend="heuristic")):
                result = evaluate(root, "p01")

            self.assertEqual(result["source"], "guided_webcam")
            self.assertEqual(len(result["shots"]), 6)
            self.assertIsInstance(result["face_events"], list)
            self.assertIn("desk_review", result)
