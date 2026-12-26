"""GDPR / DSGVO privacy controls: consent logging, photo cleanup, DSAR export, audit log, anonymization."""
import json
import os
import subprocess
import unittest
from uuid import uuid4

from contract_client import request, upload_video
from exam_fixture import ExamFixture

API = os.environ.get("EXAMGUARDIAN_TEST_API_CONTAINER", "")
MINIMAL_JPEG = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def upload_photo(student_id, token, content=MINIMAL_JPEG):
    boundary = "examguardian-photo"
    body = (
        f'--{boundary}\r\n'
        f'Content-Disposition: form-data; name="photo"; filename="ref.jpg"\r\n'
        f'Content-Type: image/jpeg\r\n\r\n'
    ).encode() + content + f"\r\n--{boundary}--\r\n".encode()
    return request(
        f"/api/Students/{student_id}/photo",
        "POST",
        body,
        token,
        f"multipart/form-data; boundary={boundary}",
    )


class GdprContract(ExamFixture):
    def test_consent_recorded_and_explicit_refusal_rejected(self):
        if os.environ.get("EXAMGUARDIAN_TEST_REQUIRE_CONSENT") == "1":
            legacy = {"examId": self.exam["id"], "admissionToken": self.admission(), "questionFormatVersion": 1}
            status, denied = request("/api/ExamSessions/start", "POST", legacy, self.students[0][1])
            self.assertEqual(status, 400, denied)
            self.assertIn("consent", denied["message"])
        status, denied = self.start(0, consentAccepted=False)
        self.assertEqual(status, 400, denied)

        status, started = self.start(0, consentAccepted=True, consentPolicyVersion="2026-12-v1")
        self.assertEqual(status, 200, started)
        self.assertIsNotNone(started["consentAcceptedAtUtc"])
        self.assertEqual(started["consentPolicyVersion"], "2026-12-v1")
        summary = json.loads(started["consentSummaryJson"])
        self.assertTrue(summary["biometricVerification"])
        self.assertTrue(summary["faceCameraAndMicrophone"])
        self.assertEqual(summary["policyVersion"], "2026-12-v1")

        code, detail = request(f"/api/ExamSessions/{started['id']}", token=self.teacher)
        self.assertEqual(code, 200, detail)
        self.assertEqual(detail["consentPolicyVersion"], "2026-12-v1")
        self.assertIsNotNone(detail["consentAcceptedAtUtc"])

    def test_photo_deletion_and_orphaned_photo_cleanup_on_student_delete(self):
        student_id = self.students[0][0]
        status, uploaded = upload_photo(student_id, self.teacher)
        self.assertEqual(status, 200, uploaded)
        self.assertEqual(request(f"/api/Students/{student_id}/photo", token=self.teacher)[0], 200)

        self.assertEqual(request(f"/api/Students/{student_id}/photo", "DELETE", token=self.teacher)[0], 204)
        self.assertEqual(request(f"/api/Students/{student_id}/photo", token=self.teacher)[0], 404)

        # Create a disposable student without attempts, upload a photo, then delete the account.
        login = "gdpr_del_" + uuid4().hex[:12]
        status, created = request(
            "/api/Students",
            "POST",
            {
                "fullName": "Disposable Student",
                "login": login,
                "password": "Integration-Test-Password-2026!",
                "group": "TEST",
                "role": "Student",
            },
            self.teacher,
        )
        self.assertEqual(status, 201, created)
        disposable_id = created["id"]
        self.assertEqual(upload_photo(disposable_id, self.teacher)[0], 200)

        if API.startswith("examguardian-"):
            check_present = subprocess.run(
                ["docker", "exec", API, "test", "-f", f"/app/InferenceImages/{disposable_id}.jpg"]
            )
            self.assertEqual(check_present.returncode, 0)

        self.assertEqual(request(f"/api/Students/{disposable_id}", "DELETE", token=self.teacher)[0], 204)

        if API.startswith("examguardian-"):
            check_removed = subprocess.run(
                ["docker", "exec", API, "test", "-f", f"/app/InferenceImages/{disposable_id}.jpg"]
            )
            self.assertEqual(check_removed.returncode, 1)

        status, logs = request(f"/api/privacy/audit?studentId={disposable_id}", token=self.teacher)
        self.assertEqual(status, 200, logs)
        actions = [entry["action"] for entry in logs]
        self.assertIn("StudentPhotoUploaded", actions)
        self.assertIn("StudentDeleted", actions)

    def test_dsar_export_redaction_and_access_audit(self):
        student_id, student_token, login, _ = self.students[0]
        other_token = self.students[1][1]
        status, session = self.start(0, consentAccepted=True, consentPolicyVersion="2026-12-v1")
        self.assertEqual(status, 200, session)
        sid = session["id"]

        self.assertEqual(upload_video(sid, 1, student_token)[0], 200)
        q_id = str(self.exam["questions"][0]["id"])
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {q_id: 0}, student_token)[0], 200)

        event_id = str(uuid4())
        status, violation = request(
            "/api/Violations",
            "POST",
            {
                "examSessionId": sid,
                "violationType": "phone_detected",
                "confidence": 0.91,
                "relativeTimestampSeconds": 5,
                "eventId": event_id,
                "metadata": json.dumps({"source": "ai", "detail": "internal"}),
            },
            extra_headers={"X-Api-Key": "examguardian-integration-test-ai-key"},
        )
        self.assertEqual(status, 201, violation)

        # Another student cannot access student 0's DSAR export or admin audit log.
        self.assertEqual(request(f"/api/Students/{student_id}/personal-data-export", token=other_token)[0], 404)
        self.assertEqual(request("/api/privacy/audit", token=student_token)[0], 403)

        # While the exam is unfinished, Art. 15(4) withholds live AI observations from student self-export.
        status, active_export = request("/api/privacy/my-data", token=student_token)
        self.assertEqual(status, 200, active_export)
        self.assertEqual(active_export["account"]["login"], login)
        self.assertNotIn("passwordHash", json.dumps(active_export))
        self.assertNotIn("correctIndex", json.dumps(active_export))
        attempt_row = active_export["attempts"][0]
        self.assertEqual(attempt_row["consent"]["policyVersion"], "2026-12-v1")
        self.assertEqual(attempt_row["storedMedia"]["faceClips"], 1)
        self.assertEqual(attempt_row["observations"], [])

        # Submit the exam, open clips as examiner, then verify finished student & examiner DSAR exports.
        self.assertEqual(
            request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {q_id: 0}}, student_token)[0],
            200,
        )
        self.assertEqual(request(f"/api/video/{sid}/chunks?stream=camera", token=self.teacher)[0], 200)

        status, finished_export = request("/api/privacy/my-data", token=student_token)
        self.assertEqual(status, 200, finished_export)
        obs = finished_export["attempts"][0]["observations"]
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0]["violationType"], "phone_detected")
        self.assertNotIn("confidence", obs[0])
        self.assertNotIn("actorUserId", json.dumps(finished_export["dataAccessHistory"]))

        status, examiner_export = request(f"/api/Students/{student_id}/personal-data-export", token=self.teacher)
        self.assertEqual(status, 200, examiner_export)
        self.assertEqual(examiner_export["attempts"][0]["observations"][0]["confidence"], 0.91)
        history_actions = [item["action"] for item in examiner_export["dataAccessHistory"]]
        self.assertIn("VideoChunkListViewed", history_actions)
        self.assertIn("StudentDataExported", history_actions)

    def test_student_anonymization_purges_media_redacts_overrides_and_blocks_login(self):
        student_id, student_token, login, password = self.students[0]
        active_id, _, _, _ = self.students[1]

        self.assertEqual(upload_photo(student_id, self.teacher)[0], 200)
        status, ov = request(
            f"/api/Exams/{self.exam['id']}/environment-overrides",
            "POST",
            {"studentId": student_id, "scopes": ["vm"], "reason": "Medical assistive screen reader"},
            self.teacher,
        )
        self.assertIn(status, (200, 201), ov)

        status, session = self.start(0, consentAccepted=True, consentPolicyVersion="2026-12-v1")
        self.assertEqual(status, 200, session)
        sid = session["id"]
        self.assertEqual(upload_video(sid, 1, student_token)[0], 200)

        # Anonymization must be rejected while an attempt is active.
        status, active_session = self.start(1, consentAccepted=True)
        self.assertEqual(status, 200, active_session)
        self.assertEqual(request(f"/api/Students/{active_id}/anonymize", "POST", {"reason": "Too early"}, self.teacher)[0], 409)

        # Finish student 0's attempt; hard delete must return 409, anonymization must succeed.
        q_id = str(self.exam["questions"][0]["id"])
        self.assertEqual(
            request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {q_id: 0}}, student_token)[0],
            200,
        )
        self.assertEqual(request(f"/api/Students/{student_id}", "DELETE", token=self.teacher)[0], 409)

        status, anon = request(
            f"/api/Students/{student_id}/anonymize",
            "POST",
            {"reason": "GDPR Art. 17 student erasure request"},
            self.teacher,
        )
        self.assertEqual(status, 200, anon)
        self.assertEqual(anon["purgedSessionCount"], 1)
        self.assertIsNotNone(anon["anonymizedAtUtc"])

        # Repeated anonymization is rejected cleanly.
        self.assertEqual(request(f"/api/Students/{student_id}/anonymize", "POST", {"reason": "Again"}, self.teacher)[0], 409)

        # Existing JWT is revoked immediately and login is blocked.
        self.assertEqual(request("/api/Auth/me", token=student_token)[0], 401)
        self.assertEqual(request("/api/Auth/login", "POST", {"login": login, "password": password})[0], 401)

        # Student profile is anonymized, photo is gone, media clip is purged, score is preserved.
        status, profile = request(f"/api/Students/{student_id}", token=self.teacher)
        self.assertEqual(status, 200, profile)
        self.assertTrue(profile["fullName"].startswith("Anonymized Student ("))
        self.assertTrue(profile["login"].startswith("anon_"))
        self.assertIsNotNone(profile["anonymizedAt"])
        self.assertIsNone(profile["photoUrl"])
        self.assertEqual(request(f"/api/Students/{student_id}/photo", token=self.teacher)[0], 404)

        status, saved_session = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertEqual(status, 200, saved_session)
        self.assertEqual(saved_session["evidenceStatus"], "Expired")
        self.assertEqual(saved_session["score"], 100)

        if API.startswith("examguardian-"):
            self.assertEqual(
                subprocess.run(["docker", "exec", API, "test", "-f", f"/app/ExamVideos/{sid}/chunk_000001.mp4"]).returncode,
                1,
            )
            self.assertEqual(
                subprocess.run(["docker", "exec", API, "test", "-f", f"/app/InferenceImages/{student_id}.jpg"]).returncode,
                1,
            )

        # Override reason (potential Art. 9 data) was redacted.
        status, post_export = request(f"/api/Students/{student_id}/personal-data-export", token=self.teacher)
        self.assertEqual(status, 200, post_export)
        self.assertNotIn("Medical assistive screen reader", json.dumps(post_export))
        self.assertEqual(post_export["environmentOverrides"][0]["reason"], "[Redacted on student anonymization]")

        status, audit_rows = request(f"/api/privacy/audit?studentId={student_id}", token=self.teacher)
        self.assertEqual(status, 200, audit_rows)
        self.assertIn("StudentAnonymized", [r["action"] for r in audit_rows])

    def test_non_admin_examiner_dsar_is_scoped_to_own_exams_and_redacts_audit(self):
        student_id, student_token, _, _ = self.students[0]
        status, ov = request(
            f"/api/Exams/{self.exam['id']}/environment-overrides",
            "POST",
            {"studentId": student_id, "scopes": ["vm"], "reason": "Private admin accommodation note"},
            self.teacher,
        )
        self.assertIn(status, (200, 201), ov)

        status, session = self.start(0, consentAccepted=True, consentPolicyVersion="2026-12-v1")
        self.assertEqual(status, 200, session)
        sid = session["id"]
        q_id = str(self.exam["questions"][0]["id"])
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {q_id: 0}, student_token)[0], 200)

        # Create a second non-admin examiner granted access to the same student group ("TEST").
        examiner_login = "examiner_dsar_" + uuid4().hex[:10]
        examiner_pass = "Examiner-Test-Password-2026!"
        status, other_user = request(
            "/api/Students",
            "POST",
            {"fullName": "Scoped Examiner", "login": examiner_login, "password": examiner_pass, "group": "TEST"},
            self.teacher,
        )
        self.assertEqual(status, 201, other_user)
        self.execute_fixture_sql(f"UPDATE \"Users\" SET \"Role\"='Examiner', \"CanManageRoster\"=false WHERE \"Id\"='{other_user['id']}'")
        self.assertEqual(request(f"/api/groups/TEST/examiners/{other_user['id']}", "PUT", {}, self.teacher)[0], 204)
        status, login_body = request("/api/Auth/login", "POST", {"login": examiner_login, "password": examiner_pass})
        self.assertEqual(status, 200, login_body)
        other_examiner_token = login_body["response"]["accessToken"]

        # Trigger an admin data-access log entry on this student first.
        self.assertEqual(request(f"/api/Students/{student_id}/personal-data-export", token=self.teacher)[0], 200)

        # Non-admin examiner must NOT see another examiner's sessions, overrides, auth sessions, or admin audit logs.
        status, scoped_export = request(f"/api/Students/{student_id}/personal-data-export", token=other_examiner_token)
        self.assertEqual(status, 200, scoped_export)
        self.assertEqual(scoped_export["attempts"], [])
        self.assertEqual(scoped_export["environmentOverrides"], [])
        self.assertEqual(scoped_export["activeAuthSessions"], [])
        self.assertEqual(scoped_export["dataAccessHistory"], [])
        self.assertNotIn("Private admin accommodation note", json.dumps(scoped_export))
        self.assertNotIn("actorUserId", json.dumps(scoped_export))
        self.assertNotIn("ipAddress", json.dumps(scoped_export))


if __name__ == "__main__":
    unittest.main(verbosity=2)
