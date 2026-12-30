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
            liveness = Mock()
            liveness.analyze_continuous.return_value = {"has_face": True, "roll_degrees": 0}
            analyzer = module.IdentityAnalyzer(model_name='test', liveness=liveness)
        analyzer._decode=lambda data:data
        old=analyzer._reference(b'old photo');new=analyzer._reference(b'new photo')
        self.assertNotEqual(old,new)
        self.assertEqual(analyzer._reference(b'new photo'),new)
        self.assertEqual(deepface.represent.call_count,2)
        self.assertEqual(liveness.analyze_continuous.call_count, 2)
        for index in range(63):
            analyzer._reference(bytes([index]))
        analyzer._reference(b'new photo')
        self.assertEqual(deepface.represent.call_count, 65)
        analyzer._reference(b'old photo')
        self.assertEqual(deepface.represent.call_count, 66)

        tilted = numpy.zeros((360, 640, 3), dtype=numpy.uint8)
        tilted[40:80, 300:340] = 255
        analyzer._decode = lambda _: tilted
        liveness.analyze_continuous.return_value = {
            "has_face": True, "roll_degrees": 28, "face_box": [.2, .2, .8, .8]
        }
        aligned = analyzer._reference(b'tilted')
        self.assertFalse(numpy.array_equal(aligned[0]['embedding'], tilted))
        self.assertIs(analyzer._reference(b'tilted'), aligned)
        self.assertEqual(liveness.analyze_continuous.call_count, 67)
        liveness.analyze_continuous.return_value = {"has_face": False, "quality_reason": "multiple_faces"}
        self.assertEqual(analyzer._reference(b'group'), [])
        self.assertEqual(deepface.represent.call_count, 67)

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
        self.assertFalse(deepface.represent.call_args.kwargs['align'])

        # MediaPipe roll alignment rotates tilted frames (15..45 deg) before OpenCV face crop
        tilted = numpy.zeros((360, 640, 3), dtype=numpy.uint8)
        tilted[40:80, 300:340] = 255
        self.assertTrue(analyzer.compare(b'ref', tilted, check_spoof=False, alignment=(28.0, 0.5, 0.5))['match'])
        rotated_sent = deepface.represent.call_args.kwargs['img_path']
        self.assertFalse(numpy.array_equal(rotated_sent, tilted))
        self.assertFalse(deepface.represent.call_args.kwargs['align'])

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
        for detections in (deepface.represent.return_value, []):
            deepface.represent.return_value = detections
            result = analyzer.compare(b'ref', big)
            self.assertFalse(result['match'])
            self.assertEqual(result['reason'], 'no_face_detected')
            self.assertIsNone(result['distance'])


class FaceAlignmentGeometryTests(unittest.TestCase):
    def test_roll_thresholds_and_in_memory_alignment(self):
        import math
        from core.face_alignment import align_frame, alignment_for
        from core.pose_coordinates import eye_roll_degrees, identity_pose_ready

        pt = lambda x, y: types.SimpleNamespace(x=x, y=y)
        self.assertAlmostEqual(eye_roll_degrees(pt(0.35, 0.40), pt(0.65, 0.40), 640, 360), 0.0, places=3)
        self.assertAlmostEqual(
            eye_roll_degrees(pt(0.35, 0.35), pt(0.65, 0.50), 640, 360),
            math.degrees(math.atan2(0.15 * 360, 0.30 * 640)),
            places=3,
        )
        self.assertIsNone(eye_roll_degrees(pt(0.65, 0.40), pt(0.35, 0.40), 640, 360))

        base_pose = {"has_face": True, "quality_reason": None, "face_box": [0.3, 0.2, 0.7, 0.8]}
        self.assertTrue(identity_pose_ready({**base_pose, "roll_degrees": 12.0}))
        self.assertIsNone(alignment_for({**base_pose, "roll_degrees": 12.0}))

        aligned_spec = alignment_for({**base_pose, "roll_degrees": 31.5})
        self.assertEqual(aligned_spec, (31.5, 0.5, 0.5))

        extreme_pose = {**base_pose, "roll_degrees": 52.0}
        self.assertFalse(identity_pose_ready(extreme_pose))
        self.assertIsNone(alignment_for(extreme_pose))

        canvas = numpy.zeros((120, 160, 3), dtype=numpy.uint8)
        self.assertIs(align_frame(canvas, None), canvas)
        with self.assertRaises(ValueError):
            align_frame(canvas, (10.0, 0.5, 0.5))
        with self.assertRaises(ValueError):
            align_frame(canvas, (55.0, 0.5, 0.5))
