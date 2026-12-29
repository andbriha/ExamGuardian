"""Pilot operations contracts: connection preflight, exam editing, duplication, and group time extension."""
import base64
from datetime import datetime, timedelta, timezone
import os
import struct
import unittest
from uuid import uuid4

import contract_client as c
from exam_fixture import ExamFixture

API = os.environ.get("EXAMGUARDIAN_TEST_API_CONTAINER", "")
DB = os.environ.get("EXAMGUARDIAN_TEST_DB_CONTAINER", "")


def _mono_16khz_wav(duration_ms: int = 50) -> str:
    """Create a valid mono 16 kHz 16-bit PCM RIFF WAVE payload in base64."""
    samples = int(16000 * duration_ms / 1000)
    pcm = b"\x00\x00" * samples
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        16000,
        32000,
        2,
        16,
        b"data",
        len(pcm),
    )
    return base64.b64encode(header + pcm).decode("ascii")


def _parse_iso(ts: str) -> datetime:
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


@unittest.skipUnless(
    c.is_disposable_contract_env() and API.startswith("examguardian-") and DB.startswith("examguardian-"),
    "Requires explicitly disposable contract containers",
)
class PilotOperationsContract(ExamFixture):
    def _create_other_examiner(self):
        login = "other_ops_" + uuid4().hex[:8]
        password = "Other-Examiner-Password-2026!"
        status, created = c.request(
            "/api/Students",
            "POST",
            {"fullName": "Other Ops Examiner", "login": login, "password": password, "group": "OTHER", "role": "Student"},
            self.teacher,
        )
        self.assertEqual(status, 201, created)
        self.execute_fixture_sql(f'''UPDATE "Users" SET "Role"='Examiner' WHERE "Id"='{created["id"]}';''')
        status, auth = c.request("/api/Auth/login", "POST", {"login": login, "password": password})
        self.assertEqual(status, 200, auth)
        return auth["response"]["accessToken"]

    def test_connection_preflight_requires_auth_and_verifies_upload_probe(self):
        self.assertEqual(c.request("/api/system/preflight", "POST", {})[0], 401)
        _, student_token, _, _ = self.students[0]
        probe = {"probe": "E" * (16 * 1024)}
        status, res = c.request("/api/system/preflight", "POST", probe, student_token)
        self.assertEqual(status, 200, res)
        self.assertTrue(res["ok"])
        self.assertEqual(res["protocolVersion"], 4)
        self.assertGreater(res["receivedBytes"], 16 * 1024)

    def test_authoring_edit_preserves_audio_blocks_idor_locks_on_attempt_and_duplicates(self):
        wav_b64 = _mono_16khz_wav(80)
        start_utc = (datetime.now(timezone.utc) - timedelta(minutes=2)).isoformat()
        create_payload = {
            "title": "Pilot Authoring Exam",
            "description": "Initial version",
            "scheduledStartTime": start_utc,
            "durationMinutes": 45,
            "lobbyMinutes": 10,
            "entryWindowMinutes": 15,
            "disconnectPolicy": "Balanced",
            "recordQuestionActivity": True,
            "requireDeskCamera": False,
            "allowDigitalScratchpad": True,
            "questions": [
                {
                    "text": "Listen and select two options",
                    "points": 3,
                    "reportCategory": "Listening",
                    "correctIndex": 0,
                    "correctIndices": [0, 2],
                    "audioWav": wav_b64,
                    "orderIndex": 0,
                    "options": ["One", "Two", "Three"],
                },
                {
                    "text": "Fill in ___",
                    "points": 2,
                    "reportCategory": "Grammar",
                    "correctIndex": 0,
                    "interaction": {"kind": "gaps", "rows": [{"prompt": "", "accepted": ["colour", "color"]}]},
                    "orderIndex": 1,
                    "options": [],
                },
            ],
        }
        status, created = c.request("/api/Exams", "POST", create_payload, self.teacher)
        self.assertEqual(status, 201, created)
        exam_id = created["id"]

        # Unrelated examiner & student cannot access /authoring, PUT, or /duplicate.
        other_examiner = self._create_other_examiner()
        _, student_token, _, _ = self.students[0]
        for tok, expected in ((other_examiner, 404), (student_token, 403)):
            self.assertEqual(c.request(f"/api/Exams/{exam_id}/authoring", token=tok)[0], expected)
            self.assertEqual(c.request(f"/api/Exams/{exam_id}", "PUT", create_payload, tok)[0], expected)
            self.assertEqual(c.request(f"/api/Exams/{exam_id}/duplicate", "POST", {}, tok)[0], expected)

        # Owner fetches full authoring view including answer keys, interaction solutions, and audio byte count.
        status, auth_view = c.request(f"/api/Exams/{exam_id}/authoring", token=self.teacher)
        self.assertEqual(status, 200, auth_view)
        self.assertFalse(auth_view["hasAttempts"])
        self.assertEqual(auth_view["questions"][0]["correctIndices"], [0, 2])
        self.assertTrue(auth_view["questions"][0]["hasAudio"])
        self.assertGreater(auth_view["questions"][0]["audioBytes"], 1000)
        self.assertEqual(auth_view["questions"][1]["interaction"]["rows"][0]["accepted"], ["colour", "color"])
        q0_id = auth_view["questions"][0]["id"]

        # Reject cross-exam preserveAudioQuestionId (IDOR guard).
        bad_update = dict(create_payload)
        bad_update["questions"] = [
            {
                "text": "Cross-exam audio attempt",
                "points": 2,
                "reportCategory": "Listening",
                "correctIndex": 0,
                "preserveAudioQuestionId": 999999,
                "orderIndex": 0,
                "options": ["A", "B"],
            }
        ]
        self.assertEqual(c.request(f"/api/Exams/{exam_id}", "PUT", bad_update, self.teacher)[0], 400)

        # Update exam while preserving existing question audio without re-uploading WAV bytes.
        update_payload = dict(create_payload)
        update_payload["title"] = "Pilot Authoring Exam (Edited)"
        update_payload["durationMinutes"] = 50
        update_payload["questions"] = [
            {
                "text": "Updated listening prompt",
                "points": 4,
                "reportCategory": "Listening",
                "correctIndex": 0,
                "correctIndices": [1, 2],
                "preserveAudioQuestionId": q0_id,
                "orderIndex": 0,
                "options": ["One", "Two", "Three"],
            },
            create_payload["questions"][1],
        ]
        status, updated = c.request(f"/api/Exams/{exam_id}", "PUT", update_payload, self.teacher)
        self.assertEqual(status, 200, updated)
        self.assertEqual(updated["title"], "Pilot Authoring Exam (Edited)")
        self.assertEqual(updated["durationMinutes"], 50)

        status, auth_after = c.request(f"/api/Exams/{exam_id}/authoring", token=self.teacher)
        self.assertEqual(status, 200, auth_after)
        self.assertTrue(auth_after["questions"][0]["hasAudio"])
        self.assertEqual(auth_after["questions"][0]["correctIndices"], [1, 2])

        # Once a student starts an attempt, editing is locked with 409 Conflict, while duplication works!
        status, session = self.start(0, examId=exam_id, admissionToken=self.admission(0, exam_id=exam_id))
        self.assertEqual(status, 200, session)
        self.assertGreater(session["id"], 0)

        status, locked_view = c.request(f"/api/Exams/{exam_id}/authoring", token=self.teacher)
        self.assertEqual(status, 200, locked_view)
        self.assertTrue(locked_view["hasAttempts"])
        self.assertEqual(c.request(f"/api/Exams/{exam_id}", "PUT", update_payload, self.teacher)[0], 409)

        status, cloned = c.request(f"/api/Exams/{exam_id}/duplicate", "POST", {}, self.teacher)
        self.assertEqual(status, 201, cloned)
        self.assertNotEqual(cloned["id"], exam_id)
        self.assertIn("(Copy)", cloned["title"])

        status, cloned_auth = c.request(f"/api/Exams/{cloned['id']}/authoring", token=self.teacher)
        self.assertEqual(status, 200, cloned_auth)
        self.assertFalse(cloned_auth["hasAttempts"])
        self.assertEqual(len(cloned_auth["questions"]), 2)
        self.assertTrue(cloned_auth["questions"][0]["hasAudio"])
        self.assertGreater(cloned_auth["questions"][0]["audioBytes"], 1000)

    def test_group_time_extension_updates_only_active_attempts_and_syncs_heartbeat(self):
        exam_id = self.exam["id"]
        s0_id, s0_tok, _, _ = self.students[0]
        _, s1_tok, _, _ = self.students[1]

        st0, active_sess = self.start(0)
        self.assertEqual(st0, 200, active_sess)
        st1, finished_sess = self.start(1)
        self.assertEqual(st1, 200, finished_sess)

        # Finish student 1's attempt before extending group time.
        status, sub = c.request(
            f"/api/Exams/{exam_id}/submit",
            "POST",
            {"sessionId": finished_sess["id"], "answers": {}},
            s1_tok,
        )
        self.assertEqual(status, 200, sub)

        before_deadline = _parse_iso(active_sess["deadlineUtc"])

        # Validation: minutes 1..30 and non-empty reason required; unrelated examiner gets 404.
        self.assertEqual(
            c.request(f"/api/Exams/{exam_id}/extend", "POST", {"minutes": 0, "reason": "Test"}, self.teacher)[0],
            400,
        )
        self.assertEqual(
            c.request(f"/api/Exams/{exam_id}/extend", "POST", {"minutes": 5, "reason": "   "}, self.teacher)[0],
            400,
        )
        other_examiner = self._create_other_examiner()
        self.assertEqual(
            c.request(f"/api/Exams/{exam_id}/extend", "POST", {"minutes": 5, "reason": "Test"}, other_examiner)[0],
            404,
        )

        # Apply +10 min group-wide emergency extension.
        status, ext = c.request(
            f"/api/Exams/{exam_id}/extend",
            "POST",
            {"minutes": 10, "reason": "Campus Wi-Fi drop during first 5 minutes"},
            self.teacher,
        )
        self.assertEqual(status, 200, ext)
        self.assertEqual(ext["addedMinutes"], 10)
        self.assertEqual(ext["updatedSessions"], 1)

        # Student 0's next heartbeat receives the +10 min deadlineUtc and serverTimeUtc.
        status, hb = c.request(
            f"/api/ExamSessions/{active_sess['id']}/heartbeat",
            "POST",
            {},
            s0_tok,
        )
        self.assertEqual(status, 200, hb)
        after_deadline = _parse_iso(hb["deadlineUtc"])
        self.assertAlmostEqual((after_deadline - before_deadline).total_seconds(), 600.0, delta=1.0)
        self.assertTrue(hb.get("serverTimeUtc"))

        # IntegrityHistoryJson & GDPR DataAccessLogs record GroupTimeExtended / ExamGroupExtended.
        status, live = c.request(f"/api/ExamSessions/by-exam/{exam_id}", token=self.teacher)
        self.assertEqual(status, 200, live)
        by_id = {row["id"]: row for row in live}
        self.assertIn("GroupTimeExtended", by_id[active_sess["id"]]["integrityHistoryJson"] or "")
        self.assertNotIn("GroupTimeExtended", by_id[finished_sess["id"]]["integrityHistoryJson"] or "")

        status, access_log = c.request(f"/api/privacy/audit?studentId={s0_id}", token=self.teacher)
        self.assertEqual(status, 200, access_log)
        self.assertTrue(any(entry["action"] == "ExamGroupExtended" for entry in access_log), access_log)


if __name__ == "__main__":
    unittest.main(verbosity=2)
