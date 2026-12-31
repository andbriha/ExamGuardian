"""Manual examiner check-in fallback: live prompt, side-by-side review, audit and waiting room."""
import base64
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import json
import os
import subprocess
import unittest
from uuid import uuid4

import contract_client as c
from exam_fixture import ExamFixture

API = os.environ.get("EXAMGUARDIAN_TEST_API_CONTAINER", "")
DB = os.environ.get("EXAMGUARDIAN_TEST_DB_CONTAINER", "")

from jpeg_fixture import SAMPLE_JPEG_B64, SAMPLE_JPEG

INVALID_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"



@unittest.skipUnless(
    c.is_disposable_contract_env() and API.startswith("examguardian-") and DB.startswith("examguardian-"),
    "Requires explicitly disposable contract containers",
)
class ManualCheckInContract(ExamFixture):
    def _create_other_examiner(self):
        login = "other_examiner_" + uuid4().hex[:8]
        password = "Other-Examiner-Password-2026!"
        status, created = c.request(
            "/api/Students",
            "POST",
            {"fullName": "Other Examiner", "login": login, "password": password, "group": "OTHER", "role": "Student"},
            self.teacher,
        )
        self.assertEqual(status, 201, created)
        self.execute_fixture_sql(f'''UPDATE "Users" SET "Role"='Examiner' WHERE "Id"='{created["id"]}';''')
        status, auth = c.request("/api/Auth/login", "POST", {"login": login, "password": password})
        self.assertEqual(status, 200, auth)
        return auth["response"]["accessToken"]

    def test_manual_checkin_approve_starts_session_logs_audit_and_allows_grade_export(self):
        student_id, student_token, student_login, student_pw = self.students[0]
        exam_id = self.exam["id"]

        # 1. Student prepares a manual check-in prompt.
        status, prepared = c.request(f"/api/Exams/{exam_id}/admission-requests/prepare", "POST", {}, student_token)
        self.assertEqual(status, 201, prepared)
        req_id = prepared["id"]
        self.assertEqual(len(prepared["verificationCode"]), 4)
        self.assertIn(prepared["verificationCode"], prepared["promptText"])

        for invalid in (INVALID_JPEG, SAMPLE_JPEG[:300] + b"\xff\xd9"):
            self.assertEqual(c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}/submit", "POST",
                {"verificationPhoto": base64.b64encode(invalid).decode(), "cleanFacePhoto": SAMPLE_JPEG_B64}, student_token)[0], 400)
        # 2. Student submits live JPEG frame + failure reason + note.
        status, submitted = c.request(
            f"/api/Exams/{exam_id}/admission-requests/{req_id}/submit",
            "POST",
            {"verificationPhoto": SAMPLE_JPEG_B64, "cleanFacePhoto": SAMPLE_JPEG_B64, "failureReason": "Face mismatch after glare", "studentNote": "Corrective glasses glare"},
            student_token,
        )
        self.assertEqual(status, 200, submitted)
        self.assertEqual(submitted["status"], "Pending")

        # 3. Unrelated examiner is isolated (404 on pending, photo, and decision).
        other_examiner = self._create_other_examiner()
        self.assertEqual(c.request(f"/api/Exams/{exam_id}/admission-requests/pending", token=other_examiner)[0], 404)
        self.assertEqual(c.request(f"/api/admission-requests/{req_id}/photo", token=other_examiner)[0], 404)
        self.assertEqual(
            c.request(f"/api/admission-requests/{req_id}/decision", "POST", {"approve": True, "verificationBasis": "KnownStudent", "notes": "IDOR attempt"}, other_examiner)[0],
            404,
        )

        # 4. Exam owner reviews pending list and live photo, then approves with written notes.
        status, pending = c.request(f"/api/Exams/{exam_id}/admission-requests/pending", token=self.teacher)
        self.assertEqual(status, 200, pending)
        self.assertEqual([r["id"] for r in pending], [req_id])
        self.assertEqual(pending[0]["verificationCode"], prepared["verificationCode"])

        status, photo_bytes = c.request(f"/api/admission-requests/{req_id}/photo", token=self.teacher)
        self.assertEqual(status, 200)
        self.assertTrue(photo_bytes.startswith(b"\xff\xd8"))
        self.assertNotIn(b"checkin-private-marker", photo_bytes)
        self.assertEqual(c.request(f"/api/admission-requests/{req_id}/face", token=self.teacher)[0], 200)

        self.assertEqual(
            c.request(f"/api/admission-requests/{req_id}/decision", "POST", {"approve": True, "verificationBasis": "KnownStudent", "notes": "   "}, self.teacher)[0],
            400,
        )
        status, decided = c.request(
            f"/api/admission-requests/{req_id}/decision",
            "POST",
            {"approve": True, "verificationBasis": "KnownStudent", "notes": "Recognized student and verified the finger prompt"},
            self.teacher,
        )
        self.assertEqual(status, 200, decided)
        self.assertEqual(decided["status"], "ApprovedReady")

        # 5. Student polls for approval and receives a login-bound manual admission token.
        status, polled = c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=student_token)
        self.assertEqual(status, 200, polled)
        self.assertEqual(polled["status"], "ApprovedReady")
        self.assertTrue(polled["open"])
        manual_token = polled["admissionToken"]
        self.assertTrue(manual_token)

        # A second login session for the same student cannot poll or spend another session's token.
        status, second_login = c.request("/api/Auth/login", "POST", {"login": student_login, "password": student_pw})
        self.assertEqual(status, 200, second_login)
        second_token = second_login["response"]["accessToken"]
        self.assertEqual(c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=second_token)[0], 404)
        self.assertEqual(
            c.request(
                "/api/ExamSessions/start",
                "POST",
                {"examId": exam_id, "admissionToken": manual_token, "questionFormatVersion": 1, "consentAccepted": True, "consentPolicyVersion": "2026-12-v2"},
                second_token,
            )[0],
            400,
        )

        # 6. Original student starts the session using the manual token.
        status, started = c.request(
            "/api/ExamSessions/start",
            "POST",
            {"examId": exam_id, "admissionToken": manual_token, "questionFormatVersion": 1, "consentAccepted": True, "consentPolicyVersion": "2026-12-v2"},
            student_token,
        )
        self.assertEqual(status, 200, started)
        sid = started["id"]
        c.CAPABILITIES[student_token] = {
            "X-Session-Token": started["attemptToken"],
            "X-Evidence-Token": started["evidenceToken"],
        }

        # Replaying the same manual admission token fails.
        self.assertIn(
            c.request(
                "/api/ExamSessions/start",
                "POST",
                {"examId": exam_id, "admissionToken": manual_token, "questionFormatVersion": 1, "consentAccepted": True, "consentPolicyVersion": "2026-12-v2"},
                student_token,
            )[0],
            (400, 409),
        )

        # Verify IntegrityHistoryJson records ManualCheckInApproved and reference photo exists on disk.
        _, detail = c.request(f"/api/ExamSessions/{sid}", token=self.teacher)
        history = json.loads(detail["integrityHistoryJson"])
        manual_entries = [h for h in history if h.get("verdict") == "ManualCheckInApproved"]
        self.assertEqual(len(manual_entries), 1, history)
        self.assertEqual(detail["checkInMethod"], "ManualExaminerReview")
        self.assertEqual(c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}/cancel", "POST", {}, student_token)[0], 409)
        self.assertEqual(manual_entries[0]["verificationCode"], prepared["verificationCode"])
        self.assertEqual(manual_entries[0]["notes"], "Recognized student and verified the finger prompt")

        admission_id = subprocess.run(
            ["docker", "exec", DB, "psql", "-U", "tester", "-d", "examguardian_test", "-At", "-c",
             f'SELECT "AdmissionId" FROM "Sessions" WHERE "Id"={int(sid)};'],
            check=True, capture_output=True, text=True,
        ).stdout.strip()
        self.assertTrue(admission_id.startswith("manual_"), admission_id)
        ref_check = subprocess.run(["docker", "exec", API, "test", "-f", f"/app/InferenceImages/references/{admission_id}.jpg"])
        self.assertEqual(ref_check.returncode, 0)

        # 7. Complete, accept, and export grades — manual check-in must remain export-eligible.
        self.assertEqual(c.upload_video(sid, 1, student_token)[0], 200)
        self.assertEqual(c.upload_video(sid, 1, student_token, stream="screen")[0], 200)
        answers = {str(self.exam["questions"][0]["id"]): 0}
        self.assertEqual(c.request(f"/api/Exams/{exam_id}/submit", "POST", {"sessionId": sid, "answers": answers}, student_token)[0], 200)
        self.assertEqual(c.request(f"/api/video/{sid}/finalize", "POST", {"camera": 1, "screen": 1}, student_token)[0], 200)
        status, archive = c.request(f"/api/report-archive?examId={exam_id}&group=TEST&search={student_login}",
                                    token=self.teacher)
        self.assertEqual(status, 200)
        record = next(row for row in archive["sessions"] if row["id"] == sid)
        self.assertEqual(record["checkInMethod"], detail["checkInMethod"])
        self.assertNotIn("admissionId", record)
        self.assertNotIn("previousAdmissionIds", record)
        self.assertEqual(
            c.request(f"/api/ExamSessions/{sid}/review", "POST", {"verdict": "Accepted", "notes": "Manual check-in verified"}, self.teacher)[0],
            200,
        )
        status, csv_bytes = c.request(f"/api/Exams/{exam_id}/grades?group=TEST", token=self.teacher)
        self.assertEqual(status, 200, csv_bytes)
        self.assertIn(",100", csv_bytes.decode() if isinstance(csv_bytes, (bytes, bytearray)) else str(csv_bytes))

        # 8. Audit trail recorded both photo view and approval.
        status, audit_rows = c.request(f"/api/privacy/audit?studentId={student_id}&limit=50", token=self.teacher)
        self.assertEqual(status, 200, audit_rows)
        actions = {row["action"] for row in audit_rows}
        self.assertIn("ManualAdmissionPhotoViewed", actions)
        self.assertIn("ManualAdmissionApproved", actions)

    def test_manual_checkin_deny_deletes_photo_and_blocks_start(self):
        _, student_token, _, _ = self.students[0]
        exam_id = self.exam["id"]
        status, prepared = c.request(f"/api/Exams/{exam_id}/admission-requests/prepare", "POST", {}, student_token)
        self.assertEqual(status, 201, prepared)
        req_id = prepared["id"]
        self.assertEqual(
            c.request(
                f"/api/Exams/{exam_id}/admission-requests/{req_id}/submit",
                "POST",
                {"verificationPhoto": SAMPLE_JPEG_B64, "cleanFacePhoto": SAMPLE_JPEG_B64, "failureReason": "No face"},
                student_token,
            )[0],
            200,
        )
        status, decided = c.request(
            f"/api/admission-requests/{req_id}/decision",
            "POST",
            {"approve": False, "notes": "Unable to confirm identity"},
            self.teacher,
        )
        self.assertEqual(status, 200, decided)
        self.assertEqual(decided["status"], "Denied")

        # Staging JPEG must be deleted immediately on denial.
        self.assertEqual(c.request(f"/api/admission-requests/{req_id}/photo", token=self.teacher)[0], 404)
        status, polled = c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=student_token)
        self.assertEqual(status, 200, polled)
        self.assertEqual(polled["status"], "Denied")
        self.assertEqual(polled["reviewerNotes"], "Unable to confirm identity")
        self.assertIsNone(polled["admissionToken"])

    def pending_request(self, index=0):
        _, token, _, _ = self.students[index]
        url = f"/api/Exams/{self.exam['id']}/admission-requests"
        status, prepared = c.request(url + "/prepare", "POST", {}, token)
        self.assertEqual(status, 201, prepared)
        rid = prepared["id"]
        req = f"{url}/{rid}"
        review = f"/api/admission-requests/{rid}"
        status, body = c.request(req + "/submit", "POST", {"verificationPhoto": SAMPLE_JPEG_B64,
                                 "cleanFacePhoto": SAMPLE_JPEG_B64}, token)
        self.assertEqual(status, 200, body)
        for kind in ("photo", "face"):
            self.assertEqual(c.request(review + "/" + kind, token=self.teacher)[0], 200)
        return rid, req, review, token

    def reference_path(self, rid):
        query = f'SELECT "AdmissionId" FROM "AdmissionRequests" WHERE "Id"={int(rid)}'
        key = subprocess.check_output(["docker", "exec", DB, "psql", "-U", "tester", "-d",
                                      "examguardian_test", "-At", "-c", query], text=True).strip()
        self.assertTrue(key.startswith("manual_"))
        return "/app/InferenceImages/references/" + key + ".jpg"

    def exists(self, path):
        return subprocess.run(["docker", "exec", API, "test", "-f", path]).returncode == 0

    def test_cancel_races_decision_and_removes_both_frames(self):
        rid, req, review, token = self.pending_request()
        with ThreadPoolExecutor(2) as pool:
            decision = pool.submit(c.request, review + "/decision", "POST",
                {"approve": True, "verificationBasis": "KnownStudent", "notes": "Known student"}, self.teacher)
            cancel = pool.submit(c.request, req + "/cancel", "POST", {}, token)
        self.assertEqual(cancel.result()[1]["status"], "Cancelled")
        self.assertIn(decision.result()[0], (200, 409))
        self.assertIsNone(c.request(req, token=token)[1]["admissionToken"])
        for suffix in (".jpg", "_face.jpg"):
            self.assertFalse(self.exists(f"/app/InferenceImages/manual-checkin/{rid}{suffix}"))
        if decision.result()[0] == 200:
            self.assertFalse(self.exists(self.reference_path(rid)))

    def test_unused_reference_removed_on_expiry_or_student_deletion(self):
        for i, (student_id, *_) in enumerate(self.students):
            rid, req, review, token = self.pending_request(i)
            decision = {"approve": True, "verificationBasis": "KnownStudent", "notes": "Known student"}
            self.assertEqual(c.request(review + "/decision", "POST", decision, self.teacher)[0], 200)
            path = self.reference_path(rid)
            self.assertTrue(self.exists(path))
            if i:
                self.assertEqual(c.request(f"/api/Students/{student_id}", "DELETE", token=self.teacher)[0], 204)
            else:
                self.execute_fixture_sql(f'UPDATE "AdmissionRequests" SET "ExpiresAtUtc"=NOW() WHERE "Id"={rid}')
                self.assertEqual(c.request(req, token=token)[1]["status"], "Expired")
            self.assertFalse(self.exists(path))

    def test_cancel_after_approval(self):
        _, token, _, _ = self.students[0]
        url = f"/api/Exams/{self.exam['id']}/admission-requests"
        _, prepared = c.request(url + "/prepare", "POST", {}, token)
        rid = prepared["id"]
        req = f"{url}/{rid}"
        review = f"/api/admission-requests/{rid}"
        self.assertEqual(c.request(req + "/submit", "POST", {"verificationPhoto": SAMPLE_JPEG_B64,
                         "cleanFacePhoto": SAMPLE_JPEG_B64}, token)[0], 200)
        decision = {"approve": True, "verificationBasis": "KnownStudent", "notes": "Known student"}
        self.assertEqual(c.request(review + "/decision", "POST", decision, self.teacher)[0], 409)
        for kind in ("photo", "face"):
            self.assertEqual(c.request(review + "/" + kind, token=self.teacher)[0], 200)
        self.assertEqual(c.request(review + "/decision", "POST", decision, self.teacher)[0], 200)
        old = c.request(req, token=token)[1]["admissionToken"]
        self.assertTrue(old)
        for _ in range(2):
            self.assertEqual(c.request(req + "/cancel", "POST", {}, token), (200, {"id": rid, "status": "Cancelled"}))
        self.assertIsNone(c.request(req, token=token)[1]["admissionToken"])
        self.assertIn(self.start(0, admissionToken=old)[0], (400, 409))

    def prepare_waiting_room(self, reference=SAMPLE_JPEG_B64, **rules):
        _, student_token, _, _ = self.students[0]
        future_start = datetime.now(timezone.utc) + timedelta(minutes=3)
        status, future_exam = c.request(
            "/api/Exams",
            "POST",
            {
                **rules,
                "title": "Lobby manual check-in",
                "durationMinutes": 60,
                "entryWindowMinutes": 15,
                "lobbyMinutes": 10,
                "scheduledStartTime": future_start.isoformat(),
                "questions": [{"text": "Q1", "options": ["A", "B"], "correctIndex": 0, "points": 1}],
            },
            self.teacher,
        )
        self.assertEqual(status, 201, future_exam)
        exam_id = future_exam["id"]

        status, prepared = c.request(f"/api/Exams/{exam_id}/admission-requests/prepare", "POST", {}, student_token)
        self.assertEqual(status, 201, prepared)
        req_id = prepared["id"]
        self.assertEqual(
            c.request(
                f"/api/Exams/{exam_id}/admission-requests/{req_id}/submit",
                "POST",
                {"verificationPhoto": reference, "cleanFacePhoto": reference, "failureReason": "AI 503"},
                student_token,
            )[0],
            200,
        )
        for kind in ("photo", "face"):
            self.assertEqual(c.request(f"/api/admission-requests/{req_id}/{kind}", token=self.teacher)[0], 200)
        self.assertEqual(
            c.request(
                f"/api/admission-requests/{req_id}/decision",
                "POST",
                {"approve": True, "verificationBasis": "KnownStudent", "notes": "Checked in waiting room"},
                self.teacher,
            )[0],
            200,
        )

        # Before scheduled start, approval is recorded, open is False, and no premature token is minted.
        status, waiting = c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=student_token)
        self.assertEqual(status, 200, waiting)
        self.assertEqual(waiting["status"], "ApprovedWaitingOpen")
        self.assertFalse(waiting["open"])
        self.assertIsNone(waiting["admissionToken"])

        # Opening the room requires another round trip and camera frame.
        self.execute_fixture_sql(f'UPDATE "Exams" SET "ScheduledStartTime"=NOW()-INTERVAL \'10 seconds\' WHERE "Id"={int(exam_id)};')
        status, ready = c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=student_token)
        self.assertEqual(status, 200, ready)
        self.assertTrue(ready["open"])
        self.assertTrue(ready["confirmOpenRequired"])
        self.assertIsNone(ready["admissionToken"])
        url = f"/api/Exams/{exam_id}/admission-requests/{req_id}/confirm-open"
        return exam_id, req_id, url, ready, student_token

    def test_manual_checkin_waiting_room_approval_remains_valid_until_open(self):
        self.assert_opening_review()

    def test_examiner_only_entry_can_start_without_a_profile_photo(self):
        from test_proctoring_contract import exam_body
        self.assert_opening_review(proctoring=exam_body("Standard", checkIn="ManualOnly")["proctoring"])

    def assert_opening_review(self, **rules):
        exam_id, req_id, url, ready, student_token = self.prepare_waiting_room(**rules)
        self.assertEqual(c.request(url, "POST", {"challenge": "stale", "photo": SAMPLE_JPEG_B64}, student_token)[0], 409)
        status, ready = c.request(url, "POST", {"challenge": ready["challenge"], "photo": SAMPLE_JPEG_B64}, student_token)
        self.assertEqual(status, 200, ready)
        # AI unavailable: do not issue a token or auto-deny. Prior photo views cannot count.
        self.assertTrue(ready["openingReview"])
        self.assertIsNone(ready["admissionToken"])
        review = f"/api/admission-requests/{req_id}"
        decision = {"approve": True, "verificationBasis": "ReviewedReference", "notes": "Compared at opening"}
        self.assertEqual(c.request(review + "/decision", "POST", decision, self.teacher)[0], 409)
        code, pending = c.request(f"/api/Exams/{exam_id}/admission-requests/pending", token=self.teacher)
        self.assertEqual(code, 200)
        self.assertTrue(pending[0]["openingReview"])
        for kind in ("photo", "face"):
            self.assertEqual(c.request(review + "/" + kind, token=self.teacher)[0], 200)
        self.assertEqual(c.request(review + "/decision", "POST", decision, self.teacher)[0], 200)
        status, ready = c.request(f"/api/Exams/{exam_id}/admission-requests/{req_id}", token=student_token)
        self.assertEqual(status, 200)
        self.assertTrue(ready["admissionToken"])

        status, started = c.request(
            "/api/ExamSessions/start",
            "POST",
            {"examId": exam_id, "admissionToken": ready["admissionToken"], "questionFormatVersion": 1,
             "consentAccepted": True, "consentPolicyVersion": "2026-12-v2",
             **(dict(expectedPolicyVersion=1, proctoringVersion=1, supportsRecordingOptions=True) if rules else {})},
            student_token,
        )
        self.assertEqual(status, 200, started)
        self.assertEqual(started["checkInMethod"], "ManualExaminerReview")
        if rules:
            self.assertEqual(started["proctoring"], rules["proctoring"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
