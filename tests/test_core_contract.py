"""Integration contracts against a disposable ExamGuardian API/database.

Set EXAMGUARDIAN_TEST_URL and EXAMGUARDIAN_TEST_KEY explicitly. Never use a
working deployment: these tests create their own students, exams and evidence.
"""
import csv
import io
import zipfile
import datetime
import concurrent.futures
import hashlib
import json
import os
import subprocess
from pathlib import Path
import time
import unittest
from uuid import uuid4

from contract_client import AI_KEY, CAPABILITIES, jwt_token, request, upload_video
from exam_fixture import ExamFixture


class CoreContracts(ExamFixture):
    def test_internal_metrics_only_expose_aggregates(self):
        path = "/api/internal/diagnostics"
        _, token, login, _ = self.students[0]
        for bearer in (None, token, self.teacher):
            self.assertEqual(request(path, token=bearer)[0], 401)
        self.assertEqual(request(path, extra_headers={"X-Api-Key": "wrong"})[0], 401)

        def snapshot():
            status, data = request(path, extra_headers={"X-Api-Key": AI_KEY})
            self.assertEqual(status, 200)
            self.assertEqual(set(data), {"uptimeSeconds", "workingSetMiB", "managedMiB", "operations"})
            for secret in (login, token, AI_KEY):
                self.assertNotIn(secret, json.dumps(data))
            return data["operations"]["answers"]

        before = snapshot()
        _, session = self.start()
        answers = {str(self.exam["questions"][0]["id"]): 0}
        save = f"/api/ExamSessions/{session['id']}/answers"
        self.assertEqual(request(save, "PUT", answers, token)[0], 200)
        self.assertEqual(request(save, "PUT", answers, self.students[1][1])[0], 404)
        after = snapshot()
        self.assertEqual(after["completed"], before["completed"] + 2)
        self.assertEqual(after["clientErrors"], before["clientErrors"] + 1)
        self.assertEqual(after["active"], 0)
        self.assertEqual(after["samples"], min(after["completed"], 512))
        self.assertGreaterEqual(after["p95Ms"], after["p50Ms"])
        output = subprocess.check_output([
            "docker", "exec", os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"],
            "dotnet", "Api.dll", "--diagnostics",
        ], text=True, timeout=15)
        self.assertEqual(json.loads(output)["operations"]["answers"], after)

    def test_report_archive_pages_and_scope(self):
        exam = self.exam["id"]
        _, token, login, _ = self.students[0]
        _, session = self.start()
        path = f"/api/report-archive?examId={exam}&group=TEST"
        self.assertEqual(request(path, token=token)[0], 403)
        self.assertEqual(request(path + "&pageSize=101", token=self.teacher)[0], 400)
        status, catalog = request("/api/report-archive/catalog", token=self.teacher)
        self.assertEqual(status, 200, catalog)
        self.assertIn(exam, [e["id"] for e in catalog["exams"]])
        pages = [request(path + f"&pageSize=1&page={n}", token=self.teacher)[1] for n in (1, 2)]
        self.assertNotEqual(pages[0]["students"][0]["id"], pages[1]["students"][0]["id"])
        self.assertEqual(request(f"/api/Exams/{exam}/submit", "POST",
                                 {"sessionId": session["id"], "answers": {}}, token)[0], 200)
        status, data = request(path + "&pendingOnly=true&search=" + login.upper(), token=self.teacher)
        self.assertEqual(status, 200, data)
        self.assertEqual(data["matched"], 1)
        self.assertEqual(data["finished"], 1)
        self.assertEqual([s["id"] for s in data["sessions"]], [session["id"]])
        self.assertNotIn("savedAnswers", data["sessions"][0])
        self.assertNotIn("integrityHistoryJson", data["sessions"][0])
        self.assertEqual(data["sessions"][0]["checkInMethod"], "Automatic")
        self.execute_fixture_sql(f"""UPDATE "Sessions" SET "PreviousAdmissionIds"=ARRAY['manual_prior']
            WHERE "Id"={int(session['id'])}""")
        status, archive = request(path + "&search=" + login.upper(), token=self.teacher)
        self.assertEqual(status, 200)
        record = next(row for row in archive["sessions"] if row["id"] == session["id"])
        self.assertEqual(record["checkInMethod"], "ManualExaminerReview")
        self.assertNotIn("previousAdmissionIds", record)

    def test_partial_legacy_policy_keeps_live_fallbacks(self):
        _, attempt = self.start()
        self.execute_fixture_sql(f"""UPDATE "Sessions"
            SET "ExamSnapshotJson"='{{"AllowSpeech":true}}' WHERE "Id"={int(attempt['id'])}""")
        for movement in (True, False):
            self.execute_fixture_sql(f"""UPDATE "Exams" SET "FlagHeadMovement"={movement}
                WHERE "Id"={int(self.exam['id'])}""")
            status, data = self.analysis_session(attempt)
            self.assertEqual(status, 200, data)
            self.assertTrue(data["allowSpeech"])
            self.assertEqual(data["flagHeadMovement"], movement)

    def test_question_journal_permissions_delivery_and_save_receipts(self):
        def row(t, q, action="question"):
            return dict(time=t, question=q, activity=action, state="activity",
                        aspect=1, promptTop=0, promptBottom=0, scroll=0, calibration=0)

        def batch(*events):
            return {"eventId": str(uuid4()), "rows": list(events)}

        tokens = [s[1] for s in self.students]
        _, original = self.start()
        path = f"/api/video/{original['id']}/timeline"
        self.assertEqual(request(path, "POST", batch(row(0, 1)), tokens[0])[0], 403)
        self.assertFalse(request(path + "/questions", token=self.teacher)[1]["enabled"])

        body = {"title": "Journal", "durationMinutes": 60, "recordQuestionActivity": True,
                "recordScreen": False, "questions": [
                    {"text": "Choose", "options": ["A", "B"]},
                    {"text": "Explain", "written": True, "options": []}]}
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        exam = self.exam["id"]
        sessions = []
        for i, token in enumerate(tokens):
            code, attempt = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(code, 200, attempt)
            sessions.append(attempt["id"])
            self.assertTrue(request(f"/api/Exams/{exam}", token=token)[1]["recordQuestionActivity"])

        path = f"/api/video/{sessions[0]}/timeline"
        def review(i=0):
            code, data = request(f"/api/video/{sessions[i]}/timeline/questions", token=self.teacher)
            self.assertEqual(code, 200, data)
            return data

        first = batch(row(0, 1), row(.1, 2), row(.2, 2, "answer"))
        last = batch(row(.3, 1))
        self.assertEqual(request(path + "/questions", token=tokens[0])[0], 403)
        self.assertEqual(request(path, "POST", first, tokens[1])[0], 403)
        self.assertEqual(request(path, "POST", batch(row(0, 3)), tokens[0])[0], 400)
        self.assertEqual(request(path, "POST", batch(dict(row(0, 1), text="private")), tokens[0])[0], 400)
        tracked = dict(row(0, 1), state="tracked", x=.5, y=.5, error=.1)
        self.assertEqual(request(path, "POST", batch(tracked), tokens[0])[0], 403)
        for packet in [last, first, first]:
            self.assertEqual(request(path, "POST", packet, tokens[0])[0], 200)
        self.assertEqual(request(path, "POST", dict(first, rows=last["rows"]), tokens[0])[0], 409)
        data = review()
        self.assertEqual([e["question"] for e in data["events"]], [1, 2, 2, 1])
        self.assertEqual(set(data["events"][0]), {"question", "time", "activity"})
        self.assertFalse(data["questions"][1]["saved"])
        pause = batch(row(.4, 1, "inputPaused"), row(.5, 1, "inputResumed"))
        self.assertEqual(request(path, "POST", pause, tokens[0])[0], 200)
        self.assertEqual([e["activity"] for e in review()["events"][-2:]], ["inputPaused", "inputResumed"])
        self.assertNotIn("correctIndex", str(data))
        a, b = [str(q["id"]) for q in self.exam["questions"]]
        for sid, token, answers in zip(sessions, tokens, [{b: "private draft"}, {a: 0}]):
            save = f"/api/ExamSessions/{sid}/answers"
            self.assertEqual(request(save, "PUT", answers, token)[0], 200)
        written = review()["questions"][1]
        self.assertEqual((written["id"], written["number"], written["prompt"]), (int(b), 2, "Explain"))
        self.assertTrue(written["saved"])
        self.assertIsNotNone(written["savedAt"])
        self.assertNotIn("private draft", str(review()))
        self.assertEqual(review(1)["events"], [])
        self.assertEqual([q["saved"] for q in review(1)["questions"]], [True, False])
        self.assertEqual(request(f"/api/Exams/{exam}/submit", "POST",
            {"sessionId": sessions[0], "answers": {a: 1, b: "private draft"}}, tokens[0])[0], 200)
        final = review()
        code, roster = request(f"/api/Exams/{exam}/live-attempts", token=self.teacher)
        self.assertEqual(code, 200, roster)
        attempts = {item["id"]: item for item in roster}
        self.assertEqual(attempts[sessions[0]]["savedCount"], 2)
        self.assertNotIn("savedAnswers", attempts[sessions[0]])
        self.assertTrue(attempts[sessions[0]]["startTime"])
        self.assertTrue(attempts[sessions[0]]["endTime"])
        self.assertIsNone(attempts[sessions[1]].get("endTime"))
        self.assertTrue(final["isFinished"])
        self.assertIsNone(written.get("finalAnswer"))
        self.assertEqual(final["questions"][1]["savedAt"], written["savedAt"])
        self.assertEqual(final["questions"][1]["finalAnswer"], ["private draft"])
        self.assertEqual(final["questions"][0]["finalAnswer"], ["B"])
        self.assertEqual(final["questions"][0]["options"], ["A", "B"])
        late = batch(row(.15, 2, "context"))
        self.assertEqual(request(path, "POST", late, tokens[0])[0], 200)
        self.assertEqual([e["time"] for e in review()["events"]], [0, .1, .15, .2, .3, .4, .5])
        self.assertEqual(review(1)["events"], [])
        self.assertIsNotNone(final["questions"][0]["savedAt"])

    def test_parallel_paper_attempts_keep_all_streams_separate(self):
        body = {"title": "Paper cohort", "durationMinutes": 60, "requireDeskCamera": True,
                "questions": [{"text": "Choose", "options": ["A", "B"]}]}
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        tokens = [student[1] for student in self.students]
        counts = {"camera": 2, "screen": 2, "desk": 2}
        source = Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).read_bytes()

        def start_attempt(i):
            code, attempt = self.start(i, deskCameraReady=True)
            self.assertEqual(code, 200, attempt)
            return attempt["id"]

        def upload(key):
            i, stream, index = key
            status, receipt = upload_video(ids[i], index, tokens[i], stream, clips[key], offset=index - 1)
            self.assertEqual(status, 200, receipt)
            self.assertEqual(receipt["sha256"].lower(), hashlib.sha256(clips[key]).hexdigest())

        def submit(i):
            answers = {str(self.exam["questions"][0]["id"]): i}
            code, result = request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                                   {"sessionId": ids[i], "answers": answers}, tokens[i])
            self.assertEqual(code, 200, result)
            return result["score"]

        def finalize(i):
            code, result = request(f"/api/video/{ids[i]}/finalize", "POST", counts, tokens[i])
            self.assertEqual(code, 200, result)
            return result["status"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            ids = list(pool.map(start_attempt, range(2)))
            self.assertNotEqual(ids[0], ids[1])
            clips = {}
            for i in range(2):
                for stream in counts:
                    for index in (1, 2):
                        # A unique MP4 free box catches accidental cross-stream delivery.
                        tag = f"{i}-{stream}-{index}".encode()
                        clips[i, stream, index] = source + (8 + len(tag)).to_bytes(4, "big") + b"free" + tag
            late = (1, "desk", 2)
            list(pool.map(upload, [key for key in clips if key != late]))
            self.assertEqual(list(pool.map(submit, range(2))), [100, 0])
            self.assertEqual(list(pool.map(finalize, range(2))), ["Delivered", "Partial"])
            upload(late)
            upload(late)
            self.assertEqual(finalize(1), "Delivered")

        for i, sid in enumerate(ids):
            for stream in counts:
                code, rows = request(f"/api/video/{sid}/chunks?stream={stream}", token=self.teacher)
                self.assertEqual(code, 200)
                self.assertEqual([row["chunkIndex"] for row in rows], [1, 2])
                for row in rows:
                    status, data = request(row["url"])
                    self.assertEqual(status, 200)
                    self.assertEqual(data, clips[i, stream, row["chunkIndex"]])

    def test_desk_camera_policy_is_enforced_for_the_whole_attempt(self):
        token = self.students[0][1]
        _, ordinary = self.start()
        self.assertEqual(upload_video(ordinary["id"], 1, token, "desk")[0], 403)
        body = {"title": "Paper exam", "durationMinutes": 60, "requireDeskCamera": True,
                "questions": [{"text": "Choose", "options": ["A", "B"]}]}
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        self.assertTrue(self.exam["requireDeskCamera"])
        self.assertEqual(self.start()[0], 409)
        status, session = self.start(deskCameraReady=True)
        self.assertEqual(status, 200, session)
        sid, exam = session["id"], self.exam["id"]
        self.assertTrue(request(f"/api/Exams/{exam}", token=token)[1]["requireDeskCamera"])
        self.assertTrue(request(f"/api/ExamSessions/{sid}", token=self.teacher)[1]["requireDeskCamera"])
        for stream in ["camera", "screen"]:
            self.assertEqual(upload_video(sid, 1, token, stream)[0], 200)
        self.assertEqual(request(f"/api/Exams/{exam}/submit", "POST", {"sessionId": sid, "answers": {}}, token)[0], 200)
        path = f"/api/video/{sid}"
        counts = {"camera": 1, "screen": 1}
        self.assertEqual(request(path + "/finalize", "POST", counts, token)[1]["status"], "Partial")
        counts["desk"] = 1
        self.assertEqual(request(path + "/finalize", "POST", counts, token)[1]["status"], "Partial")
        self.assertEqual(upload_video(sid, 1, token, "desk")[0], 200)
        self.assertEqual(request(path + "/finalize", "POST", counts, token)[1]["status"], "Delivered")
        for stream in counts:
            clips = request(path + "/chunks?stream=" + stream, token=self.teacher)[1]
            self.assertEqual(len(clips), 1)
            self.assertEqual(clips[0]["metadata"]["stream"], stream)
            self.assertIn("stream=" + stream, clips[0]["url"])
        self.assertEqual(request(path + "/chunks?stream=desk", token=self.students[1][1])[0], 404)

    def test_interactive_questions_and_client_version(self):
        def item(text, kind, rows):
            return {"text": text, "points": 1, "interaction": {"kind": kind, "rows": [
                {"prompt": prompt, "accepted": answers} for prompt, answers in rows]}}
        short = item("Name a colour", "short", [("", ["colour", "color"])])
        gaps = item("___ go to ___", "gaps", [("", ["I"]), ("", ["New York"])])
        pairs = item("Match", "matching", [("cat", ["animal"]), ("apple", ["fruit"])])
        body = {"title": "English", "durationMinutes": 60, "questions": [short, gaps, pairs]}
        for invalid in ({**gaps, "text": "No markers"}, {**short, "written": True},
                        item("Duplicate", "matching", [("a", ["x"]), ("b", ["x"])])):
            self.assertEqual(request("/api/Exams", "POST", {**body, "questions": [invalid]}, self.teacher)[0], 400)
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        self.assertEqual(self.start(questionFormatVersion=0)[0], 409)
        exam = self.exam["id"]
        for i in range(2):
            status, session = self.start(i)
            self.assertEqual(status, 200, session)
            token = self.students[i][1]
            path = f"/api/Exams/{exam}"
            questions = request(path, token=token)[1]["questions"]
            self.assertEqual(questions, request(path, token=token)[1]["questions"])
            self.assertNotIn("accepted", str(questions).lower())
            self.assertNotIn("New York", str(questions))
            self.assertCountEqual(questions[2]["interaction"]["choices"], ["animal", "fruit"])
            a, b, c = [str(q["id"]) for q in questions]
            save = f"/api/ExamSessions/{session['id']}/answers"
            for bad in ({a: 1}, {b: ["I"]}, {c: ["cat", "fruit"]}, {a: ["x" * 161]}):
                self.assertEqual(request(save, "PUT", bad, token)[0], 400)
            answers = {a: [" COLOR "], b: ["i", "new   york"], c: ["animal", "fruit"]}
            if i:
                answers.update({b: ["I", ""], c: ["fruit", "animal"]})
            self.assertEqual(request(save, "PUT", answers, token)[1]["savedAnswers"], answers)
            status, result = request(path + "/submit", "POST", {"sessionId": session["id"], "answers": answers}, token)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["score"], 33 if i else 100)
            self.assertTrue(result["session"]["scoreCalculated"])

    def test_written_response_requires_examiner_marks(self):
        body = {"title": "Mixed exam", "durationMinutes": 60, "questions": [
            {"text": "Explain", "points": 3, "written": True, "options": []},
            {"text": "Pick one", "points": 1, "options": ["A", "B"]}]}
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        exam = self.exam["id"]
        text, choice = [str(q["id"]) for q in self.exam["questions"]]
        for index in (0, 1):
            token = self.students[index][1]
            status, session = self.start(index)
            self.assertEqual(status, 200, session)
            sid = session["id"]
            path = f"/api/ExamSessions/{sid}"
            written = path + "/written"
            answers = {text: "Line one\nLine two", choice: 0}
            for bad in ({text: 0}, {text: "x" * 4001}, {choice: "0"}):
                self.assertEqual(request(path + "/answers", "PUT", bad, token)[0], 400)
            self.assertEqual(request(path + "/answers", "PUT", answers, token)[1]["savedAnswers"], answers)
            self.assertEqual(request(written, token=self.teacher), (200, []))
            self.assertNotIn(text, request(path, token=self.teacher)[1]["savedAnswers"])
            if index:
                query = f"""UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '5 seconds' WHERE "Id"={int(sid)}"""
                subprocess.run(["docker", "exec", os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"], "psql",
                                "-U", "tester", "-d", "examguardian_test", "-c", query], check=True, capture_output=True)
            status, result = request(f"/api/Exams/{exam}/submit", "POST",
                                     {"sessionId": sid, "answers": {} if index else answers}, token)
            self.assertEqual(status, 200, result)
            self.assertFalse(result["session"]["scoreCalculated"])
            self.assertIsNone(result["score"])
            self.assertEqual(result["session"]["savedAnswers"], answers)
            self.assertEqual(request(written, token=token)[0], 403)
            self.assertEqual(request(written, token=self.teacher)[1][0]["answer"], answers[text])
            version = request(path, token=self.teacher)[1]["reviewVersion"]
            marks = {"expectedVersion": version, "awards": {text: 2}}
            stale = {**marks, "expectedVersion": "outdated"}
            self.assertEqual(request(written, "POST", stale, self.teacher)[0], 409)
            for bad in ({}, {text: 4}, {text: -1}, {choice: 1}):
                self.assertEqual(request(written, "POST", {**marks, "awards": bad}, self.teacher)[0], 400)
            self.assertEqual(request(written, "POST", marks, token)[0], 403)
            status, graded = request(written, "POST", marks, self.teacher)
            self.assertEqual(status, 200, graded)
            self.assertEqual(graded["score"], 75)
            self.assertTrue(graded["scoreCalculated"])
            self.assertEqual(graded["status"], "TimedOut" if index else "Completed")
            self.assertEqual(request(written, "POST", marks, self.teacher)[0], 409)

    def test_listening_and_multiple_answers(self):
        import base64
        import wave

        audio = io.BytesIO()
        with wave.open(audio, "wb") as wav:
            wav.setparams((1, 2, 16000, 0, "NONE", "NONE"))
            wav.writeframes(bytes(3200))
        clip = audio.getvalue()
        question = {"text": "Choose the words you heard", "points": 2,
                    "options": ["red", "blue", "green"], "correctIndices": [0, 2],
                    "audioWav": base64.b64encode(clip).decode()}
        body = {"title": "Listening", "durationMinutes": 60, "questions": [question]}
        for invalid in ({"correctIndices": [2, 2]}, {"correctIndices": [1, 3]}, {"audioWav": "AAAA"}):
            bad = {**body, "questions": [{**question, **invalid}]}
            self.assertEqual(request("/api/Exams", "POST", bad, self.teacher)[0], 400)
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        exam = self.exam["id"]
        qid = self.exam["questions"][0]["id"]
        path = f"/api/Exams/{exam}/questions/{qid}/audio"
        for index, mask, expected in [(0, 5, 100), (1, 7, 0)]:
            token = self.students[index][1]
            self.assertEqual(request(path, token=token)[0], 404)
            status, session = self.start(index)
            self.assertEqual(status, 200, session)
            item = request(f"/api/Exams/{exam}", token=token)[1]["questions"][0]
            self.assertTrue(item["multipleAnswers"] and item["hasAudio"])
            self.assertFalse({"audioWav", "correctIndex", "correctIndices"} & item.keys())
            self.assertEqual(request(path, token=token), (200, clip))
            save = f"/api/ExamSessions/{session['id']}/answers"
            self.assertEqual(request(save, "PUT", {qid: 8}, token)[0], 400)
            self.assertIn(request(save, "PUT", {qid: mask}, token)[0], (200, 204))
            status, result = request(f"/api/Exams/{exam}/submit", "POST",
                                     {"sessionId": session["id"], "answers": {qid: mask}}, token)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["score"], expected)
            self.assertEqual(request(path, token=token)[0], 404)

    def test_digital_scratchpad_is_opt_in_and_frozen_per_attempt(self):
        self.assertFalse(self.exam["allowDigitalScratchpad"])
        status, exam = request("/api/Exams", "POST", {
            "title": "Digital scratchpad", "durationMinutes": 60, "allowDigitalScratchpad": True,
            "questions": [{"text": "One plus one", "points": 1, "correctIndex": 0, "options": ["2", "3"]}]
        }, self.teacher)
        self.assertEqual(status, 201, exam)
        self.exam = exam
        exam_id = int(exam["id"])
        token = self.students[0][1]
        status, catalog = request("/api/Exams", token=token)
        self.assertEqual(status, 200)
        self.assertTrue(next(e for e in catalog if e["id"] == exam_id)["allowDigitalScratchpad"])
        self.assertEqual(self.start()[0], 200)
        self.execute_fixture_sql(f'UPDATE "Exams" SET "AllowDigitalScratchpad"=false WHERE "Id"={exam_id}')
        self.assertEqual(self.start(1)[0], 200)
        for index, expected in enumerate((True, False)):
            status, data = request(f"/api/Exams/{exam_id}", token=self.students[index][1])
            self.assertEqual(status, 200, data)
            self.assertEqual(data["allowDigitalScratchpad"], expected)

    def test_analysis_policy_is_frozen_but_attempt_access_is_live(self):
        def policy(attempt, index=0):
            status, data = self.analysis_session(attempt, index)
            self.assertEqual(status, 200, data)
            self.assertNotIn("questions", data)
            return data["allowSpeech"], data["flagHeadMovement"], data["allowedObjects"]

        _, first = self.start()
        self.assertEqual(policy(first), (False, True, []))
        exam_id = int(self.exam["id"])
        self.execute_fixture_sql(f"""UPDATE "Exams" SET "AllowSpeech"=true, "FlagHeadMovement"=false,
                "AllowedObjectsJson"='["book"]' WHERE "Id"={exam_id}""")
        _, second = self.start(1)
        self.assertEqual(policy(second, 1), (True, False, ["book"]))
        self.assertEqual(policy(first), (False, True, []))
        self.assertEqual(self.analysis_session(first, 1)[0], 404)
        _, resumed = self.start()
        self.assertEqual(self.analysis_session(first)[0], 403)
        self.assertEqual(policy(resumed), (False, True, []))
        self.execute_fixture_sql(f"""UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '5 seconds'
                WHERE "Id"={int(first['id'])}""")
        self.assertEqual(self.analysis_session(resumed)[0], 404)
        self.assertEqual(policy(second, 1), (True, False, ["book"]))
        status, _ = request(f"/api/Exams/{exam_id}/submit", "POST",
                            {"sessionId": second["id"], "answers": {}}, self.students[1][1])
        self.assertEqual(status, 200)
        self.assertEqual(self.analysis_session(second, 1)[0], 404)

    def test_analysis_receipts_are_scoped_to_active_attempt_and_channel(self):
        status, attempt = self.start()
        self.assertEqual(status, 200)
        path = f"/api/internal/sessions/{attempt['id']}/observed"
        def receipt(channel, index=0):
            return request(path, "POST", {"studentId": self.students[index][0], "channel": channel},
                           extra_headers={"X-Api-Key": AI_KEY})[0]
        self.assertEqual(receipt("camera", 1), 404)
        self.assertEqual(receipt("other"), 400)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(list(pool.map(receipt, ["camera", "audio"])), [204, 204])
        session_path = f"/api/ExamSessions/{attempt['id']}"
        status, current = request(session_path, token=self.teacher)
        self.assertEqual(status, 200)
        self.assertTrue(current["lastAnalysisAt"] and current["lastAudioAt"])
        self.assertEqual(request(session_path + "/terminate", "POST", token=self.teacher)[0], 200)
        self.assertEqual(receipt("audio"), 404)

    def test_group_credentials_are_scoped_and_reset_only_after_confirmation(self):
        group = 'ACCESS_' + uuid4().hex
        self.assertEqual(request('/api/groups', 'POST', {'name': group}, self.teacher)[0], 201)
        student_id, token, login, old_password = self.students[0]
        request(f'/api/groups/students/{student_id}', 'PUT', {'name': group}, self.teacher)
        path = '/api/groups/credentials'
        self.assertEqual(request(path+'?group='+group, token=token)[0], 403)
        self.assertEqual(request(path, 'POST', {'group':group,'studentIds':[student_id]}, token)[0], 403)
        status, content = request(path+'?group='+group, token=self.teacher)
        self.assertEqual(status, 200, content)
        rows = list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
        self.assertEqual([r['username'] for r in rows], [login])
        self.assertNotIn('password', rows[0])
        self.assertEqual(request('/api/Auth/login', 'POST', {'login':login,'password':old_password})[0],200)
        self.assertEqual(request(path, 'POST', {'group':group,'studentIds':[]}, self.teacher)[0],409)
        status, content = request(path, 'POST', {'group':group,'studentIds':[student_id]}, self.teacher)
        self.assertEqual(status, 200, content)
        rows = list(csv.DictReader(io.StringIO(content.decode('utf-8-sig'))))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['username'], login)
        self.assertGreaterEqual(len(rows[0]['password']), 12)
        self.assertEqual(request('/api/Auth/login', 'POST', {'login':login,'password':old_password})[0],401)
        status, fresh = request('/api/Auth/login', 'POST', {'login':login,'password':rows[0]['password']})
        self.assertEqual(status,200)
        self.assertEqual(request('/api/Auth/me',token=token)[0],401)
        self.students[0]=(student_id,fresh['response']['accessToken'],login,rows[0]['password'])
        other = self.students[1]
        self.assertEqual(request('/api/Auth/login', 'POST', {'login':other[2],'password':other[3]})[0],200)
        self.assertEqual(self.start()[0],200)
        self.assertEqual(request(path, 'POST', {'group':group,'studentIds':[student_id]}, self.teacher)[0],409)

    def test_stale_observation_review_is_rejected(self):
        status,session=self.start(); self.assertEqual(status,200)
        status,event=request('/api/Violations','POST',{'eventId':str(uuid4()),'examSessionId':session['id'],'violationType':'cell_phone','confidence':0.9,'relativeTimestampSeconds':2},extra_headers={'X-Api-Key':AI_KEY})
        self.assertEqual(status,201,event)
        path=f"/api/Violations/{event['id']}/review"
        version=event['reviewVersion']
        self.assertEqual(request(path,'PATCH',{'decision':'NoViolation','notes':'Allowed object','expectedVersion':version},self.teacher)[0],204)
        self.assertEqual(request(path,'PATCH',{'decision':'Confirmed','notes':'Stale decision','expectedVersion':version},self.teacher)[0],409)
        self.assertEqual(request(path.removesuffix('/review'),token=self.teacher)[1]['reviewDecision'],'NoViolation')

    def test_qti_preview_validates_package_and_does_not_create_exam(self):
        xml = (Path(__file__).parent / 'fixtures/qti-single-choice.xml').read_bytes()
        def upload(content, name='item.xml', token=None):
            boundary = 'qti-test'
            body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n').encode() + content + f'\r\n--{boundary}--\r\n'.encode()
            return request('/api/exams/import-qti', 'POST', body, token or self.teacher, f'multipart/form-data; boundary={boundary}')
        _, before = request('/api/Exams', token=self.teacher)
        status, preview = upload(xml)
        self.assertEqual(status, 200, preview); self.assertTrue(preview['canImport'])
        self.assertEqual(preview['questions'][0]['correctIndex'], 1)
        self.assertEqual(preview['questions'][0]['text'], 'Which number is even?')
        self.assertEqual(preview['questions'][0]['options'], ['3', '4'])
        _, after = request('/api/Exams', token=self.teacher)
        self.assertEqual(len(before), len(after))
        self.assertEqual(upload(xml, token=self.students[0][1])[0], 403)
        for invalid in [xml.replace(b'maxChoices="1"', b'maxChoices="2"'), xml.replace(b'match_correct', b'map_response'), xml.replace(b'<value>B</value>', b'<value>X</value>'), xml.replace(b'<p>', b'<p><img src="image.png"/>')]:
            status, result = upload(invalid)
            self.assertEqual(status, 200, result); self.assertFalse(result['canImport']); self.assertTrue(result['issues'])
        self.assertEqual(upload(b'<!DOCTYPE x [<!ENTITY e SYSTEM "file:///etc/passwd">]><x>&e;</x>')[0], 400)
        manifest = b'<manifest xmlns="http://www.imsglobal.org/xsd/imscp_v1p1"><resources><resource identifier="item" type="imsqti_item_xmlv2p1" href="items/item.xml"/></resources></manifest>'
        def package(extra=False):
            stream = io.BytesIO()
            with zipfile.ZipFile(stream, 'w') as archive:
                archive.writestr('imsmanifest.xml', manifest)
                archive.writestr('items/item.xml', xml)
                if extra: archive.writestr('../outside.xml', xml)
            return stream.getvalue()
        status, preview = upload(package(), 'items.zip')
        self.assertEqual(status, 200, preview); self.assertTrue(preview['canImport'])
        self.assertEqual(upload(package(True), 'items.zip')[0], 400)
        self.assertEqual(upload(b'not a zip', 'items.zip')[0], 400)

    def test_qti_true_false_scores_through_normal_exam_flow(self):
        xml = (Path(__file__).parent / 'fixtures/qti-true-false.xml').read_bytes()
        boundary = 'qti-boolean'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="boolean.xml"\r\n\r\n').encode() + xml + f'\r\n--{boundary}--\r\n'.encode()
        status, preview = request('/api/exams/import-qti', 'POST', body, self.teacher, f'multipart/form-data; boundary={boundary}')
        self.assertEqual(status,200,preview); self.assertTrue(preview['canImport'])
        status, self.exam = request('/api/Exams','POST',{'title':'True / false contract','durationMinutes':60,'questions':preview['questions']},self.teacher)
        self.assertEqual(status,201,self.exam)
        _, session = self.start(); question = self.exam['questions'][0]['id']
        status, result = request(f"/api/Exams/{self.exam['id']}/submit",'POST',{'sessionId':session['id'],'answers':{question:0}},self.students[0][1])
        self.assertEqual(status,200,result); self.assertEqual(result['score'],100)

    def test_grade_export_latest_attempt_and_teacher_scope(self):
        _, session = self.start(); sid = session['id']; token = self.students[0][1]
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", 'POST', {'sessionId':sid,'answers':{}}, token)[0], 200)
        def sql(query):
            subprocess.run(['docker','exec',os.environ['EXAMGUARDIAN_TEST_DB_CONTAINER'],'psql','-U','tester','-d','examguardian_test','-c',query], check=True, capture_output=True)
        # Isolated fixture state for export selection; the real evidence/review flow is covered separately.
        sql(f"""UPDATE "Sessions" SET "IntegrityVerdict"='Accepted', "EvidenceStatus"='Delivered' WHERE "Id"={sid}; UPDATE "Exams" SET "MaxAttempts"=2 WHERE "Id"={self.exam['id']};""")
        export = f"/api/Exams/{self.exam['id']}/grades?group=TEST"
        status, data = request(export, token=self.teacher)
        self.assertEqual(status, 200, data)
        status, catalog = request('/api/grade-exports', token=self.teacher)
        self.assertEqual(status, 200, catalog)
        exported = [exam for group in catalog if group['group'] == 'TEST' for exam in group['exams'] if exam['examId'] == self.exam['id']]
        self.assertEqual(len(exported), 1); self.assertEqual(exported[0]['eligibleCount'], 1)
        self.assertEqual(request('/api/grade-exports', token=token)[0], 403)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/grades", token=self.teacher)[0], 400)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/grades?group=OTHER", token=self.teacher)[0], 409)
        _, other_session = self.start(student=1)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit",'POST',{'sessionId':other_session['id'],'answers':{}},self.students[1][1])[0],200)
        sql(f"""UPDATE "Sessions" SET "IntegrityVerdict"='Accepted', "EvidenceStatus"='Delivered' WHERE "Id"={other_session['id']}; UPDATE "Users" SET "Group"='OTHER' WHERE "Id"='{self.students[1][0]}';""")
        _, original_csv = request(export, token=self.teacher)
        self.assertEqual([r['username'] for r in csv.DictReader(io.StringIO(original_csv.decode()))], [self.students[0][2]])
        _, other_csv = request(f"/api/Exams/{self.exam['id']}/grades?group=OTHER", token=self.teacher)
        self.assertEqual([r['username'] for r in csv.DictReader(io.StringIO(other_csv.decode()))], [self.students[1][2]])
        sql(f"""UPDATE "Users" SET "Group"=NULL WHERE "Id"='{self.students[1][0]}';""")
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/grades?group=", token=self.teacher)[0],200)

        other_teacher = jwt_token({'id':str(uuid4()), 'role':'Examiner','iss':'ExamGuardianTest','aud':'ExamGuardianTestClient','exp':int(time.time())+120})
        self.assertEqual(request(export, token=other_teacher)[0], 401)
        sql(f"""UPDATE "Sessions" SET "EvidenceStatus"='Expired' WHERE "Id"={sid};""")
        self.assertEqual(request(export, token=self.teacher)[0], 200)

        status, latest = self.start()
        self.assertEqual(status, 200, latest); self.assertNotEqual(latest['id'], sid)
        self.assertEqual(request(export, token=self.teacher)[0], 409)
        _, catalog = request('/api/grade-exports', token=self.teacher)
        self.assertFalse(any(exam['examId'] == self.exam['id'] for group in catalog if group['group'] == 'TEST' for exam in group['exams']))

    @unittest.skipIf(os.environ.get("EXAMGUARDIAN_TEST_DEVELOPMENT") == "true", "Production artifact contract")
    def test_production_artifact_has_no_development_admission(self):
        token=self.students[0][1]
        status,caps=request('/api/system/capabilities',token=token)
        self.assertEqual(status,200,caps); self.assertFalse(caps['developmentToolsAvailable'])
        self.assertEqual(caps['allowedOverrides'],[])
        self.assertEqual(request('/api/development/admissions','POST',{'examId':self.exam['id'],'overrides':['vmGate']},token)[0],404)
        admission=jwt_token({'sub':self.students[0][0],'exam_id':str(self.exam['id']),'purpose':'development-admission','jti':uuid4().hex,'overrides':'["vmGate"]','iss':'ExamGuardianTest','aud':'ExamGuardianDevelopmentAdmission','exp':int(time.time())+120})
        self.assertEqual(self.start(admissionToken=admission)[0],400)

    @unittest.skipUnless(os.environ.get("EXAMGUARDIAN_TEST_DEVELOPMENT") == "true", "DEV artifact contract")
    def test_development_identity_bypass_is_scoped_and_not_exportable(self):
        token = self.students[0][1]
        _, caps = request('/api/system/capabilities',token=token)
        self.assertTrue(caps['developmentToolsAvailable']); self.assertEqual(caps['allowedOverrides'], ['biometricAdmission'])
        body = {'examId':self.exam['id'],'overrides':['biometricAdmission']}
        path = '/api/development/admissions'
        self.assertEqual(request(path,'POST',body)[0],401)
        self.assertEqual(request(path,'POST',body,self.teacher)[0],403)
        self.assertEqual(request(path,'POST',dict(body,overrides=['vmGate']),token)[0],400)
        status, admission = request(path,'POST',body,token)
        self.assertEqual(status,200,admission)
        self.assertEqual(self.start(student=1,admissionToken=admission['admissionToken'])[0],400)
        status, session = self.start(admissionToken=admission['admissionToken'])
        self.assertEqual(status,200,session); self.assertTrue(session['identityVerificationSkipped'])
        # Normal verification on resume must not erase the DEV marker.
        status, resumed = self.start()
        self.assertEqual(status,200,resumed); self.assertTrue(resumed['identityVerificationSkipped'])
        sid = session['id']
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit",'POST',{'sessionId':sid,'answers':{}},token)[0],200)
        status, error = request(f'/api/ExamSessions/{sid}/review','POST',{'verdict':'Accepted','notes':'test'},self.teacher)
        self.assertEqual(status,409,error); self.assertIn('identity',error['message'])
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/grades?group=TEST",token=self.teacher)[0],409)
        _, catalog = request('/api/grade-exports',token=self.teacher)
        self.assertTrue(any(reason['code']=='identitySkipped' for group in catalog for reason in group['exclusions']))

    def test_client_cannot_set_test_markers_on_normal_admission(self):
        status,session=self.start(isTest=True,testPolicyJson='["vmGate"]')
        self.assertEqual(status,200,session); self.assertNotIn('isTest',session);self.assertNotIn('testPolicyJson',session)

    def test_no_anonymous_materials_or_review(self):
        for path in ["/api/ExamSessions", "/api/Violations/unreviewed", "/api/video/1/chunks"]:
            self.assertEqual(request(path)[0], 401, path)
        self.assertEqual(request("/api/Violations/report", "POST", {"examSessionId": 1, "violationType": "fake"})[0], 401)
        self.assertEqual(request("/api/Violations/1/review", "PATCH", {"decision": "Confirmed"})[0], 401)

    def test_admission_binding_and_signature(self):
        self.assertEqual(self.start(admissionToken="")[0], 400)
        self.assertEqual(self.start(admissionToken=self.admission(1))[0], 400)
        self.assertEqual(self.start(admissionToken=self.admission(exp=1))[0], 400)
        token = self.admission()
        self.assertEqual(self.start(admissionToken=token[:-4] + "aaaa")[0], 400)

    def test_student_id_cannot_impersonate(self):
        status, session = self.start(studentId=self.students[1][0])
        self.assertEqual(status, 200, session)
        self.assertEqual(session["studentId"], self.students[0][0])

    def test_parallel_start_is_one_attempt(self):
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.start(), range(4)))
        self.assertIn(200, [status for status, _ in results])
        self.assertTrue(all(status == 200 or (status == 409 and body.get("code") == "resume_required")
                            for status, body in results), results)
        self.assertEqual(len({body["id"] if status == 200 else body["sessionId"]
                              for status, body in results}), 1)

    def test_two_logins_cannot_share_commands_or_consume_the_same_approval(self):
        _, first, login, password = self.students[0]
        status, auth = request("/api/Auth/login", "POST", {"login":login, "password":password})
        self.assertEqual(status, 200)
        second = auth["response"]["accessToken"]
        body = {"examId": self.exam["id"], "admissionToken": self.admission(),
                "consentAccepted": True, "consentPolicyVersion": "2026-12-v2"}
        def start(token):
            return request("/api/ExamSessions/start", "POST", body, token, capabilities=False)
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(start, [first, second]))
        self.assertEqual(sorted(code for code, _ in results), [200, 409])
        winner = 0 if results[0][0] == 200 else 1
        active, waiting = (first, second) if winner == 0 else (second, first)
        session = results[winner][1]
        path = f"/api/ExamSessions/{session['id']}"
        headers = {"X-Session-Token":session["attemptToken"]}
        def heartbeat(token):
            return request(path+"/heartbeat", "POST", {}, token, extra_headers=headers)[0]
        self.assertEqual(heartbeat(active), 200)
        self.assertEqual(heartbeat(waiting), 403)
        self.assertEqual(request(path+"/answers","PUT",{},waiting,extra_headers=headers)[0], 403)
        self.assertEqual(request(path+"/interruption","POST",{"reason":"Changed device"},waiting)[0], 200)
        self.assertEqual(heartbeat(active), 403)
        _, appeal = request(path+"/interruption",token=self.teacher)
        decision = {"allow":True,"notes":"Device checked","at":appeal["at"]}
        self.assertEqual(request(path+"/interruption/decision","POST",decision,self.teacher)[0], 200)
        # Approval never revives an already consumed identity verification.
        self.assertEqual(start(waiting)[0], 409)
        body["admissionToken"] = self.admission()
        self.assertEqual(start(active)[0], 409)
        body["admissionToken"] = self.admission()
        status, resumed = start(waiting)
        self.assertEqual(status, 200)
        self.assertEqual(resumed["id"], session["id"])
        body["admissionToken"] = self.admission()
        self.assertEqual(start(waiting)[0], 409)
        self.assertEqual(heartbeat(active), 403)

    def test_closed_client_needs_teacher_and_denial_blocks_unused_attempts(self):
        self.execute_fixture_sql(f"""UPDATE "Exams" SET "MaxAttempts"=3 WHERE "Id"={int(self.exam['id'])}""")
        _, started = self.start()
        sid = started["id"]
        token = self.students[0][1]
        CAPABILITIES.pop(token)
        status, error = self.start()
        self.assertEqual(status, 409)
        self.assertEqual(error["code"], "resume_required")
        path = f"/api/ExamSessions/{sid}/interruption"
        self.assertEqual(request(path, "POST", {"reason":"Power outage"}, token)[0], 200)
        status, appeal = request(path, token=self.teacher)
        self.assertEqual(status, 200)
        decision = {"allow":False, "notes":"Access closed after review", "at":appeal["at"]}
        stale = {**decision, "at":"2000-01-01T00:00:00Z"}
        self.assertEqual(request(path+"/decision","POST",stale,self.teacher)[0], 409)
        self.assertEqual(request(path, "POST", {"reason":"Duplicate"}, token)[0], 409)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/terminate","POST",{},self.teacher)[0], 409)
        self.assertEqual(request(path+"/decision","POST",decision,token)[0], 403)
        self.assertEqual(request(path+"/decision","POST",decision,self.teacher)[0], 200)
        self.assertEqual(self.start()[0], 409)
        self.assertNotIn(self.exam["id"], [e["id"] for e in request("/api/Exams",token=token)[1]])

    def test_old_client_manifest_does_not_downgrade_resumed_recording(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        path = f"/api/video/{sid}/finalize"
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                                 {"sessionId":sid,"answers":{}},token)[0], 200)
        for stream in ("camera","screen"):
            for index in (1, 2):
                self.assertEqual(upload_video(sid,index,token,stream,offset=index-1)[0],200)
        self.assertEqual(request(path,"POST",{"camera":2,"screen":2},token)[1]["status"],"Delivered")
        review = {"verdict":"Accepted","notes":"All four clips checked"}
        self.assertEqual(request(f"/api/ExamSessions/{sid}/review","POST",review,self.teacher)[0],200)
        self.assertEqual(request(path,"POST",{"camera":1,"screen":1},token)[1]["status"],"Delivered")
        _, final = request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertEqual(final["integrityVerdict"], "Accepted")

    def test_interruption_deadline_grades_saved_answers_for_review(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        question = str(self.exam["questions"][0]["id"])
        correct = self.exam["questions"][0].get("correctIndex", 0)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {question: correct}, token)[0], 200)
        path = f"/api/ExamSessions/{sid}"
        self.assertEqual(request(path+"/interruption", "POST", {"reason":"Power lost"}, token)[0], 200)
        self.execute_fixture_sql(f'''UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '5 seconds' WHERE "Id"={int(sid)}''')
        for _ in range(50):
            _, state = request(path, token=self.teacher)
            if state["isFinished"]:
                break
            time.sleep(.1)
        self.assertEqual(state["status"], "TimedOut")
        self.assertEqual(state["integrityVerdict"], "UnderReview")
        self.assertTrue(state["scoreCalculated"])
        self.assertEqual(state["score"], 100)
        history = json.loads(state["integrityHistoryJson"] or "[]")
        self.assertTrue(any(entry.get("verdict") == "InterruptionUnresolved" for entry in history))
        self.assertEqual(self.start()[0], 409)
        for stream in ("camera", "screen"):
            self.assertEqual(upload_video(sid, 1, token, stream)[0], 200)
        self.assertEqual(request(f"/api/video/{sid}/finalize", "POST", {"camera": 1, "screen": 1}, token)[1]["status"], "Delivered")
        review = f"/api/ExamSessions/{sid}/review"
        payload = {"verdict": "Accepted", "notes": "Checked interruption recordings", "expectedVersion": state["reviewVersion"]}
        _, latest = request(path, token=self.teacher)
        self.assertTrue(latest["recordingReview"]["interruption"])
        payload["expectedVersion"] = latest["reviewVersion"]
        self.assertEqual(request(review, "POST", payload, self.teacher)[0], 409)
        self.assertEqual(request(review, "POST", {**payload, "recordingChecked": True}, self.teacher)[0], 200)

        # Also verify ResumeApproved reaching deadline is graded for review instead of AccessClosed.
        _, s2 = self.start(student=1)
        sid2, tok2 = s2["id"], self.students[1][1]
        self.assertEqual(request(f"/api/ExamSessions/{sid2}/answers", "PUT", {question: correct}, tok2)[0], 200)
        self.assertEqual(request(f"/api/ExamSessions/{sid2}/interruption", "POST", {"reason": "Router reboot"}, tok2)[0], 200)
        _, appeal = request(f"/api/ExamSessions/{sid2}/interruption", token=self.teacher)
        self.assertEqual(request(f"/api/ExamSessions/{sid2}/interruption/decision", "POST",
                                 {"allow": True, "notes": "Approved", "at": appeal["at"]}, self.teacher)[0], 200)
        self.execute_fixture_sql(f'''UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '5 seconds' WHERE "Id"={int(sid2)}''')
        for _ in range(50):
            _, state2 = request(f"/api/ExamSessions/{sid2}", token=self.teacher)
            if state2["isFinished"]:
                break
            time.sleep(.1)
        self.assertEqual(state2["status"], "TimedOut")
        self.assertEqual(state2["integrityVerdict"], "UnderReview")
        self.assertTrue(state2["scoreCalculated"])
        self.assertEqual(state2["score"], 100)

    def test_accept_with_documented_recording_gap_and_export(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        question = str(self.exam["questions"][0]["id"])
        correct = self.exam["questions"][0].get("correctIndex", 0)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                                 {"sessionId": sid, "answers": {question: correct}}, token)[0], 200)
        self.assertEqual(upload_video(sid, 1, token, "camera")[0], 200)
        status, partial = request(f"/api/video/{sid}/finalize", "POST", {"camera": 1, "screen": 1}, token)
        self.assertEqual(status, 200, partial)
        self.assertEqual(partial["status"], "Partial")

        _, current = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        review = f"/api/ExamSessions/{sid}/review"
        blocked = request(review, "POST", {
            "verdict": "Accepted", "notes": "Power outage lost screen clip",
            "expectedVersion": current["reviewVersion"]
        }, self.teacher)
        self.assertEqual(blocked[0], 409)
        self.assertEqual(blocked[1].get("code"), "incomplete_evidence")

        status, accepted = request(review, "POST", {
            "verdict": "Accepted", "notes": "Power outage lost screen clip",
            "expectedVersion": current["reviewVersion"], "acceptIncompleteEvidence": True
        }, self.teacher)
        self.assertEqual(status, 200, accepted)
        self.assertEqual(accepted["integrityVerdict"], "Accepted")
        self.assertTrue(accepted["acceptedWithGap"])

        status, data = request(f"/api/Exams/{self.exam['id']}/grades?group=TEST", token=self.teacher)
        self.assertEqual(status, 200, data)
        self.assertEqual(list(csv.DictReader(io.StringIO(data.decode("utf-8")))),
                         [{"username": self.students[0][2], "grade": "100"}])

        status, group_report = request(f"/api/group-results?examId={self.exam['id']}&group=TEST", token=self.teacher)
        self.assertEqual(status, 200, group_report)
        row = next(r for r in group_report["students"] if r["sessionId"] == sid)
        self.assertIn("recording gap", row["status"])

        # Late clip arrival preserves Accepted verdict, acceptedWithGap, evidenceStatus and export, while logging LateEvidenceReceived.
        self.assertEqual(upload_video(sid, 1, token, "screen")[0], 200)
        _, reopened = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertEqual(reopened["integrityVerdict"], "Accepted")
        self.assertEqual(reopened["evidenceStatus"], "Partial")
        self.assertTrue(reopened["acceptedWithGap"])
        self.assertTrue(any(h.get("verdict") == "LateEvidenceReceived" for h in json.loads(reopened["integrityHistoryJson"] or "[]")))
        status, data_after = request(f"/api/Exams/{self.exam['id']}/grades?group=TEST", token=self.teacher)
        self.assertEqual(status, 200, data_after)
        self.assertEqual(list(csv.DictReader(io.StringIO(data_after.decode("utf-8")))),
                         [{"username": self.students[0][2], "grade": "100"}])

    def test_environment_override_lifecycle_and_audit(self):
        exam_id = self.exam["id"]
        student_id, student_token = self.students[0][0], self.students[0][1]
        other_token = self.students[1][1]
        base = f"/api/Exams/{exam_id}/environment-overrides"

        self.assertEqual(request(base, token=student_token)[0], 403)
        self.assertEqual(request(base, "POST", {"studentId": student_id, "scopes": ["vm"], "reason": "x"}, student_token)[0], 403)
        self.assertEqual(request(f"{base}/{student_id}", "DELETE", token=student_token)[0], 403)

        status, granted = request(base, "POST", {
            "studentId": student_id, "scopes": ["vm", "displays"], "reason": "Verified laptop"
        }, self.teacher)
        self.assertEqual(status, 200, granted)
        self.assertEqual(granted["scopes"], ["displays", "vm"])

        _, catalog_s1 = request("/api/Exams", token=student_token)
        mine = next(e for e in catalog_s1 if e["id"] == exam_id)
        self.assertEqual(mine["environmentOverrides"], ["displays", "vm"])
        _, catalog_s2 = request("/api/Exams", token=other_token)
        other = next(e for e in catalog_s2 if e["id"] == exam_id)
        self.assertEqual(other["environmentOverrides"], [])

        status, session = self.start()
        self.assertEqual(status, 200, session)
        sid = session["id"]
        self.assertEqual(session["environmentOverrides"], ["displays", "vm"])
        self.assertIsNone(session["integrityHistoryJson"])
        _, teacher_session = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        history = json.loads(teacher_session["integrityHistoryJson"] or "[]")
        self.assertTrue(any(e.get("verdict") == "EnvironmentOverrideActive" for e in history))

        self.assertEqual(request(f"{base}/{student_id}", "DELETE", token=self.teacher)[0], 204)
        status, hb = request(f"/api/ExamSessions/{sid}/heartbeat", "POST", {}, student_token)
        self.assertEqual(status, 200, hb)
        self.assertEqual(hb["environmentOverrides"], [])
        _, after_revoke = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        history2 = json.loads(after_revoke["integrityHistoryJson"] or "[]")
        self.assertTrue(any(e.get("verdict") == "EnvironmentOverrideRevoked" for e in history2))

        gap_ev = {"examSessionId": sid, "eventId": str(uuid4()), "violationType": "recording_gap",
                  "confidence": 1, "relativeTimestampSeconds": 0, "metadata": json.dumps({"details": "desk: stopped"})}
        status, gap = request("/api/Violations/report", "POST", gap_ev, student_token)
        self.assertEqual(status, 200, gap)
        self.assertEqual(gap["priority"], "Warning")
        self.assertEqual(json.loads(gap["metadata"])["details"], "desk: stopped")

        resumed_ev = {"examSessionId": sid, "eventId": str(uuid4()), "violationType": "recording_resumed",
                      "confidence": 1, "relativeTimestampSeconds": 0, "metadata": json.dumps({"details": "desk"})}
        status, res = request("/api/Violations/report", "POST", resumed_ev, student_token)
        self.assertEqual(status, 200, res)
        self.assertEqual(res["priority"], "Observation")
        self.assertEqual(json.loads(res["metadata"])["details"], "desk")

    def test_approved_power_loss_requires_manual_recording_check(self):
        _, initial = self.start()
        sid, token = initial["id"], self.students[0][1]
        path = f"/api/ExamSessions/{sid}/interruption"
        self.execute_fixture_sql(f'''UPDATE "Sessions" SET "StartTime"=NOW()-INTERVAL '30 seconds',
            "LastSeenAt"=NOW()-INTERVAL '29 seconds' WHERE "Id"={int(sid)}''')
        self.assertEqual(request(path, "POST", {"reason":"Power outage"}, token)[0], 200)
        _, appeal = request(path, token=self.teacher)
        decision = {"allow":True, "notes":"Outage verified", "at":appeal["at"]}
        self.assertEqual(request(path+"/decision","POST",decision,self.teacher)[0], 200)
        _, resumed = self.start()
        self.assertEqual(resumed["id"], sid)
        self.assertEqual(resumed["deadlineUtc"], initial["deadlineUtc"])
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{}},token)[0],200)
        for stream in ("camera", "screen"):
            self.assertEqual(upload_video(sid,1,token,stream)[0],200)
            self.assertEqual(upload_video(sid,2,token,stream,offset=30)[0],200)
        _, manifest = request(f"/api/video/{sid}/finalize","POST",{"camera":2,"screen":2},token)
        self.assertEqual(manifest["status"],"Delivered")
        review = f"/api/ExamSessions/{sid}/review"
        payload = {"verdict":"Accepted","notes":"Checked both recordings"}
        self.assertEqual(request(review,"POST",payload,self.teacher)[0],409)
        self.assertEqual(request(review,"POST",{**payload,"recordingChecked":True},self.teacher)[0],200)

    def test_foreign_attempt_and_exam_are_rejected(self):
        _, session = self.start()
        sid = session["id"]
        other = self.students[1][1]
        self.assertEqual(request(f"/api/ExamSessions/{sid}", token=other)[0], 404)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {}, other)[0], 404)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {}}, other)[0], 404)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']+1000}/submit", "POST", {"sessionId": sid, "answers": {}}, self.students[0][1])[0], 400)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/finish?score=999", "PATCH", {}, self.students[0][1])[0], 404)

    def test_restore_answers_and_freeze_result(self):
        _, session = self.start()
        sid = session["id"]
        answer = {str(self.exam["questions"][0]["id"]): 0}
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", answer, self.students[0][1])[0], 200)
        _, restored = self.start()
        self.assertEqual(restored["savedAnswers"], answer)
        self.assertEqual(datetime.datetime.fromisoformat(restored["deadlineUtc"]), datetime.datetime.fromisoformat(session["deadlineUtc"]))
        status, result = request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": answer}, self.students[0][1])
        self.assertEqual(status, 200, result)
        self.assertEqual(result["score"], 100)
        _, repeated = request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {}}, self.students[0][1])
        self.assertEqual(repeated["score"], 100)
        self.assertEqual(self.start()[0], 409)

    def test_exam_questions_require_latest_attempt_for_this_student(self):
        exam_id = self.exam["id"]
        path = f"/api/Exams/{exam_id}"
        token = self.students[0][1]
        self.execute_fixture_sql(f'UPDATE "Exams" SET "MaxAttempts"=2 WHERE "Id"={exam_id}')
        status, first = self.start()
        self.assertEqual(status, 200, first)
        self.assertEqual(request(path + "/submit", "POST", {"sessionId": first["id"], "answers": {}}, token)[0], 200)
        status, second = self.start()
        self.assertEqual(status, 200, second)
        self.assertNotEqual(first["id"], second["id"])
        status, other = self.start(student=1)
        self.assertEqual(status, 200, other)
        for attempt in (first, other):
            headers = {"X-Session-Token": attempt["attemptToken"]}
            self.assertEqual(request(path, token=token, extra_headers=headers)[0], 404)
        status, exam = request(path, token=token)
        self.assertEqual(status, 200, exam)
        self.assertEqual(exam["questions"][0]["text"], "Select the first answer")

    def test_attempt_capability_required_and_rotated(self):
        _, session = self.start()
        sid = session["id"]
        token = self.students[0][1]
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {}, token, capabilities=False)[0], 403)
        old = session["attemptToken"]
        _, resumed = self.start()
        self.assertNotEqual(old, resumed["attemptToken"])
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {}, token, extra_headers={"X-Session-Token": old})[0], 403)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {}, token)[0], 200)
        self.assertEqual(request(f"/api/video/{sid}/chunks", token=token, capabilities=False)[0], 404)

    def test_concurrent_submissions_freeze_the_first_result(self):
        _,session=self.start(); sid=session["id"]
        question=str(self.exam["questions"][0]["id"])
        def submit(choice): return request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{question:choice}},self.students[0][1])
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            results=list(pool.map(submit,[0,1,0,1,0,1,0,1]))
        succeeded=[result for status,result in results if status==200]
        self.assertGreaterEqual(len(succeeded),1,results)
        self.assertTrue(all(status in (200,429) for status,_ in results),results)
        self.assertEqual(len({result["score"] for result in succeeded}),1,results)
        _,stored=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertEqual(stored["score"],succeeded[0]["score"])

    def test_proctor_termination_does_not_claim_a_calculated_score(self):
        _,session=self.start(); sid=session["id"]
        self.assertEqual(request(f"/api/ExamSessions/{sid}/terminate","POST",{},self.teacher)[0],200)
        status,result=request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{}},self.students[0][1])
        self.assertEqual(status,200,result)
        self.assertFalse(result["session"]["scoreCalculated"])
        self.assertEqual(result["session"]["status"],"TerminatedByProctor")

    def test_invalid_answer_is_not_accepted(self):
        _, session = self.start()
        self.assertEqual(request(f"/api/ExamSessions/{session['id']}/answers", "PUT", {"999999": 0}, self.students[0][1])[0], 400)

    def test_device_reports_have_one_overflow_notice_per_attempt(self):
        _, session = self.start()
        sid = int(session["id"])
        token = self.students[0][1]
        self.execute_fixture_sql(f"""
            INSERT INTO "Violations" ("ExamSessionId", "EventId", "ViolationType", "Confidence",
                                      "Timestamp", "IsReviewed", "ReviewDecision", "RelativeTimestampSeconds")
            SELECT {sid}, gen_random_uuid(), 'app_switched', 1, NOW(), false, 'Pending', 0
            FROM generate_series(1, 120)
        """)
        for kind in ["multiple_monitors", "remote_session"]:
            body = dict(eventId=str(uuid4()), examSessionId=sid, violationType=kind)
            code, receipt = request("/api/Violations/report", "POST", body, token)
            self.assertEqual((code, receipt["eventId"]), (200, body["eventId"]))
        code, rows = request(f"/api/Violations/by-session/{sid}", token=self.teacher)
        self.assertEqual((code, len(rows)), (200, 121))
        self.assertEqual(sum(r["violationType"] == "device_report_limit" for r in rows), 1)
        answers = {str(self.exam["questions"][0]["id"]): 0}
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", answers, token)[0], 200)

    def test_device_reports_are_bounded_and_separate_from_grading(self):
        _, first = self.start(0)
        _, second = self.start(1)
        token, other = self.students[0][1], self.students[1][1]
        path = "/api/Violations/report"
        def report(session, student, **fields):
            body = dict(eventId=str(uuid4()), examSessionId=session["id"], violationType="app_switched")
            body.update(fields)
            return request(path, "POST", body, student)

        self.assertEqual(report(first, token, violationType="cell_phone")[0], 400)
        self.assertEqual(report(first, token, metadata='{"episode":{"revision":3}}')[0], 400)
        self.assertEqual(report(first, token, relativeTimestampSeconds=600)[0], 400)
        self.assertEqual(report(first, token, metadata='x'*9000)[0], 413)
        status, original = report(first, token)
        self.assertEqual(status, 200)
        event = str(uuid4())
        status, receipt = report(first, token, eventId=event)
        self.assertEqual((status, receipt["eventId"], receipt["id"]), (200, event, original["id"]))
        for _ in range(32):
            code, _ = report(first, token)
            if code == 429:
                break
            self.assertEqual(code, 200)
        self.assertEqual(code, 429)
        self.assertEqual(report(second, other)[0], 200)
        for session, student in [(first, token), (second, other)]:
            sid = session["id"]
            self.assertEqual(len(request(f"/api/Violations/by-session/{sid}", token=self.teacher)[1]), 1)
            answers = {str(self.exam["questions"][0]["id"]): 0}
            code, saved = request(f"/api/ExamSessions/{sid}/answers", "PUT", answers, student)
            self.assertEqual((code, saved["savedAnswers"]), (200, answers))

    def test_review_verdicts_and_ownership(self):
        _, session = self.start()
        event = {"examSessionId": session["id"], "violationType": "prohibited_app", "confidence": 1, "relativeTimestampSeconds": 2, "eventId": str(uuid4())}
        status, observation = request("/api/Violations/report", "POST", event, self.students[0][1])
        self.assertEqual(status, 200, observation)
        _, duplicate = request("/api/Violations/report", "POST", event, self.students[0][1])
        self.assertEqual(duplicate["id"], observation["id"])
        self.assertEqual(request("/api/Violations/report", "POST", event, self.students[1][1])[0], 403)
        path = f"/api/Violations/{observation['id']}/review"
        self.assertEqual(request(path, "PATCH", {"decision": "Confirmed"}, self.students[0][1])[0], 403)
        self.assertEqual(request(path, "PATCH", {"decision": "Confirmed", "notes": " "}, self.teacher)[0], 400)
        for verdict in ["Confirmed", "Dismissed", "InsufficientEvidence", "NoViolation"]:
            self.assertEqual(request(path, "PATCH", {"decision": verdict, "notes": "Test reason"}, self.teacher)[0], 204)
            _, saved = request(f"/api/Violations/{observation['id']}", token=self.teacher)
            self.assertEqual(saved["reviewDecision"], verdict)
            self.assertIsNotNone(saved["reviewedBy"])

    def test_ai_episode_updates_keep_one_card_and_reopen_review(self):
        _, session = self.start()
        headers={'X-Api-Key':AI_KEY}
        event={'examSessionId':session['id'],'eventId':str(uuid4()),'violationType':'cell_phone',
               'confidence':.8,'relativeTimestampSeconds':2,'metadata':json.dumps({'episode':{'revision':1,'start':2,'last_observed':4}})}
        status, first=request('/api/Violations','POST',event,extra_headers=headers)
        self.assertEqual(status,201,first)
        path=f"/api/Violations/{first['id']}"
        self.assertEqual(request(path+'/review','PATCH',{'decision':'NoViolation','notes':'Initial clip reviewed'},self.teacher)[0],204)
        _, duplicate=request('/api/Violations','POST',event,extra_headers=headers)
        self.assertEqual(duplicate['reviewDecision'],'NoViolation')
        updated=dict(event,metadata=json.dumps({'episode':{'revision':2,'start':2,'last_observed':19}}))
        _, changed=request('/api/Violations','POST',updated,extra_headers=headers)
        self.assertEqual(changed['id'],first['id']); self.assertEqual(changed['reviewDecision'],'Pending')
        self.assertEqual(len(json.loads(changed['reviewHistoryJson'])),1)
        _, stale=request('/api/Violations','POST',event,extra_headers=headers)
        self.assertEqual(json.loads(stale['metadata'])['episode']['revision'],2)
        _, observations=request(f"/api/Violations/by-session/{session['id']}",token=self.teacher)
        self.assertEqual(len(observations),1)
        self.assertEqual(request('/api/Violations','POST',dict(event,violationType='book'),extra_headers=headers)[0],400)

    def test_teacher_scope_and_no_capability_disclosure(self):
        _, session=self.start()
        sid=session["id"]
        alien=jwt_token({"id":str(uuid4()),"sub":str(uuid4()),"role":"Examiner","iss":"ExamGuardianTest","aud":"ExamGuardianTestClient","exp":int(time.time())+60})
        for path in [f"/api/ExamSessions/{sid}",f"/api/Exams/{self.exam['id']}",f"/api/video/{sid}/chunks"]:
            self.assertEqual(request(path,token=alien)[0],401)
        _, visible=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertNotIn("attemptToken",visible)
        self.assertNotIn("evidenceToken",visible)
        self.assertNotIn("activeClientId",visible)

    def test_absolute_exam_window_and_late_arrival(self):
        now=datetime.datetime.now(datetime.timezone.utc)
        for start,expected in [(now-datetime.timedelta(days=1),409),(now-datetime.timedelta(minutes=30),200)]:
            body={"title":"Window contract","durationMinutes":60,"scheduledStartTime":start.isoformat(),"questions":[{"text":"Q","points":1,"correctIndex":0,"options":["A","B"]}]}
            status,exam=request('/api/Exams','POST',body,self.teacher)
            self.assertEqual(status,201,exam)
            status,session=self.start(examId=exam['id'],admissionToken=self.admission(exam_id=exam['id']))
            self.assertEqual(status,expected,session)
            if status==200:
                end=datetime.datetime.fromisoformat(session['deadlineUtc'].replace('Z','+00:00'))
                self.assertLess(abs((end-(start+datetime.timedelta(minutes=60))).total_seconds()),0.01)
            else:
                _,available=request('/api/Exams',token=self.students[0][1])
                self.assertNotIn(exam['id'],[x['id'] for x in available])

    def test_schedule_local_timezone_is_independent_of_browser_timezone(self):
        body={"title":"Timezone contract","durationMinutes":60,"scheduledStartLocal":"2026-10-15T02:05","timeZoneId":"Europe/Chisinau","questions":[{"text":"Q","points":1,"correctIndex":0,"options":["A","B"]}]}
        status,exam=request('/api/Exams','POST',body,self.teacher)
        self.assertEqual(status,201,exam)
        self.assertEqual(datetime.datetime.fromisoformat(exam['scheduledStartTime'].replace('Z','+00:00')),datetime.datetime(2026,10,14,23,5,tzinfo=datetime.timezone.utc))
        for local in ['2026-03-29T03:30','2026-10-25T03:30']:
            self.assertEqual(request('/api/Exams','POST',dict(body,scheduledStartLocal=local),self.teacher)[0],400)

    def test_group_and_schedule_gate_admission(self):
        for settings in [{"allowedGroup":"OTHER"},{"scheduledStartTime":(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(days=1)).isoformat()}]:
            body={"title":"Unavailable contract","durationMinutes":1,"questions":[{"text":"Question","points":1,"correctIndex":0,"options":["A","B"]}],**settings}
            status,exam=request("/api/Exams","POST",body,self.teacher)
            self.assertEqual(status,201,exam)
            self.assertEqual(self.start(examId=exam["id"],admissionToken=self.admission(exam_id=exam["id"]))[0],409)
            _, available=request("/api/Exams",token=self.students[0][1])
            if "allowedGroup" in settings:
                self.assertNotIn(exam["id"], [e["id"] for e in available])
            else:
                upcoming = next(e for e in available if e["id"] == exam["id"])
                self.assertEqual(upcoming["questions"], [])
                self.assertTrue(upcoming["scheduledStartTime"])
                self.assertTrue(upcoming["serverTimeUtc"])
                self.assertEqual(request(f"/api/Exams/{exam['id']}", token=self.students[0][1])[0], 404)

    def test_groups_creation_assignment_and_access(self):
        name = "GROUP-" + uuid4().hex
        self.assertEqual(request('/api/groups', 'POST', {'name': '  ' + name + '  '}, self.teacher)[0], 201)
        self.assertIn(name, request('/api/groups', token=self.teacher)[1])
        self.assertEqual(request('/api/groups', 'POST', {'name': name.lower()}, self.teacher)[0], 409)
        for invalid in ['', ' ' * 3, 'x' * 101]:
            self.assertEqual(request('/api/groups', 'POST', {'name': invalid}, self.teacher)[0], 400)
        student_id, token, *_ = self.students[0]
        self.assertEqual(request('/api/groups', token=token)[0], 403)
        self.assertEqual(request('/api/groups', 'POST', {'name': name+'other'}, token)[0], 403)
        self.assertEqual(request(f'/api/groups/students/{student_id}', 'PUT', {'name': name}, token)[0], 403)
        self.assertEqual(request(f'/api/groups/students/{student_id}', 'PUT', {'name': 'missing-'+name}, self.teacher)[0], 400)
        self.assertEqual(request(f'/api/groups/students/{student_id}', 'PUT', {'name': name}, self.teacher)[0], 204)
        self.assertEqual(request(f'/api/Students/{student_id}', token=self.teacher)[1]['group'], name)
        body = {'title':'Assigned future exam','allowedGroup':name,'durationMinutes':60,
                'scheduledStartTime':(datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(hours=1)).isoformat(),
                'questions':[{'text':'Q','points':1,'correctIndex':0,'options':['A','B']}]}
        status, exam = request('/api/Exams','POST',body,self.teacher)
        self.assertEqual(status,201,exam)
        self.assertIn(exam['id'], [e['id'] for e in request('/api/Exams', token=token)[1]])
        self.assertNotIn(exam['id'], [e['id'] for e in request('/api/Exams', token=self.students[1][1])[1]])
        self.assertEqual(self.start()[0],200)
        self.assertEqual(request(f'/api/groups/students/{student_id}', 'PUT', {'name':'TEST'}, self.teacher)[0],409)

    def test_integrity_is_distinct_from_academic_score(self):
        _,session=self.start(); sid=session["id"]; token=self.students[0][1]
        question=str(self.exam["questions"][0]["id"])
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{question:0}},token)[0],200)
        review=f"/api/ExamSessions/{sid}/review"
        self.assertEqual(request(review,"POST",{"verdict":"Rejected","notes":"No confirmed observation"},self.teacher)[0],409)
        self.assertEqual(request(review,"POST",{"verdict":"Accepted","notes":"Recordings missing"},self.teacher)[0],409)
        status,reviewed=request(review,"POST",{"verdict":"Inconclusive","notes":"Evidence incomplete"},self.teacher)
        self.assertEqual(status,200,reviewed); self.assertEqual(reviewed["score"],100)
        self.assertEqual(reviewed["integrityVerdict"],"Inconclusive")
        self.assertEqual(len(json.loads(reviewed["integrityHistoryJson"])),1)
        event={"examSessionId":sid,"eventId":str(uuid4()),"violationType":"app_switched","confidence":1,"relativeTimestampSeconds":0}
        self.assertEqual(request("/api/Violations/report","POST",event,token,capabilities=False,extra_headers={"X-Evidence-Token":session["evidenceToken"]})[0],200)
        _,changed=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertEqual(changed["integrityVerdict"],"UnderReview")
        self.assertEqual(changed["score"],100)

    @unittest.skipUnless(os.environ.get("EXAMGUARDIAN_TEST_DB_CONTAINER", "").startswith("examguardian-"),"Requires disposable database")
    def test_denied_and_expired_extensions_grade_only_server_answers(self):
        body = dict(title="No extension", durationMinutes=10, disconnectPolicy="Lenient",
                    questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)])
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201)
        qid = str(self.exam["questions"][0]["id"])
        for i in range(2):
            status, session = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(status, 200)
            token = self.students[i][1]
            sid = session["id"]
            self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {qid: 0}, token)[0], 200)
            self.execute_fixture_sql(f"""
                UPDATE "Sessions" SET "DeadlineUtc"=NOW(), "StartTime"=NOW()-INTERVAL '8 minutes',
                    "LastSeenAt"=NOW()-INTERVAL '20 seconds' WHERE "Id"={int(sid)}
            """)
            submit = f"/api/Exams/{self.exam['id']}/submit"
            ask = dict(sessionId=sid, answers={qid: 1}, requestExtraTime=True)
            self.assertEqual(request(submit, "POST", ask, token)[1]["session"]["status"], "ExtraTimeRequested")
            path = f"/api/ExamSessions/{sid}/interruption/extra-time"
            if i:
                self.execute_fixture_sql(f"""
                    UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '301 seconds' WHERE "Id"={int(sid)}
                """)
                self.assertEqual(request(path, "POST", dict(minutes=1, reason="Too late"), self.teacher)[0], 409)
            else:
                self.assertEqual(request(path, "POST", dict(minutes=0, reason="No exception"), self.teacher)[0], 204)
            result = request(submit, "POST", ask, token)[1]
            self.assertEqual((result["session"]["status"], result["score"]), ("TimedOut", 100))

    def test_extra_time_is_personal_single_use_and_requires_a_gap(self):
        body = dict(title="Extension", durationMinutes=10, disconnectPolicy="Lenient",
                    questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)])
        for invalid in ("Other", "Balanced"):
            self.assertEqual(request("/api/Exams", "POST", dict(body, disconnectPolicy=invalid), self.teacher)[0], 400)
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201)
        self.assertEqual(self.exam["disconnectPolicy"], "Lenient")
        qid = str(self.exam["questions"][0]["id"])
        for i in range(2):
            status, session = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(status, 200)
            token = self.students[i][1]
            sid = session["id"]
            save = f"/api/ExamSessions/{sid}/answers"
            self.assertEqual(request(save, "PUT", {qid: 0}, token)[0], 200)
            self.execute_fixture_sql(f"""
                UPDATE "Sessions" SET "DeadlineUtc"=NOW(), "StartTime"=NOW()-INTERVAL '1 minute',
                    "LastSeenAt"=NOW()-INTERVAL '{20 if i==0 else 0} seconds' WHERE "Id"={int(sid)}
            """)
            post = f"/api/Exams/{self.exam['id']}/submit"
            ask = dict(sessionId=sid, answers={qid: 1}, requestExtraTime=True)
            status, result = request(post, "POST", ask, token)
            self.assertEqual(status, 200)
            decision = f"/api/ExamSessions/{sid}/interruption/extra-time"
            grant = dict(minutes=2, reason="Observed interruption")
            if i == 1:
                self.assertEqual((result["session"]["status"], result["score"]), ("TimedOut", 100))
                self.assertEqual(request(decision, "POST", grant, self.teacher)[0], 409)
                continue
            self.assertEqual(result["session"]["status"], "ExtraTimeRequested")
            self.assertIsNone(result["score"])
            self.assertNotEqual(request(save, "PUT", {qid: 1}, token)[0], 200)
            self.assertEqual(request(decision, "POST", grant, token)[0], 403)
            self.assertEqual(request(decision, "POST", dict(grant, minutes=16), self.teacher)[0], 400)
            self.assertEqual(request(decision, "POST", grant, self.teacher)[0], 204)
            self.assertEqual(request(decision, "POST", grant, self.teacher)[0], 409)
            self.assertEqual(request(post, "POST", ask, token)[1]["session"]["status"], "Extended")
            self.assertEqual(request(save, "PUT", {qid: 1}, token)[0], 200)
            self.assertEqual(request(post, "POST", dict(ask, requestExtraTime=False), token)[1]["score"], 0)

    def test_late_answer_cannot_be_added_after_score_or_review_window(self):
        body = dict(title="Late answer limits", durationMinutes=10, recordQuestionActivity=True,
                    questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)])
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201)
        qid = str(self.exam["questions"][0]["id"])
        for i, age in enumerate([0, 301]):
            token = self.students[i][1]
            status, session = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(status, 200)
            sid = session["id"]
            self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {qid: 0}, token)[0], 200)
            query = (f'UPDATE "Sessions" SET "StartTime"=NOW()-INTERVAL \'10 minutes\', '
                     f'"DeadlineUtc"=NOW()-INTERVAL \'{age} seconds\' WHERE "Id"={int(sid)}')
            subprocess.run(["docker", "exec", os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"], "psql",
                            "-U", "tester", "-d", "examguardian_test", "-c", query], check=True, capture_output=True)
            post = f"/api/Exams/{self.exam['id']}/submit"
            if age == 0:
                self.assertEqual(request(post, "POST", dict(sessionId=sid, answers={qid: 0}), token)[0], 200)
            late = dict(sessionId=sid, answers={qid: 1}, editTimes={qid: 1})
            status, result = request(post, "POST", late, token)
            self.assertEqual((status, result["score"]), (200, 100))
            journal = request(f"/api/video/{sid}/timeline/questions", token=self.teacher)[1]
            self.assertEqual(journal["lateAnswers"], [])

    def test_stale_submit_does_not_consume_late_review(self):
        status, self.exam = request("/api/Exams", "POST", dict(
            title="Ordered late answers", durationMinutes=10, recordQuestionActivity=True,
            questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)]), self.teacher)
        self.assertEqual(status, 201)
        qid = str(self.exam["questions"][0]["id"])
        token = self.students[0][1]
        status, session = self.start(supportsRecordingOptions=True, supportsAnswerRevisions=True)
        self.assertEqual(status, 200, session)
        sid = session["id"]
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {qid: 0}, token,
                                 extra_headers={"X-Answer-Revision": "2"})[0], 200)
        self.execute_fixture_sql(f'UPDATE "Sessions" SET "DeadlineUtc"=NOW() WHERE "Id"={int(sid)}')
        post = f"/api/Exams/{self.exam['id']}/submit"
        journal = f"/api/video/{sid}/timeline/questions"
        for revision in (1, 2, None, 3):
            body = dict(sessionId=sid, answers={qid: 1}, editTimes={qid: 0}, answerRevision=revision)
            status, result = request(post, "POST", body, token)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["score"], 100)
            self.assertEqual(result["session"]["answerRevision"], 2)
            self.assertEqual(len(request(journal, token=self.teacher)[1]["lateAnswers"]),
                             1 if revision == 3 else 0)

    def test_late_answer_requires_a_single_teacher_decision(self):
        body = dict(title="Late answer", durationMinutes=10, recordQuestionActivity=True,
                    questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)])
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201)
        qid = str(self.exam["questions"][0]["id"])
        for i, accept in enumerate([True, False]):
            token = self.students[i][1]
            status, session = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(status, 200)
            sid = session["id"]
            self.assertEqual(request(f"/api/ExamSessions/{sid}/answers", "PUT", {qid: 0}, token)[0], 200)
            query = f'UPDATE "Sessions" SET "DeadlineUtc"=NOW() WHERE "Id"={int(sid)}'
            subprocess.run(["docker", "exec", os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"], "psql",
                            "-U", "tester", "-d", "examguardian_test", "-c", query], check=True, capture_output=True)
            post = f"/api/Exams/{self.exam['id']}/submit"
            late = dict(sessionId=sid, answers={qid: 1}, editTimes={qid: 0})
            for _ in range(2):
                status, result = request(post, "POST", late, token)
                self.assertEqual(status, 200)
                self.assertEqual(result["score"], 100)
            path = f"/api/video/{sid}/timeline/questions"
            decision = path + f"/{qid}/decision"
            review = dict(accept=accept, reason="Checked the recording", acknowledgeUnverifiedTime=accept)
            unconfirmed = dict(accept=True, reason="Trust the device clock")
            self.assertEqual(request(decision, "POST", unconfirmed, self.teacher)[0], 400)
            self.assertEqual(request(decision, "POST", review, token)[0], 403)
            self.assertEqual(request(decision, "POST", dict(accept=True, reason=" "), self.teacher)[0], 400)
            self.assertEqual(request(decision, "POST", review, self.teacher)[0], 204)
            self.assertEqual(request(decision, "POST", review, self.teacher)[0], 409)
            journal = request(path, token=self.teacher)[1]
            change, = journal["lateAnswers"]
            self.assertTrue(change["deadlineUtc"])
            self.assertEqual((change["original"], change["proposed"], change["accepted"]), (["A"], ["B"], accept))
            self.assertEqual(journal["questions"][0]["finalAnswer"], ["B" if accept else "A"])
            self.assertEqual(request(post, "POST", late, token)[1]["score"], 0 if accept else 100)

    def test_deadline_grades_previously_saved_answers(self):
        _,session=self.start(); sid=session["id"]; token=self.students[0][1]
        correct={str(self.exam["questions"][0]["id"]):0}
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers","PUT",correct,token)[0],200)
        query=f"UPDATE \"Sessions\" SET \"DeadlineUtc\"=NOW()-INTERVAL '5 seconds' WHERE \"Id\"={int(sid)}"
        subprocess.run(["docker","exec",os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"],"psql","-U","tester","-d","examguardian_test","-c",query],check=True,capture_output=True)
        self.assertEqual(request(f"/api/ExamSessions/{sid}/answers","PUT",{},token)[0],409)
        status,result=request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{}},token)
        self.assertEqual(status,200,result); self.assertEqual(result["score"],100)
        self.assertEqual(result["session"]["status"],"TimedOut")

    def test_parallel_chunk_retries_and_recovery(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        clip = Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).read_bytes()
        # A valid MP4 free box spans multiple copy buffers.
        clip += (150008).to_bytes(4, "big") + b"free" + bytes(150000)
        other = clip[:-1] + b"x"
        digest = hashlib.sha256(clip).hexdigest().upper()
        def send(content):
            return upload_video(sid, 1, token, content=content)

        self.assertEqual(send(bytes(32))[0], 400)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            for status, result in pool.map(send, [clip] * 4):
                self.assertEqual(status, 200, result)
                self.assertEqual(result["sha256"], digest)
                self.assertEqual(result["sizeBytes"], len(clip))
        self.assertEqual(upload_video(sid, 1, token, content=clip, offset=2)[0], 409)
        self.assertEqual(send(other)[0], 409)

        # Simulate missing media with intact metadata in the disposable API.
        path = f"/app/ExamVideos/{sid}/chunk_000001.mp4"
        subprocess.run(["docker", "exec", os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"],
                        "mv", path, path + ".offline"], check=True, timeout=10)
        listing = f"/api/video/{sid}/chunks"
        self.assertEqual(send(other)[0], 409)
        self.assertEqual(request(listing, token=self.teacher), (200, []))
        self.assertEqual(send(clip)[0], 200)
        status, chunks = request(listing, token=self.teacher)
        self.assertEqual(status, 200)
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0]["metadata"]["sha256"], digest)
        self.assertTrue(request(chunks[0]["url"]) == (200, clip))

    def test_evidence_manifest_does_not_hide_missing_screen(self):
        _, session=self.start(); sid=session["id"]; token=self.students[0][1]
        event={"examSessionId":sid,"eventId":str(uuid4()),"violationType":"prohibited_app","confidence":1,"relativeTimestampSeconds":0}
        _,observation=request('/api/Violations/report','POST',event,token)
        self.assertEqual(observation['priority'],'Warning')
        self.assertEqual(request(f"/api/Violations/{observation['id']}/review",'PATCH',{'decision':'NoViolation','notes':'Permitted context checked'},self.teacher)[0],204)
        self.assertEqual(upload_video(sid,1,token)[0],200)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit","POST",{"sessionId":sid,"answers":{}},token)[0],200)
        path=f"/api/video/{sid}/finalize"
        status,partial=request(path,"POST",{"camera":1,"screen":1},token)
        self.assertEqual(status,200,partial); self.assertEqual(partial["status"],"Partial")
        self.assertEqual(upload_video(sid,1,token,"screen")[0],200)
        status,complete=request(path,"POST",{"camera":1,"screen":1},token)
        self.assertEqual(status,200,complete); self.assertEqual(complete["status"],"Delivered")
        status,review=request(f"/api/ExamSessions/{sid}/review","POST",{"verdict":"Accepted","notes":"Both recordings inspected"},self.teacher)
        self.assertEqual(status,200,review); self.assertEqual(review["integrityVerdict"],"Accepted")
        export = f"/api/Exams/{self.exam['id']}/grades?group=TEST"
        self.assertEqual(request(export)[0], 401)
        self.assertEqual(request(export, token=token)[0], 403)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']+100000}/grades?group=TEST", token=self.teacher)[0], 404)
        status, data = request(export, token=self.teacher)
        self.assertEqual(status, 200, data)
        self.assertEqual(list(csv.DictReader(io.StringIO(data.decode('utf-8')))), [{'username': self.students[0][2], 'grade': '0'}])

        self.assertEqual(upload_video(sid,1,token)[0],200)
        _,unchanged=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertEqual(unchanged["integrityVerdict"],"Accepted")
        # Late clip/manifest after a finalized Accepted verdict logs LateEvidenceReceived without clearing
        # evidenceStatus or blocking LMS export via the 7-day student evidence token.
        self.assertEqual(upload_video(sid,2,token)[0],200)
        _,changed=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertEqual(changed["integrityVerdict"],"Accepted")
        self.assertEqual(changed["evidenceStatus"],"Delivered")
        self.assertTrue(any(h.get("verdict") == "LateEvidenceReceived" for h in json.loads(changed["integrityHistoryJson"] or "[]")))
        self.assertEqual(request(export, token=self.teacher)[0], 200)
        _,late_manifest=request(path,"POST",{"camera":1,"screen":1},token)
        self.assertEqual(late_manifest["status"],"Delivered")
        _,after_manifest=request(f"/api/ExamSessions/{sid}",token=self.teacher)
        self.assertTrue(any("Partial" in (h.get("notes") or "") for h in json.loads(after_manifest["integrityHistoryJson"] or "[]")))

    def test_video_indices_retries_and_access(self):
        _, session = self.start()
        sid = session["id"]
        content = Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).read_bytes()
        def upload(index, content=content):
            boundary = "testboundary"
            body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"sessionId\"\r\n\r\n{sid}\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"chunkIndex\"\r\n\r\n{index}\r\n"
                f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"test.mp4\"\r\nContent-Type: video/mp4\r\n\r\n").encode() + content + f"\r\n--{boundary}--\r\n".encode()
            return request("/api/video/upload-chunk", "POST", body, self.students[0][1], f"multipart/form-data; boundary={boundary}")
        self.assertEqual(upload(1, b"\x00\x00\x00\x18ftypmp42")[0], 400)
        self.assertEqual(upload(1)[0], 200)
        self.assertEqual(upload(1)[0], 200)
        self.assertEqual(upload(1, content + b"changed")[0], 409)
        self.assertEqual(upload(3)[0], 200)
        status, chunks = request(f"/api/video/{sid}/chunks", token=self.teacher)
        self.assertEqual(status, 200, chunks)
        self.assertEqual([c["chunkIndex"] for c in chunks], [1, 3])
        self.assertEqual(request(f"/api/video/{sid}/chunks", token=self.students[1][1])[0], 404)
        self.assertEqual(request(f"/api/video/{sid}/1")[0], 401)
        self.assertEqual(request(chunks[0]["url"])[0], 200)
        self.assertEqual(request(chunks[0]["url"].replace(f"/{sid}/1?", f"/{sid}/3?"))[0], 401)

    def test_question_and_option_shuffling_preserves_grading_and_journal(self):
        questions = [
            {"text": f"Q{i}", "points": 1, "options": [f"A{i}", f"B{i}", f"C{i}", f"D{i}"], "correctIndex": 0}
            for i in range(5)
        ]
        questions.append({
            "text": "Multi", "points": 2,
            "options": ["M0", "M1", "M2", "M3"], "correctIndices": [0, 2]
        })
        body = {
            "title": "Shuffled", "durationMinutes": 60,
            "recordQuestionActivity": True, "shuffleQuestions": True, "shuffleOptions": True,
            "questions": questions
        }
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201, self.exam)
        self.assertTrue(self.exam["shuffleQuestions"] and self.exam["shuffleOptions"])
        exam_id = self.exam["id"]
        token = self.students[0][1]
        status, session = self.start(0, supportsRecordingOptions=True)
        self.assertEqual(status, 200, session)
        sid = session["id"]
        delivered = request(f"/api/Exams/{exam_id}", token=token)[1]
        self.assertTrue(delivered["shuffleQuestions"] and delivered["shuffleOptions"])
        self.assertEqual(delivered["questions"], request(f"/api/Exams/{exam_id}", token=token)[1]["questions"])
        answers = {}
        expected_multi_texts = {"M0", "M2"}
        for q in delivered["questions"]:
            if q["multipleAnswers"]:
                mask = 0
                for opt in q["options"]:
                    if opt["text"] in expected_multi_texts:
                        mask |= (1 << opt["orderIndex"])
                answers[str(q["id"])] = mask
            else:
                idx = int(q["text"][1:])
                target = f"A{idx}"
                chosen = next(opt["orderIndex"] for opt in q["options"] if opt["text"] == target)
                answers[str(q["id"])] = chosen
        status, result = request(f"/api/Exams/{exam_id}/submit", "POST", {"sessionId": sid, "answers": answers}, token)
        self.assertEqual((status, result["score"]), (200, 100))
        journal = request(f"/api/video/{sid}/timeline/questions", token=self.teacher)[1]
        for jq in journal["questions"]:
            if jq["prompt"] == "Multi":
                self.assertCountEqual(jq["finalAnswer"], ["M0", "M2"])
            else:
                idx = int(jq["prompt"][1:])
                self.assertEqual(jq["finalAnswer"], [f"A{idx}"])

    def test_finalized_verdicts_and_reviewed_episodes_are_protected(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        headers = {'X-Api-Key': AI_KEY}
        # Client observation must be untrusted (confidence 0, source client).
        client_evt = {"examSessionId": sid, "eventId": str(uuid4()), "violationType": "app_switched", "confidence": 1, "relativeTimestampSeconds": 0}
        status, client_obs = request("/api/Violations/report", "POST", client_evt, token)
        self.assertEqual(status, 200, client_obs)
        self.assertEqual(client_obs["confidence"], 0)
        self.assertEqual(client_obs["source"], "client")
        # AI Dismissed episode stays Dismissed on further revisions.
        dismissed_evt = {
            "examSessionId": sid, "eventId": str(uuid4()), "violationType": "multiple_faces",
            "confidence": 0.9, "relativeTimestampSeconds": 1,
            "metadata": json.dumps({"episode": {"revision": 1, "start": 1, "last_observed": 3, "samples": 3, "status": "observed"}})
        }
        status, ai_obs = request("/api/Violations", "POST", dismissed_evt, extra_headers=headers)
        self.assertEqual(status, 201, ai_obs)
        self.assertEqual(ai_obs["source"], "ai")
        self.assertEqual(request(f"/api/Violations/{ai_obs['id']}/review", "PATCH", {"decision": "Dismissed", "notes": "Poster on wall"}, self.teacher)[0], 204)
        more_dismissed = dict(dismissed_evt, metadata=json.dumps({"episode": {"revision": 2, "start": 1, "last_observed": 18, "samples": 10, "status": "observed"}}))
        _, after = request("/api/Violations", "POST", more_dismissed, extra_headers=headers)
        self.assertEqual(after["reviewDecision"], "Dismissed")
        # Closing update without new evidence must not reopen NoViolation.
        no_vio_evt = {
            "examSessionId": sid, "eventId": str(uuid4()), "violationType": "looking_down",
            "confidence": 0.8, "relativeTimestampSeconds": 1,
            "metadata": json.dumps({"episode": {"revision": 1, "start": 1, "last_observed": 3, "samples": 3, "status": "observed"}})
        }
        _, nv_obs = request("/api/Violations", "POST", no_vio_evt, extra_headers=headers)
        self.assertEqual(request(f"/api/Violations/{nv_obs['id']}/review", "PATCH", {"decision": "NoViolation", "notes": "Scratchpad"}, self.teacher)[0], 204)
        closing_nv = dict(no_vio_evt, metadata=json.dumps({"episode": {"revision": 2, "start": 1, "last_observed": 3, "samples": 3, "status": "ended"}}))
        _, after_close = request("/api/Violations", "POST", closing_nv, extra_headers=headers)
        self.assertEqual(after_close["reviewDecision"], "NoViolation")
        # Confirm client_obs and reject attempt; late report & upload must NOT overwrite Rejected.
        self.assertEqual(request(f"/api/Violations/{client_obs['id']}/review", "PATCH", {"decision": "Confirmed", "notes": "Verified"}, self.teacher)[0], 204)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid, "answers": {}}, token)[0], 200)
        status, rej = request(f"/api/ExamSessions/{sid}/review", "POST", {"verdict": "Rejected", "notes": "Confirmed violation"}, self.teacher)
        self.assertEqual((status, rej["integrityVerdict"]), (200, "Rejected"))
        late_client = {"examSessionId": sid, "eventId": str(uuid4()), "violationType": "multiple_monitors", "confidence": 1, "relativeTimestampSeconds": 0}
        self.assertEqual(request("/api/Violations/report", "POST", late_client, token, capabilities=False, extra_headers={"X-Evidence-Token": session["evidenceToken"]})[0], 200)
        self.assertEqual(upload_video(sid, 1, token)[0], 200)
        _, still_rejected = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertEqual(still_rejected["integrityVerdict"], "Rejected")
        late_entries = [h for h in json.loads(still_rejected["integrityHistoryJson"] or "[]") if h.get("verdict") == "LateEvidenceReceived"]
        self.assertGreaterEqual(len(late_entries), 2)

    def test_extended_attempt_survives_restart_and_tracks_outage_context(self):
        body = dict(title="Lenient outage", durationMinutes=1, disconnectPolicy="Lenient",
                    questions=[dict(text="Pick A", options=["A", "B"], correctIndex=0)])
        status, self.exam = request("/api/Exams", "POST", body, self.teacher)
        self.assertEqual(status, 201)
        exam_id = self.exam["id"]
        sessions = []
        for i in range(2):
            status, s = self.start(i, supportsRecordingOptions=True)
            self.assertEqual(status, 200, s)
            sessions.append(s)
        # Simulate simultaneous mid-exam gap for both students.
        for s in sessions:
            self.execute_fixture_sql(f"""
                UPDATE "Sessions" SET "StartTime"=NOW()-INTERVAL '2 minutes',
                    "DeadlineUtc"=NOW()+INTERVAL '5 seconds',
                    "LastSeenAt"=NOW()-INTERVAL '30 seconds' WHERE "Id"={int(s['id'])}
            """)
        self.assertEqual(request(f"/api/ExamSessions/{sessions[0]['id']}/heartbeat", "POST", {}, self.students[0][1])[0], 200)
        self.assertEqual(request(f"/api/ExamSessions/{sessions[1]['id']}/heartbeat", "POST", {}, self.students[1][1])[0], 200)
        # Both students now have MeasuredOutageSeconds >= 25 and concurrentOutageCount >= 1.
        status, live = request(f"/api/Exams/{exam_id}/live-attempts", token=self.teacher)
        self.assertEqual(status, 200, live)
        for item in live:
            self.assertGreaterEqual(item["measuredOutageSeconds"], 25)
            self.assertGreaterEqual(item["concurrentOutageCount"], 1)
        # Now let student 0's deadline elapse with a recent contact (gap < 10s); prior outage still qualifies.
        s0 = sessions[0]
        self.execute_fixture_sql(f"""
            UPDATE "Sessions" SET "DeadlineUtc"=NOW()-INTERVAL '1 second', "LastSeenAt"=NOW()-INTERVAL '2 seconds' WHERE "Id"={int(s0['id'])}
        """)
        post = f"/api/Exams/{exam_id}/submit"
        res = request(post, "POST", dict(sessionId=s0["id"], answers={}, requestExtraTime=True), self.students[0][1])[1]
        self.assertEqual(res["session"]["status"], "ExtraTimeRequested")
        self.assertEqual(request(f"/api/ExamSessions/{s0['id']}/interruption/extra-time", "POST", dict(minutes=5, reason="Class outage"), self.teacher)[0], 204)
        # Resume after restart (same scheduled window ended, extended deadline still active).
        self.execute_fixture_sql(f"""
            UPDATE "Exams" SET "ScheduledStartTime"=NOW()-INTERVAL '10 minutes' WHERE "Id"={int(exam_id)}
        """)
        resumed_status, resumed = self.start(0, supportsRecordingOptions=True, extra_headers={"X-Session-Token": s0["attemptToken"]})
        self.assertEqual(resumed_status, 200, resumed)
        self.assertEqual(resumed["status"], "Extended")
        deadline = datetime.datetime.fromisoformat(resumed["deadlineUtc"].replace("Z", "+00:00"))
        self.assertGreater(deadline, datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(minutes=3))

    def test_upload_bounds_reject_future_chunk_index_and_offset(self):
        _, session = self.start()
        sid, token = session["id"], self.students[0][1]
        self.assertEqual(upload_video(sid, 500, token)[0], 400)
        self.assertEqual(upload_video(sid, 1, token, offset=600)[0], 400)

    def test_contextual_observations_do_not_block_acceptance_or_export(self):
        headers = {'X-Api-Key': AI_KEY}
        _, s0 = self.start(0)
        sid0, tok0 = s0["id"], self.students[0][1]
        st, ai_ctx = request("/api/Violations", "POST", {
            "examSessionId": sid0, "eventId": str(uuid4()),
            "violationType": "looking_away_left", "confidence": 0.7, "relativeTimestampSeconds": 1
        }, extra_headers=headers)
        self.assertEqual(st, 201, ai_ctx)
        st, cli_ctx = request("/api/Violations/report", "POST", {
            "examSessionId": sid0, "eventId": str(uuid4()),
            "violationType": "app_switched", "confidence": 0, "relativeTimestampSeconds": 0
        }, tok0)
        self.assertEqual(st, 200, cli_ctx)
        self.assertEqual(upload_video(sid0, 1, tok0, "camera")[0], 200)
        self.assertEqual(upload_video(sid0, 1, tok0, "screen")[0], 200)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid0, "answers": {}}, tok0)[0], 200)
        self.assertEqual(request(f"/api/video/{sid0}/finalize", "POST", {"camera": 1, "screen": 1}, tok0)[1]["status"], "Delivered")
        _, dto0 = request(f"/api/ExamSessions/{sid0}", token=self.teacher)
        self.assertEqual(dto0["pendingObservationCount"], 2)
        self.assertEqual(dto0["blockingPendingObservationCount"], 0)
        status, accepted = request(f"/api/ExamSessions/{sid0}/review", "POST", {
            "verdict": "Accepted", "notes": "Contextual glances reviewed in clip"
        }, self.teacher)
        self.assertEqual((status, accepted["integrityVerdict"]), (200, "Accepted"))
        status, csv_bytes = request(f"/api/Exams/{self.exam['id']}/grades?group=TEST", token=self.teacher)
        self.assertEqual(status, 200, csv_bytes)
        self.assertIn(self.students[0][2], csv_bytes.decode("utf-8"))
        # Explicitly confirming a contextual observation reopens review and blocks Accepted.
        self.assertEqual(request(f"/api/Violations/{ai_ctx['id']}/review", "PATCH", {
            "decision": "Confirmed", "notes": "Confirmed off-camera assistance"
        }, self.teacher)[0], 204)
        self.assertEqual(request(f"/api/ExamSessions/{sid0}/review", "POST", {
            "verdict": "Accepted", "notes": "Should fail while confirmed"
        }, self.teacher)[0], 409)
        status, rejected = request(f"/api/ExamSessions/{sid0}/review", "POST", {
            "verdict": "Rejected", "notes": "Confirmed violation"
        }, self.teacher)
        self.assertEqual((status, rejected["integrityVerdict"]), (200, "Rejected"))

        # Warning-priority device checks (virtual_machine) still require an explicit decision before Accepted.
        _, s1 = self.start(1)
        sid1, tok1 = s1["id"], self.students[1][1]
        st, vm_obs = request("/api/Violations/report", "POST", {
            "examSessionId": sid1, "eventId": str(uuid4()),
            "violationType": "virtual_machine", "confidence": 0, "relativeTimestampSeconds": 0
        }, tok1)
        self.assertEqual(st, 200, vm_obs)
        self.assertEqual(vm_obs["priority"], "Warning")
        self.assertEqual(upload_video(sid1, 1, tok1, "camera")[0], 200)
        self.assertEqual(upload_video(sid1, 1, tok1, "screen")[0], 200)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST", {"sessionId": sid1, "answers": {}}, tok1)[0], 200)
        self.assertEqual(request(f"/api/video/{sid1}/finalize", "POST", {"camera": 1, "screen": 1}, tok1)[1]["status"], "Delivered")
        _, dto1 = request(f"/api/ExamSessions/{sid1}", token=self.teacher)
        self.assertEqual(dto1["blockingPendingObservationCount"], 1)
        self.assertEqual(request(f"/api/ExamSessions/{sid1}/review", "POST", {
            "verdict": "Accepted", "notes": "Must clear warning first"
        }, self.teacher)[0], 409)
        self.assertEqual(request(f"/api/Violations/{vm_obs['id']}/review", "PATCH", {
            "decision": "NoViolation", "notes": "Host VBS confirmed"
        }, self.teacher)[0], 204)
        status, accepted1 = request(f"/api/ExamSessions/{sid1}/review", "POST", {
            "verdict": "Accepted", "notes": "Cleared warning"
        }, self.teacher)
        self.assertEqual((status, accepted1["integrityVerdict"]), (200, "Accepted"))

    def test_periodic_identity_receipts_are_bound_to_the_attempt_and_idempotent(self):
        ref = uuid4().hex
        _, session = self.start(0, admissionToken=self.admission(jti=ref))
        sid = session["id"]
        student = self.students[0][0]
        url = f"/api/internal/sessions/{sid}"
        headers = {"X-Api-Key": AI_KEY, "X-Session-Token": session["attemptToken"]}
        status, policy = request(f"{url}?studentId={student}", extra_headers=headers)
        self.assertEqual(status, 200)
        body = {"studentId": student, "channel": "identity", "identityVerified": True,
                "identityChecks": 2, "observedAt": policy["serverTimeUtc"], "referenceId": ref}

        def send(**changes):
            return request(url + "/observed", "POST", {**body, **changes}, extra_headers=headers)[0]

        self.assertEqual(send(referenceId=uuid4().hex), 404)
        self.assertEqual(send(studentId=str(uuid4())), 404)
        self.assertEqual(send(observedAt="2100-01-01T00:00:00Z"), 400)
        self.assertEqual(send(identityChecks=0), 400)
        self.assertEqual(request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                                 {"sessionId": sid, "answers": {}}, self.students[0][1])[0], 200)
        # A comparison can finish after submission, but the source frame must predate it.
        _, finished = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        end = datetime.datetime.fromisoformat(finished["endTime"])
        self.assertEqual(send(observedAt=(end + datetime.timedelta(microseconds=1)).isoformat().replace("+00:00", "Z")), 404)
        self.assertEqual(send(), 204)
        self.assertEqual(send(), 204)
        self.assertEqual(send(identityChecks=1, observedAt=policy["startTime"]), 204)
        _, view = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertEqual(view["identityChecksCount"], 2)
        self.assertEqual(datetime.datetime.fromisoformat(view["lastIdentityVerifiedAt"]),
                         datetime.datetime.fromisoformat(policy["serverTimeUtc"]))
        self.assertIsNone(view.get("lastAnalysisAt"))

    def test_students_cannot_read_raw_observations_and_identity_coverage_updates(self):
        headers = {'X-Api-Key': AI_KEY}
        _, session = self.start(0)
        sid, student_id, tok = session["id"], self.students[0][0], self.students[0][1]
        evt_id = str(uuid4())
        st, obs = request("/api/Violations", "POST", {
            "examSessionId": sid, "eventId": evt_id,
            "violationType": "cell_phone", "confidence": 0.9, "relativeTimestampSeconds": 1
        }, extra_headers=headers)
        self.assertEqual(st, 201, obs)
        for path in [
            f"/api/Violations/by-session/{sid}",
            f"/api/Violations/{obs['id']}",
            "/api/Violations/unreviewed",
            f"/api/Violations/evidence/{evt_id}",
        ]:
            self.assertEqual(request(path, token=tok)[0], 403, path)
        self.assertEqual(request(f"/api/Violations/by-session/{sid}", token=self.teacher)[0], 200)
        self.assertEqual(request(f"/api/Violations/{obs['id']}", token=self.teacher)[0], 200)
        self.assertEqual(request(f"/api/Violations/unreviewed?examId={self.exam['id']}", token=self.teacher)[0], 200)
        st, _ = request(f"/api/internal/sessions/{sid}/observed", "POST", {
            "studentId": student_id, "channel": "camera", "identityVerified": True, "identityChecks": 2
        }, extra_headers=headers)
        self.assertEqual(st, 204)
        _, dto = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertIsNotNone(dto["lastIdentityVerifiedAt"])
        self.assertEqual(dto["identityChecksCount"], 2)
        _, live = request(f"/api/Exams/{self.exam['id']}/live-attempts", token=self.teacher)
        row = next(r for r in live if r["id"] == sid)
        self.assertIsNotNone(row["lastIdentityVerifiedAt"])
        self.assertEqual(row["identityChecksCount"], 2)

    def test_submission_boundary_analysis_drain_and_receipts_stay_bounded(self):
        # 1. Normal submission: bounded drain for pre-submission captures and monotonic receipts.
        _, session = self.start(0)
        sid = session["id"]
        student = self.students[0][0]
        url = f"/api/internal/sessions/{sid}"
        headers = {"X-Api-Key": AI_KEY, "X-Session-Token": session["attemptToken"]}
        status, policy = request(f"{url}?studentId={student}", extra_headers=headers)
        self.assertEqual(status, 200, policy)

        self.assertEqual(
            request(f"/api/Exams/{self.exam['id']}/submit", "POST",
                    {"sessionId": sid, "answers": {}}, self.students[0][1])[0],
            200,
        )
        _, finished = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        end_dt = datetime.datetime.fromisoformat(finished["endTime"])

        # Without captureSeconds, finished sessions remain 404.
        self.assertEqual(request(f"{url}?studentId={student}", extra_headers=headers)[0], 404)
        # Within grace and captureSeconds <= attempt duration, drain succeeds with serverTimeUtc == endTime.
        status, drain = request(f"{url}?studentId={student}&captureSeconds=0", extra_headers=headers)
        self.assertEqual(status, 200, drain)
        self.assertEqual(datetime.datetime.fromisoformat(drain["serverTimeUtc"]), end_dt)
        # Captures past EndTime or wrong session token are rejected.
        self.assertEqual(request(f"{url}?studentId={student}&captureSeconds=60", extra_headers=headers)[0], 404)
        self.assertEqual(
            request(f"{url}?studentId={student}&captureSeconds=0",
                    extra_headers={"X-Api-Key": AI_KEY, "X-Session-Token": "invalid"})[0],
            403,
        )

        # Delayed camera/audio receipts with observedAt <= EndTime succeed monotonically; invalid/omitted fail.
        for channel, field in (("camera", "lastAnalysisAt"), ("audio", "lastAudioAt")):
            for obs_at in (policy["serverTimeUtc"], drain["serverTimeUtc"], policy["startTime"]):
                st, _ = request(url + "/observed", "POST",
                                {"studentId": student, "channel": channel, "observedAt": obs_at},
                                extra_headers=headers)
                self.assertEqual(st, 204, (channel, obs_at))
            after_end = (end_dt + datetime.timedelta(microseconds=1)).isoformat().replace("+00:00", "Z")
            self.assertEqual(
                request(url + "/observed", "POST",
                        {"studentId": student, "channel": channel, "observedAt": after_end},
                        extra_headers=headers)[0],
                404,
            )
            self.assertEqual(
                request(url + "/observed", "POST",
                        {"studentId": student, "channel": channel, "observedAt": "2100-01-01T00:00:00Z"},
                        extra_headers=headers)[0],
                400,
            )
            self.assertEqual(
                request(url + "/observed", "POST",
                        {"studentId": student, "channel": channel},
                        extra_headers=headers)[0],
                404,
            )
        _, view = request(f"/api/ExamSessions/{sid}", token=self.teacher)
        self.assertEqual(datetime.datetime.fromisoformat(view["lastAnalysisAt"]), end_dt)
        self.assertEqual(datetime.datetime.fromisoformat(view["lastAudioAt"]), end_dt)

        # Once the grace window has elapsed, drain closes completely.
        self.execute_fixture_sql(
            f'''UPDATE "Sessions" SET "StartTime"=NOW()-INTERVAL '20 seconds', "EndTime"=NOW()-INTERVAL '15 seconds' WHERE "Id"={int(sid)}'''
        )
        self.assertEqual(request(f"{url}?studentId={student}&captureSeconds=0", extra_headers=headers)[0], 404)

        # 2. Proctor termination immediately disables drain, while pre-termination receipts still land.
        _, term = self.start(1)
        term_id = term["id"]
        student1 = self.students[1][0]
        term_url = f"/api/internal/sessions/{term_id}"
        term_headers = {"X-Api-Key": AI_KEY, "X-Session-Token": term["attemptToken"]}
        status, term_policy = request(f"{term_url}?studentId={student1}", extra_headers=term_headers)
        self.assertEqual(status, 200, term_policy)
        self.assertEqual(request(f"/api/ExamSessions/{term_id}/terminate", "POST", token=self.teacher)[0], 200)
        self.assertEqual(request(f"{term_url}?studentId={student1}&captureSeconds=0", extra_headers=term_headers)[0], 404)
        for channel in ("camera", "audio"):
            self.assertEqual(
                request(term_url + "/observed", "POST",
                        {"studentId": student1, "channel": channel, "observedAt": term_policy["serverTimeUtc"]},
                        extra_headers=term_headers)[0],
                204,
            )
            self.assertEqual(
                request(term_url + "/observed", "POST",
                        {"studentId": student1, "channel": channel},
                        extra_headers=term_headers)[0],
                404,
            )

        # 3. Just-expired deadline before submit: bounded drain within 10s, closed after 15s.
        self.execute_fixture_sql(f'''UPDATE "Exams" SET "MaxAttempts"=3 WHERE "Id"={int(self.exam['id'])}''')
        _, exp = self.start(0)
        exp_id = exp["id"]
        exp_url = f"/api/internal/sessions/{exp_id}"
        exp_headers = {"X-Api-Key": AI_KEY, "X-Session-Token": exp["attemptToken"]}
        self.execute_fixture_sql(
            f'''UPDATE "Sessions" SET "StartTime"=NOW()-INTERVAL '30 seconds', "DeadlineUtc"=NOW()-INTERVAL '2 seconds' WHERE "Id"={int(exp_id)}'''
        )
        _, exp_view = request(f"/api/ExamSessions/{exp_id}", token=self.teacher)
        deadline_dt = datetime.datetime.fromisoformat(exp_view["deadlineUtc"])
        self.assertEqual(request(f"{exp_url}?studentId={student}", extra_headers=exp_headers)[0], 404)
        status, exp_drain = request(f"{exp_url}?studentId={student}&captureSeconds=0", extra_headers=exp_headers)
        self.assertEqual(status, 200, exp_drain)
        self.assertEqual(datetime.datetime.fromisoformat(exp_drain["serverTimeUtc"]), deadline_dt)
        self.assertEqual(request(f"{exp_url}?studentId={student}&captureSeconds=60", extra_headers=exp_headers)[0], 404)
        self.execute_fixture_sql(
            f'''UPDATE "Sessions" SET "IsFinished"=FALSE, "EndTime"=NULL, "Status"='InProgress', "DeadlineUtc"=NOW()-INTERVAL '15 seconds' WHERE "Id"={int(exp_id)}'''
        )
        self.assertEqual(request(f"{exp_url}?studentId={student}&captureSeconds=0", extra_headers=exp_headers)[0], 404)

if __name__ == "__main__":
    unittest.main(verbosity=2)
