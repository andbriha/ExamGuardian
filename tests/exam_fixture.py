"""Shared test data and attempt lifecycle. No test scenarios live here."""

import os
import subprocess
import time
import unittest
from uuid import uuid4

from contract_client import (
    AI_KEY,
    CAPABILITIES,
    JWT_ISSUER,
    is_disposable_contract_env,
    jwt_token,
    request,
)


@unittest.skipUnless(
    is_disposable_contract_env(),
    "Requires explicitly configured disposable test API",
)
class ExamFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        status, login = request(
            "/api/Auth/login",
            "POST",
            {
                "login": "admin",
                "password": os.environ.get(
                    "EXAMGUARDIAN_TEST_PASSWORD", "password12345"
                ),
            },
        )
        assert status == 200, login
        cls.teacher = login["response"]["accessToken"]

    def setUp(self):
        self.students = []
        for _ in range(getattr(self, "student_count", 2)):
            login = "test_" + uuid4().hex
            password = "Integration-Test-Password-2026!"
            status, student = request(
                "/api/Students",
                "POST",
                {
                    "fullName": "Contract participant",
                    "login": login,
                    "password": password,
                    "group": "TEST",
                    "role": "Student",
                },
                self.teacher,
            )
            self.assertEqual(status, 201, student)
            status, auth = request(
                "/api/Auth/login", "POST", {"login": login, "password": password}
            )
            self.assertEqual(status, 200, auth)
            self.students.append(
                (student["id"], auth["response"]["accessToken"], login, password)
            )
        count = getattr(self, "question_count", 1)
        status, self.exam = request(
            "/api/Exams",
            "POST",
            {
                "title": "Contract " + uuid4().hex,
                "durationMinutes": 60,
                "recordQuestionActivity": getattr(self, "record_question_activity", False),
                "requireDeskCamera": getattr(self, "require_desk_camera", False),
                "questions": [
                    {
                        "text": (f"Question {n + 1}. " if count > 1 else "")
                        + "Select the first answer",
                        "points": 2,
                        "correctIndex": 0,
                        "options": ["First", "Second"],
                    }
                    for n in range(count)
                ],
            },
            self.teacher,
        )
        self.assertEqual(status, 201, self.exam)

    def admission(self, student=0, exam_id=None, **overrides):
        claims = {
            "sub": self.students[student][0],
            "exam_id": str(exam_id or self.exam["id"]),
            "purpose": "admission",
            "jti": uuid4().hex,
            "iss": JWT_ISSUER,
            "aud": "ExamGuardianAdmission",
            "exp": int(time.time()) + 120,
        }
        claims.update(overrides)
        return jwt_token(claims)

    def start(self, student=0, **overrides):
        body = {"examId": self.exam["id"], "admissionToken": self.admission(student), "questionFormatVersion": 1,
                "consentAccepted": True, "consentPolicyVersion": "2026-12-v2"}
        body.update(overrides)
        status, result = request(
            "/api/ExamSessions/start", "POST", body, self.students[student][1]
        )
        if status == 200:
            CAPABILITIES[self.students[student][1]] = {
                "X-Session-Token": result["attemptToken"],
                "X-Evidence-Token": result["evidenceToken"],
            }
        return status, result

    def execute_fixture_sql(self, statement):
        subprocess.run(
            [
                "docker",
                "exec",
                os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"],
                "psql",
                "-U",
                "tester",
                "-d",
                "examguardian_test",
                "-c",
                statement,
            ],
            check=True,
            capture_output=True,
            timeout=10,
        )

    def analysis_session(self, attempt, index=0):
        return request(
            f"/api/internal/sessions/{attempt['id']}?studentId={self.students[index][0]}",
            extra_headers={
                "X-Api-Key": AI_KEY,
                "X-Session-Token": attempt["attemptToken"],
            },
        )
