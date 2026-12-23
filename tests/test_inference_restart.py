"""Restart only the isolated AI container created by run-core-contracts.ps1."""
import hashlib
import os
import subprocess
import time
import unittest
import urllib.error

from exam_fixture import ExamFixture
import contract_client as core
from test_ai_http_contract import AI, call, file_body
from test_two_students import expected_images, media


@unittest.skipUnless(core.URL == "http://127.0.0.1:55111" and core.KEY and
                     AI == "http://127.0.0.1:55112", "Requires disposable API and AI")
class InferenceRestart(unittest.TestCase):
    def test_attempt_survives_restart(self):
        ai = os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"]
        self.assertRegex(ai, r"^examguardian-contract-ai-[0-9a-f]{10}$")
        self.assertEqual(ai.replace("-ai-", "-api-"), os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"])
        ExamFixture.setUpClass()
        fixture = ExamFixture()
        fixture.setUp()
        status, attempt = fixture.start()
        self.assertEqual(status, 200)
        sid = attempt["id"]
        token = fixture.students[0][1]
        frame = media("testsrc2=size=640x360:rate=1", "-frames:v", "1", "-f", "mjpeg")
        body, mime = file_body(frame, "camera.jpg")

        def analyze(tick):
            status, result = call(f"/analyze/frame?session_id={sid}&relative_ts={tick}",
                                  token, attempt["attemptToken"], body, mime)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["status"], "processed")
            self.assertIs(result["violation"], False)
            self.assertNotIn("has_face", result)
            self.assertNotIn("violations", result)
            return result

        def read(path):
            status, data = core.request(path, token=fixture.teacher)
            self.assertEqual(status, 200)
            return data

        # Four capture timestamps within six seconds are required for a face_missing episode.
        for tick in (0, 1, 2):
            analyze(tick)
        self.assertEqual([v for v in read(f"/api/Violations/by-session/{sid}") if v["violationType"] == "face_missing"], [])
        started = time.monotonic()
        subprocess.run(["docker", "stop", "--timeout", "15", ai], check=True, timeout=30)
        answers = {str(fixture.exam["questions"][0]["id"]): 0}
        try:
            status, saved = core.request(f"/api/ExamSessions/{sid}/answers", "PUT", answers, token)
            self.assertEqual(status, 200, saved)
            self.assertEqual(saved["savedAnswers"], answers)
            self.assertEqual(core.upload_video(sid, 1, token)[0], 200)
        finally:
            subprocess.run(["docker", "start", ai], check=True, timeout=30)
        for _ in range(120):
            try:
                status, health = call("/health/ready")
                if status == 200 and health["ready"]:
                    break
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(1)
        else:
            self.fail("Inference did not restart")
        print("AI downtime including Core requests (s)", round(time.monotonic() - started, 2))
        # Replay the next captured frame after reconnecting, then retry the same timestamp.
        analyze(3)
        analyze(3)
        for _ in range(50):
            if call("/health/ready")[1]["delivery"] == {"pending": 0, "failed": 0}:
                break
            time.sleep(.2)
        else:
            self.fail("Delivery did not drain")
        events = [v for v in read(f"/api/Violations/by-session/{sid}") if v["violationType"] == "face_missing"]
        self.assertEqual(len(events), 1)
        preview, evidence = expected_images([frame])[0]
        self.assertEqual(hashlib.sha256(read(events[0]["evidenceUrl"])).hexdigest(), evidence)
        self.assertEqual(hashlib.sha256(read(f"/api/ExamSessions/{sid}/preview")).hexdigest(), preview)
        self.assertEqual(read(f"/api/ExamSessions/{sid}")["savedAnswers"], answers)
        chunks = read(f"/api/video/{sid}/chunks")
        self.assertEqual(len(chunks), 1)
        with open(os.environ["EXAMGUARDIAN_TEST_VIDEO"], "rb") as original:
            self.assertTrue(read(chunks[0]["url"]) == original.read())


if __name__ == "__main__":
    unittest.main(verbosity=2)
