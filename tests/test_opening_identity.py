"""Optional real-model contract using two local, labelled video fixtures."""

import base64
import unittest

import contract_client as api
import test_manual_checkin_contract as manual


@unittest.skipUnless(api.is_disposable_ai_contract_env(), "Requires disposable Core + AI")
class OpeningIdentity(manual.ExamFixture):
    prepare_waiting_room = manual.ManualCheckInContract.prepare_waiting_room

    @staticmethod
    def frame(name, second):
        import cv2
        from replay_media import ROOT
        video = cv2.VideoCapture(str(ROOT / (name + ".mp4")))
        try:
            video.set(cv2.CAP_PROP_POS_MSEC, second * 1000)
            ok, frame = video.read()
            if not ok:
                raise ValueError("Missing realism video: " + name)
            return base64.b64encode(cv2.imencode(".jpg", frame)[1]).decode()
        finally:
            video.release()

    def test_different_student_requires_review(self):
        self.check_frame("real_face_impostor_p02", False)

    def test_same_student(self):
        self.check_frame("real_face_honest_p01", True)

    def check_frame(self, name, expected):
        reference = self.frame("real_face_honest_p01", 0)
        _, _, url, ready, token = self.prepare_waiting_room(reference)
        status, result = api.request(url, "POST", {
            "challenge": ready["challenge"], "photo": self.frame(name, 2),
        }, token)
        self.assertEqual(status, 200)
        self.assertEqual(bool(result["admissionToken"]), expected, result["status"])
        self.assertEqual(result["openingReview"], not expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
