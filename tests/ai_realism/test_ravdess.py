"""Exercise a cold cache without contacting the dataset host."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile

from tests.ai_realism.ravdess import ensure_ravdess_clip


class RavdessCache(unittest.TestCase):
    @patch("tests.ai_realism.ravdess._fetch_range")
    def test_extracts_a_pinned_member_and_refuses_corruption(self, fetch):
        name = "02-01-02-01-02-02-05.mp4"
        data = b"test video payload" * 100
        buffer = BytesIO()
        with ZipFile(buffer, "w", ZIP_DEFLATED) as archive:
            archive.writestr("Actor_05/" + name, data)
            entry = archive.infolist()[0]
        fetch.return_value = buffer.getvalue()
        spec = dict(file=name, offset=0, compressed=entry.compress_size, sha256=sha256(data).hexdigest())
        with TemporaryDirectory() as directory:
            cache = Path(directory)
            path = ensure_ravdess_clip(cache, "05", spec, allow_download=True)
            self.assertEqual(path.read_bytes(), data)
            self.assertEqual(ensure_ravdess_clip(cache, "05", spec, allow_download=False), path)
            fetch.assert_called_once()
            path.write_bytes(b"broken")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ensure_ravdess_clip(cache, "05", spec, allow_download=False)
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ensure_ravdess_clip(cache, "05", {**spec, "sha256": "0" * 64}, allow_download=True)
            self.assertEqual(path.read_bytes(), b"broken")
