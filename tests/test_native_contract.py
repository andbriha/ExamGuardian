"""Actual Qt HTTP admission/clock/answers/submission contract against the disposable API."""
import json
import os
import subprocess
import unittest
from uuid import uuid4
from exam_fixture import ExamFixture
import contract_client as contracts

@unittest.skipUnless(os.environ.get('EXAMGUARDIAN_NATIVE_CLIENT') and contracts.is_disposable_contract_env(),'Requires explicit native test runner and disposable API')
class NativeWireContract(unittest.TestCase):
    def setUp(self):
        ExamFixture.setUpClass()
        fixture=ExamFixture()
        fixture.question_count = 2
        fixture.setUp()
        self.fixture = fixture
        _, _, login, password = fixture.students[0]
        env=os.environ.copy()
        if os.environ.get("EXAMGUARDIAN_TEST_CA"):
            port = os.environ["EXAMGUARDIAN_TEST_TLS_PORT"]
            self.assertTrue(contracts.is_disposable_loopback_url(f"http://127.0.0.1:{port}"))
            env["EXAMGUARDIAN_TEST_URL"] = f"https://127.0.0.1:{port}"
        env.update(EXAMGUARDIAN_URL=env["EXAMGUARDIAN_TEST_URL"],QT_QPA_PLATFORM='offscreen',QT_QUICK_BACKEND='software',
            EXAMGUARDIAN_TEST_STUDENT_LOGIN=login,EXAMGUARDIAN_TEST_STUDENT_PASSWORD=password,
            EXAMGUARDIAN_TEST_EXAM_ID=str(fixture.exam['id']),EXAMGUARDIAN_TEST_ADMISSION=fixture.admission(),
            EXAMGUARDIAN_TEST_DURATION='3600',EXAMGUARDIAN_TEST_SCORE='100')
        self.env = env
        self.env["EXAMGUARDIAN_TEST_RUN_ID"] = str(uuid4())
        self.answers = {str(q["id"]): 0 for q in fixture.exam["questions"]}

    def run_client(self, phase, answers, expected_exit=0):
        self.env.update(EXAMGUARDIAN_TEST_PHASE=phase, EXAMGUARDIAN_TEST_ANSWERS=json.dumps(answers))
        result = subprocess.run([self.env["EXAMGUARDIAN_NATIVE_CLIENT"]], env=self.env,
                                capture_output=True, timeout=45)
        self.assertEqual(result.returncode, expected_exit, result.stderr.decode("utf-8", errors="replace"))

    def session(self):
        student_id = self.fixture.students[0][0]
        status, sessions = contracts.request(f"/api/ExamSessions/by-student/{student_id}", token=self.fixture.teacher)
        self.assertEqual(status, 200)
        self.assertEqual(len(sessions), 1)
        return sessions[0]

    def test_native_login_clock_autosave_and_submission(self):
        self.run_client("normal", self.answers)
        session = self.session()
        self.assertTrue(session["isFinished"])
        self.assertEqual(session["score"], 100)
        self.assertEqual(session["consentPolicyVersion"], "2026-12-v2")
        self.assertIsNotNone(session["consentAcceptedAtUtc"])

    def test_refresh_retries_after_outage_without_reopening_attempt(self):
        self.run_client("refresh", self.answers)
        final = self.session()
        self.assertEqual(final["score"], 100)
        self.assertEqual(final["status"], "Completed")

    def test_offline_until_deadline_grades_last_server_snapshot(self):
        self.fixture.execute_fixture_sql(f'''UPDATE "Exams" SET "ScheduledStartTime" =
            NOW() - INTERVAL '59 minutes 48 seconds' WHERE "Id"={int(self.fixture.exam['id'])}''')
        self.env["EXAMGUARDIAN_TEST_DURATION"] = "12"
        self.run_client("deadline", self.answers)
        final = self.session()
        self.assertEqual(final["status"], "TimedOut")
        self.assertEqual(final["savedAnswers"], self.answers)
        self.assertEqual(final["score"], 100)

    def test_resume_offline_edit_after_process_exit(self):
        first, second = self.answers
        self.run_client("interrupt", {first: 0}, expected_exit=42)
        original = self.session()
        self.assertFalse(original["isFinished"])
        self.assertEqual(original["savedAnswers"], {})

        sid = original["id"]
        def approve_restart(send=True):
            path = f"/api/ExamSessions/{sid}/interruption"
            if send:
                self.assertEqual(contracts.request(path, "POST", {"reason": "Power failure"},
                                                   self.fixture.students[0][1])[0], 200)
            status, appeal = contracts.request(path, token=self.fixture.teacher)
            self.assertEqual(status, 200)
            decision = {"allow": True, "notes": "Verified outage", "at": appeal["at"]}
            self.assertEqual(contracts.request(path + "/decision", "POST", decision, self.fixture.teacher)[0], 200)

        self.assertEqual(self.fixture.start()[0], 409)
        approve_restart()
        status, resumed = self.fixture.start()
        self.assertEqual(status, 200)
        self.assertEqual(resumed["id"], sid)
        status, _ = contracts.request(f"/api/ExamSessions/{sid}/answers", "PUT", {second: 0},
                                      self.fixture.students[0][1])
        self.assertEqual(status, 200)
        self.env.update(EXAMGUARDIAN_TEST_SESSION=str(sid), EXAMGUARDIAN_TEST_ADMISSION=self.fixture.admission(),
                        EXAMGUARDIAN_TEST_PHASE="resume", EXAMGUARDIAN_TEST_ANSWERS=json.dumps(self.answers))
        with subprocess.Popen([self.env["EXAMGUARDIAN_NATIVE_CLIENT"]], env=self.env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as client:
            try:
                self.assertEqual(client.stdout.readline().strip(), "appeal")
                approve_restart(send=False)
                client.communicate("approved\n", timeout=40)
                self.assertEqual(client.returncode, 0)
            finally:
                if client.poll() is None:
                    client.kill()
        final = self.session()
        self.assertEqual(final["id"], sid)
        self.assertEqual(final["deadlineUtc"], original["deadlineUtc"])
        self.assertEqual(final["savedAnswers"], self.answers)
        self.assertTrue(final["isFinished"])
        self.assertEqual(final["score"], 100)

if __name__=='__main__': unittest.main(verbosity=2)
