"""Crash only the disposable production stack owned by the test runner."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import unittest
import urllib.error
import urllib.request
from uuid import uuid4

import contract_client as core
from exam_fixture import ExamFixture


def docker(*args):
    return subprocess.check_output(["docker", *args], text=True, timeout=60).strip()


@unittest.skipUnless(core.is_disposable_contract_env(), "Requires disposable API")
class Recovery(ExamFixture):
    record_question_activity = True

    def test_crash_recovery(self):
        api = os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"]
        db = os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"]
        self.assertRegex(api, r"^examguardian-contract-api-[0-9a-f]{10}$")
        self.assertEqual(db, api.replace("-api-", "-db-"))
        network = api.replace("-api-", "-")
        for container in (api, db):
            self.assertIn(network, docker("inspect", "-f", "{{json .NetworkSettings.Networks}}", container))
        self.assertEqual(docker("port", api, "8080/tcp"), core.URL.removeprefix("http://"))
        self.assertIn(api.replace("-api-", "-pgdata-"), docker("inspect", "-f", "{{json .Mounts}}", db))

        # A fresh proxy must start without an AI DNS entry. Never relax admission.
        config = Path(__file__).resolve().parents[1] / "monitor" / "nginx.conf"
        edge = docker("run", "-d", "--network", network, "-p", "127.0.0.1::80", "--mount",
                      f"type=bind,source={config},target=/etc/nginx/conf.d/default.conf,readonly",
                      "nginx:alpine")
        self.addCleanup(docker, "rm", "-f", edge)
        proxy = "http://" + docker("port", edge, "80/tcp")
        self.addCleanup(setattr, core, "URL", core.URL)
        core.URL = proxy
        self.wait_for_api()
        self.assertIn(core.request("/verify/challenge")[0], (502, 503, 504))
        _, _, login, password = self.students[0]
        self.assertEqual(core.request("/api/Auth/login", "POST",
                                      dict(login=login, password=password))[0], 200)
        self.assertIn(self.start(admissionToken="")[0], (400, 401, 403))
        qid = str(self.exam["questions"][0]["id"])
        attempts = []
        for i, (_, token, _, _) in enumerate(self.students):
            code, session = self.start(i, supportsAnswerRevisions=True, supportsRecordingOptions=True)
            self.assertEqual(code, 200, session)
            sid = session["id"]
            self.assertEqual(session["answerRevision"], 0)
            attempts.append((sid, token))
            self.assertEqual(self.save(sid, token, {qid: i}, 1)[0], 200)
            event = dict(time=0, question=1, activity="answer", state="activity", aspect=1,
                         promptTop=0, promptBottom=0, scroll=0, calibration=0)
            self.assertEqual(core.request(f"/api/video/{sid}/timeline", "POST",
                                          dict(eventId=str(uuid4()), rows=[event]), token)[0], 200)
            self.assertEqual(core.upload_video(sid, 1, token)[0], 200)

        sid, token = attempts[0]
        # Read only HTTP headers, discard the receipt after commit and retry after SIGKILL.
        req = urllib.request.Request(f"{proxy}/api/ExamSessions/{sid}/answers",
            json.dumps({qid: 1}).encode(), method="PUT", headers={
                "Authorization": "Bearer " + token, "Content-Type": "application/json",
                "X-Answer-Revision": "2", **core.CAPABILITIES[token]})
        with urllib.request.urlopen(req, timeout=10) as response:
            self.assertEqual(response.status, 200)
        receipt = self.journal(sid)["questions"][0]["savedAt"]
        self.assertIsNotNone(receipt)
        for service in (api, db):
            docker("kill", service)
            docker("start", service)
            self.wait_for_api()
            for i, (attempt, auth) in enumerate(attempts):
                version = 2 if i == 0 else 1
                code, snapshot = core.request(f"/api/ExamSessions/{attempt}", token=self.teacher)
                self.assertEqual(code, 200, snapshot)
                self.assertEqual((snapshot["answerRevision"], snapshot["savedAnswers"]), (version, {qid: 1}))
                self.assertEqual(self.save(attempt, auth, {qid: 1}, version)[0], 200)
                journal = self.journal(attempt)
                self.assertEqual(len(journal["events"]), 1)
                chunks = core.request(f"/api/video/{attempt}/chunks?stream=camera", token=self.teacher)[1]
                self.assertEqual(len(chunks), 1)
                data = core.request(chunks[0]["url"], token=self.teacher)[1]
                self.assertEqual(hashlib.sha256(data).digest(), hashlib.sha256(
                    Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).read_bytes()).digest())
            self.assertEqual(self.journal(sid)["questions"][0]["savedAt"], receipt)
            self.assertEqual(self.save(sid, token, {qid: 0}, 1)[0], 409)
            self.assertEqual(self.save(sid, token, {qid: 0}, 2)[0], 409)
            self.assertEqual(self.save(sid, token, {qid: 0}, None)[0], 409)

        submit = f"/api/Exams/{self.exam['id']}/submit"
        stale = dict(sessionId=sid, answers={qid: 0}, answerRevision=1)
        self.assertEqual(core.request(submit, "POST", stale, token)[0], 409)
        for i, (attempt, auth) in enumerate(attempts):
            self.assertEqual(self.save(attempt, auth, {qid: i}, 3)[0], 200)
            body = dict(sessionId=attempt, answers={qid: i}, answerRevision=3)
            for _ in range(2):
                code, result = core.request(submit, "POST", body, auth)
                self.assertEqual(code, 200, result)
                self.assertEqual(result["score"], 100 if i == 0 else 0)
                self.assertEqual(result["session"]["savedAnswers"], {qid: i})

    def wait_for_api(self):
        for _ in range(60):
            try:
                if core.request("/api/Exams", token=self.teacher)[0] == 200:
                    return
            except (urllib.error.URLError, ConnectionError, TimeoutError):
                pass
            time.sleep(.5)
        self.fail("Core unavailable through Nginx")

    def save(self, sid, token, answers, revision):
        headers = {"X-Answer-Revision": str(revision)} if revision is not None else {}
        return core.request(f"/api/ExamSessions/{sid}/answers", "PUT", answers, token, extra_headers=headers)

    def journal(self, sid):
        code, journal = core.request(f"/api/video/{sid}/timeline/questions", token=self.teacher)
        self.assertEqual(code, 200, journal)
        return journal


if __name__ == "__main__":
    unittest.main(verbosity=2)
