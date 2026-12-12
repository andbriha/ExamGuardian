import importlib.util
from pathlib import Path
import types
import numpy
import cv2
import unittest
from unittest.mock import Mock, patch


class ReferenceCache(unittest.TestCase):
    def test_reenrollment_uses_new_content_without_restart(self):
        deepface = Mock()
        deepface.represent.side_effect = lambda **kw: [{'embedding': kw['img_path']}]
        spec=importlib.util.spec_from_file_location('isolated_identity',Path(__file__).parents[1]/'models/identity_analyzer.py')
        module=importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {'deepface':types.SimpleNamespace(DeepFace=deepface)}): spec.loader.exec_module(module)
        with patch.object(module.IdentityAnalyzer, '_warmup'):
            analyzer = module.IdentityAnalyzer(model_name='test')
        analyzer._decode=lambda data:data
        old=analyzer._reference(b'old photo');new=analyzer._reference(b'new photo')
        self.assertNotEqual(old,new)
        self.assertEqual(analyzer._reference(b'new photo'),new)
        self.assertEqual(deepface.represent.call_count,2)
        for index in range(63):
            analyzer._reference(bytes([index]))
        analyzer._reference(b'new photo')
        self.assertEqual(deepface.represent.call_count, 65)
        analyzer._reference(b'old photo')
        self.assertEqual(deepface.represent.call_count, 66)
