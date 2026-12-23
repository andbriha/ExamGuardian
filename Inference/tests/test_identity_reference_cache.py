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

    def test_compare_downscales_large_frames_and_catches_typed_spoof_exception(self):
        class FakeSpoofDetected(Exception):
            pass

        deepface = Mock()
        deepface.represent.return_value = [{'embedding': [1.0, 0.0], 'facial_area': {'w': 100, 'h': 100}}]
        exceptions = types.ModuleType('deepface.modules.exceptions')
        exceptions.SpoofDetected = FakeSpoofDetected
        modules = types.ModuleType('deepface.modules')
        modules.exceptions = exceptions
        spec = importlib.util.spec_from_file_location('isolated_identity_spoof', Path(__file__).parents[1] / 'models/identity_analyzer.py')
        module = importlib.util.module_from_spec(spec)
        with patch.dict('sys.modules', {
            'deepface': types.SimpleNamespace(DeepFace=deepface),
            'deepface.modules': modules,
            'deepface.modules.exceptions': exceptions,
        }):
            spec.loader.exec_module(module)
        with patch.object(module.IdentityAnalyzer, '_warmup'):
            analyzer = module.IdentityAnalyzer(model_name='test')
        big = numpy.zeros((1080, 1920, 3), dtype=numpy.uint8)
        prepared = analyzer._prepare_image(big)
        self.assertEqual(prepared.shape[:2], (360, 640))

        analyzer._reference = lambda _: [{'embedding': [1.0, 0.0]}]
        deepface.represent.side_effect = FakeSpoofDetected("spoof")
        result = analyzer.compare(b'ref', big)
        self.assertEqual(result['reason'], 'spoof_suspected')
        self.assertFalse(result['match'])
        deepface.represent.side_effect = None
        deepface.represent.return_value = [{'embedding': [1.0, 0.0], 'facial_area': {'w': 100, 'h': 100}}]
        self.assertTrue(analyzer.compare(b'ref', big)['match'])
        self.assertEqual(deepface.represent.call_args.kwargs['img_path'].shape[:2], (360, 640))

        # Tiny <60px Haar collar/background false-positive box alongside a real >=60px face must not break match
        deepface.represent.return_value = [
            {'embedding': [0.0, 1.0], 'facial_area': {'w': 56, 'h': 56}},
            {'embedding': [1.0, 0.0], 'facial_area': {'w': 113, 'h': 113}},
        ]
        self.assertTrue(analyzer.compare(b'ref', big)['match'])

        # Two real >=60px faces must still be rejected
        deepface.represent.return_value = [
            {'embedding': [1.0, 0.0], 'facial_area': {'w': 95, 'h': 95}},
            {'embedding': [1.0, 0.0], 'facial_area': {'w': 113, 'h': 113}},
        ]
        self.assertFalse(analyzer.compare(b'ref', big)['match'])
