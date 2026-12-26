"""Check local capture selection without opening a camera or loading AI models."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from .scripts.evaluate_webcam import verified_shots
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
