"""Exercise admission, media boundaries and review against a disposable production API."""
import base64
import json
import os
from pathlib import Path
import unittest
from uuid import uuid4

from contract_client import AI_KEY, CAPABILITIES, request, upload_video
from exam_fixture import ExamFixture


def exam_body(profile, **options):
    verified = profile == "Verified"
    plan = dict(version=1, profile=profile,
                checkIn="VerifiedProfile" if verified else "AccountOnly",
                identity="VerifiedProfile" if verified else "Off",
                faceCamera="Off" if profile == "Light" else "RecordAndAnalyze",
                deskCamera="Off", microphone="RecordAndFlagSpeech" if verified else "Off",
                checkEnvironment=verified, lockdown=verified, verifySpeech=verified,
                manualFallback=verified, recordScreen=verified, allowGlasses=not verified,
                allowPaper=False, recordQuestionActivity=True)
    plan.update(options)
    return dict(title=profile + " " + uuid4().hex, durationMinutes=60, proctoring=plan,
                questions=[dict(text="One plus one?", options=["Two", "Three"], correctIndex=0, points=1)])


def login_session(token):
    return json.loads(base64.urlsafe_b64decode(token.split(".")[1] + "=="))["sid"]


class ModularContracts(ExamFixture):
    student_count = 1

    def create(self, profile, **options):
        status, self.exam = request("/api/Exams", "POST", exam_body(profile, **options), self.teacher)
        self.assertEqual(status, 201, self.exam)
        self.token = self.students[0][1]
        self.options = dict(admissionToken="", expectedPolicyVersion=1,
                            proctoringVersion=1, supportsRecordingOptions=True)

    def enter(self):
        code, attempt = self.start(**self.options)
        self.assertEqual(code, 200, attempt)
        self.assertEqual(attempt["proctoring"], self.exam["proctoring"])
        self.assertFalse(attempt["identityVerificationSkipped"])
        return attempt

    def test_incomplete_policy_cannot_silently_enable_devices(self):
        body = exam_body("Light")
        del body["proctoring"]["microphone"]
        self.assertEqual(request("/api/Exams", "POST", body, self.teacher)[0], 400)

    def test_light_no_camera_no_waiver(self):
        self.create("Light")
        exam = self.exam["id"]
        self.assertNotIn(exam, [e["id"] for e in request("/api/Exams", token=self.token)[1]])
        entries = request("/api/Exams", token=self.token, extra_headers={"X-Proctoring-Version": "1"})[1]
        entry = next(e for e in entries if e["id"] == exam)
        self.assertFalse(entry["hasReferencePhoto"])
        for invalid in (dict(consentAccepted=False), dict(consentPolicyVersion=""), dict(proctoringVersion=None),
                        dict(expectedPolicyVersion=None), dict(admissionToken=self.admission())):
            self.assertEqual(self.start(**{**self.options, **invalid})[0], 400)
        attempt = self.enter()
        sid = attempt["id"]
        self.assertIn("No media recording", attempt["proctoringSummary"])
        self.assertEqual(attempt["checkInMethod"], "AccountOnly")
        self.assertEqual(attempt["evidenceStatus"], "NotRequired")
        for stream in ("camera", "screen", "desk"):
            self.assertEqual(upload_video(sid, 1, self.token, stream)[0], 403)
        path = f"/api/ExamSessions/{sid}"
        self.assertEqual(request(path + "/heartbeat", "POST", {}, self.token)[0], 200)
        caps = CAPABILITIES.pop(self.token)
        status, data = self.start(**self.options)
        self.assertEqual((status, data.get("code")), (409, "resume_required"))
        CAPABILITIES[self.token] = caps
        self.assertEqual(request(f"/api/Exams/{exam}/submit", "POST",
                                 {"sessionId": sid, "answers": {}}, self.token)[0], 200)
        result, body = request(path + "/review", "POST",
                               {"verdict": "Accepted", "notes": "Reviewed work"}, self.teacher)
        self.assertEqual(result, 200, body)
        detail = request(path, token=self.teacher)[1]
        self.assertFalse(detail["acceptedWithGap"])
        self.assertEqual(detail["evidenceStatus"], "NotRequired")

    def test_disabled_analysis_cannot_create_coverage(self):
        self.create("Standard")
        attempt = self.enter()
        path = f"/api/internal/sessions/{attempt['id']}/observed"
        def receive(channel, **extra):
            body = dict(studentId=self.students[0][0], channel=channel, **extra)
            return request(path, "POST", body, extra_headers={"X-Api-Key": AI_KEY})[0]

        self.assertEqual(receive("audio"), 400)
        self.assertEqual(receive("camera", identityVerified=True), 400)
        self.assertEqual(receive("camera"), 204)
        self.assertEqual(receive("identity", identityChecks=1, observedAt=attempt["serverTimeUtc"]), 400)
        _, roster = request(f"/api/Exams/{self.exam['id']}/live-attempts", token=self.teacher)
        self.assertIsNotNone(roster[0]["lastAnalysisAt"])
        self.assertIsNone(roster[0].get("lastAudioAt"))
        self.assertEqual(roster[0]["identityChecksCount"], 0)

    def test_restart_needs_teacher_and_original_entry_rule(self):
        for profile in ("Light", "Verified"):
            with self.subTest(profile=profile):
                self.create(profile)
                proof = dict(policy_version=1, sid=login_session(self.token))
                if profile == "Verified":
                    self.options["admissionToken"] = self.admission(**proof)
                attempt = self.enter()
                CAPABILITIES.pop(self.token)
                path = f"/api/ExamSessions/{attempt['id']}/interruption"
                self.assertEqual(request(path, "POST", {"reason": "Power lost"}, self.token)[0], 200)
                _, appeal = request(path, token=self.teacher)
                decision = dict(allow=True, notes="Restart checked", at=appeal["at"])
                self.assertEqual(request(path + "/decision", "POST", decision, self.teacher)[0], 200)
                if profile == "Verified":
                    self.assertEqual(self.start(**{**self.options, "admissionToken": ""})[0], 400)
                    self.assertEqual(self.start(**self.options)[0], 409)
                    self.options["admissionToken"] = self.admission(**proof)
                resumed = self.enter()
                self.assertEqual(resumed["id"], attempt["id"])
                self.assertEqual(resumed["deadlineUtc"], attempt["deadlineUtc"])
                self.assertNotEqual(resumed["attemptToken"], attempt["attemptToken"])

    def test_standard_silent_recording_only(self):
        self.create("Standard")
        attempt = self.enter()
        sid = attempt["id"]
        audio = Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).with_name("with-audio.mp4").read_bytes()
        self.assertEqual(upload_video(sid, 1, self.token, "camera", audio)[0], 400)
        self.assertEqual(upload_video(sid, 1, self.token, "screen")[0], 403)
        self.assertEqual(upload_video(sid, 1, self.token, "camera")[0], 200)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/admission-requests/prepare",
                                 "POST", {}, self.token)[0], 403)

    def teacher_rows(self, attempt):
        exam_id = self.exam["id"]
        login = self.students[0][2]
        status, live = request(f"/api/Exams/{exam_id}/live-attempts", token=self.teacher)
        self.assertEqual(status, 200, live)
        archive_path = f"/api/report-archive?examId={exam_id}&group=TEST&search={login}"
        status, archive = request(archive_path, token=self.teacher)
        self.assertEqual(status, 200, archive)
        for rows in (live, archive["sessions"]):
            row, = [row for row in rows if row["id"] == attempt["id"]]
            for private in ("examSnapshotJson", "integrityHistoryJson", "evidenceManifestJson", "questions"):
                self.assertNotIn(private, row)
            yield row

    def test_teacher_views_reconstruct_legacy_settings_from_the_attempt(self):
        for legacy in ({"RecordScreen": False, "RequireDeskCamera": True, "RecordQuestionActivity": True}, [], None):
            with self.subTest(snapshot=legacy):
                self.create("Standard")
                attempt = self.enter()
                # Simulate the previous object, question-array and missing snapshot formats.
                value = "NULL" if legacy is None else "'" + json.dumps(legacy) + "'"
                self.execute_fixture_sql(f"""UPDATE "Sessions" SET "ExamSnapshotJson"={value}
                    WHERE "Id"={int(attempt['id'])}""")
                expected = exam_body("Verified", recordScreen=not bool(legacy),
                                     deskCamera="RecordAndAnalyzePaper" if legacy else "Off",
                                     allowPaper=bool(legacy), recordQuestionActivity=bool(legacy))["proctoring"]
                for row in self.teacher_rows(attempt):
                    self.assertEqual(row["proctoring"], expected)

    def test_record_only_and_policy_snapshot(self):
        self.create("Standard", faceCamera="RecordOnly")
        attempt = self.enter()
        self.execute_fixture_sql(f"""UPDATE "Exams" SET "ProctoringJson"=NULL WHERE "Id"={self.exam['id']}""")
        # Exercise both examiner views before the inference endpoint can warm its cache.
        for row in self.teacher_rows(attempt):
            self.assertEqual(row["proctoring"], attempt["proctoring"])
            self.assertIsNone(row.get("recordingChecks"))
        for query in (self.analysis_session(attempt), request(f"/api/Exams/{self.exam['id']}", token=self.token)):
            code, data = query
            self.assertEqual(code, 200, data)
            self.assertEqual(data["proctoring"], attempt["proctoring"])
        self.assertEqual(upload_video(attempt["id"], 1, self.token)[0], 200)
        self.assertEqual(upload_video(attempt["id"], 1, self.token, "screen")[0], 403)

        sid = attempt["id"]
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                                 {"sessionId": sid, "answers": {}}, self.token)[0], 200)
        status, result = request(f"/api/video/{sid}/finalize", "POST", {"camera": 1}, self.token)
        self.assertEqual(status, 200, result)
        for row in self.teacher_rows(attempt):
            self.assertEqual(row["proctoring"], attempt["proctoring"])
            self.assertEqual(row["recordingChecks"], {"pending": 0, "required": 0})

    def test_verified_is_bound_to_rules_and_login(self):
        self.create("Verified")
        status, window = request(f"/api/internal/lobby/{self.exam['id']}?studentId={self.students[0][0]}",
                                 "POST", {}, extra_headers={"X-Api-Key": AI_KEY})
        self.assertEqual(status, 200, window)
        self.assertEqual(window["proctoringVersion"], 1)
        self.assertTrue(window["verifySpeech"])
        sid = login_session(self.token)
        for proof in ("", self.admission(), self.admission(policy_version=2, sid=sid),
                      self.admission(policy_version=1, sid="wrong")):
            self.assertEqual(self.start(**{**self.options, "admissionToken": proof})[0], 400)
        self.options["admissionToken"] = self.admission(policy_version=1, sid=sid)
        self.assertEqual(self.enter()["checkInMethod"], "Automatic")

    def test_invalid_plans_rejected(self):
        for change in (dict(microphone="RecordOnly"), dict(lockdown=True), dict(verifySpeech=True),
                       dict(identity="VerifiedProfile"), dict(version=2), dict(futureFlag=True)):
            with self.subTest(change=change):
                code, data = request("/api/Exams", "POST", exam_body("Light", **change), self.teacher)
                self.assertEqual(code, 400, data)


if __name__ == "__main__":
    unittest.main()
