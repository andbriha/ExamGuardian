import unittest
from core.pose_coordinates import (
    anatomical_yaw,
    evaluate_baseline_pose,
    frontal_relative,
    relative_pitch,
    update_pose_baseline,
)

class PoseDirection(unittest.TestCase):
    def test_pitch_is_invariant_to_face_size_and_position(self):
        value = relative_pitch(.55, .3, .7)
        self.assertAlmostEqual(value, relative_pitch(.275, .15, .35))
        self.assertAlmostEqual(value, relative_pitch(.65, .4, .8))

    def test_directions_are_from_the_subject_not_the_observer(self):
        self.assertLess(anatomical_yaw(0.56,0.3,0.7),-0.1) # own left, nose moves image-right
        self.assertGreater(anatomical_yaw(0.44,0.3,0.7),0.1) # own right, nose moves image-left
        self.assertAlmostEqual(anatomical_yaw(0.5,0.3,0.7),0)

    def test_baseline_handles_centered_off_center_and_side_cameras(self):
        # Centered camera
        centered = {}
        for t in range(12):
            centered = update_pose_baseline(centered, 0.01 if t % 2 else -0.01, 0.0, t)
        self.assertTrue(centered["ready"])
        self.assertFalse(centered["camera_off_center"])
        self.assertEqual(evaluate_baseline_pose(0.05, 0.0, centered), [])
        right = evaluate_baseline_pose(0.24, 0.0, centered)
        self.assertEqual([v["type"] for v in right], ["looking_away_right"])
        self.assertEqual(right[0]["confidence"], 0.0)

        # 10 cm off-center camera (resting yaw around -0.12)
        shifted = {}
        for t in range(12):
            shifted = update_pose_baseline(shifted, -0.12, 0.03, t)
        self.assertFalse(shifted["camera_off_center"])
        self.assertEqual(evaluate_baseline_pose(-0.20, 0.03, shifted), [])
        self.assertTrue(frontal_relative({"yaw": -0.12, "eyes_closed": 0.0, "mouth": 0.0}, shifted["yaw0"]))
        left = evaluate_baseline_pose(-0.35, 0.03, shifted)
        self.assertEqual([v["type"] for v in left], ["looking_away_left"])

        # 20 cm side-mounted camera (resting yaw around -0.30)
        side = {}
        for t in range(60):
            side = update_pose_baseline(side, -0.30, 0.0, t)
        self.assertTrue(side["frozen"])
        self.assertNotIn("yaws", side)
        self.assertTrue(side["camera_off_center"])
        obs = evaluate_baseline_pose(-0.30, 0.0, side)
        self.assertEqual([v["type"] for v in obs], ["camera_off_center"])
        self.assertFalse(frontal_relative({"yaw": -0.30, "eyes_closed": 0.0, "mouth": 0.0}, side["yaw0"]))

if __name__=='__main__': unittest.main()
