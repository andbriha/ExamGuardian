"""Two offscreen test-build appClient processes, real Qt encoding and a disposable TLS server."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
import json
import os
import select
import socket
import socketserver
import subprocess
import threading
import time
import unittest
from uuid import uuid4

import contract_client as api
from exam_fixture import ExamFixture
from test_proctoring_contract import exam_body


def decode_first_frame(container, video):
    # Qt can place the MP4 index at the end. FFmpeg must be able to seek back to the frames.
    return subprocess.check_output(
        ["docker", "exec", "-i", container, "sh", "-ec",
         'clip=$(mktemp) && trap \'rm -f "$clip"\' EXIT && cat > "$clip" && '
         'ffmpeg -loglevel error -i "$clip" -frames:v 1 -f rawvideo -pix_fmt rgb24 pipe:1'],
        input=video, timeout=15)


class Link(socketserver.BaseRequestHandler):
    """Drop only this participant's encrypted traffic. Never terminate TLS."""
    def handle(self):
        if self.server.down.is_set():
            return
        try:
            with socket.create_connection(("127.0.0.1", self.server.port), timeout=3) as upstream:
                peers = {upstream: self.request, self.request: upstream}
                while not self.server.down.is_set():
                    for src in select.select(list(peers), [], [], .05)[0]:
                        data = src.recv(65536)
                        if not data or self.server.down.is_set():
                            return
                        peers[src].sendall(data)
        except OSError:
            return


@unittest.skipUnless(api.is_disposable_contract_env(), "Requires disposable contract API")
class Rehearsal(ExamFixture):
    student_count = 2

    def test_concurrent_profiles(self):
        # Fixture admissions emulate the result of a completed identity check, bound
        # to the actual Qt login. No production signing key or device is involved.
        profiles = ["Light", "Standard", "Verified"]
        port = os.environ["EXAMGUARDIAN_TEST_TLS_PORT"]
        cases = []
        with ExitStack() as stack:
            pool = stack.enter_context(ThreadPoolExecutor(len(profiles)))
            for index, profile in enumerate(profiles):
                if index >= len(self.students):
                    extra = ExamFixture()
                    extra.teacher = self.teacher
                    extra.student_count = 1
                    extra.setUp()
                    self.students.extend(extra.students)
                student, _, login, password = self.students[index]
                code, exam = api.request("/api/Exams", "POST", exam_body(profile), self.teacher)
                self.assertEqual(code, 201, exam)
                answers = {str(exam["questions"][0]["id"]): 0}
                env = dict(os.environ, EXAMGUARDIAN_TEST_MODE="profiles",
                           EXAMGUARDIAN_URL=f"https://127.0.0.1:{port}",
                           EXAMGUARDIAN_TEST_STUDENT_LOGIN=login, EXAMGUARDIAN_TEST_STUDENT_PASSWORD=password,
                           EXAMGUARDIAN_TEST_EXAM_ID=str(exam["id"]), EXAMGUARDIAN_TEST_ANSWERS=json.dumps(answers),
                           QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
                proc = stack.enter_context(subprocess.Popen([env["EXAMGUARDIAN_REHEARSAL_CLIENT"], "--rehearsal"],
                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                stack.callback(lambda p=proc: p.kill() if p.poll() is None else None)
                if profile == "Verified":
                    msg = pool.submit(proc.stdout.readline).result(timeout=30).strip()
                    self.assertTrue(msg.startswith("login "), "Expected login confirmation")
                    proc.stdin.write(self.admission(index, exam["id"], sid=msg[6:], policy_version=1) + "\n")
                    proc.stdin.flush()
                cases.append((profile, student, answers, proc))
            for _, _, _, proc in cases:
                self.assertEqual(pool.submit(proc.stdout.readline).result(timeout=30).strip(), "ready")
            for _, _, _, proc in cases:
                proc.stdin.write("edit\n")
                proc.stdin.flush()
            for profile, student, answers, proc in cases:
                output, _ = proc.communicate(timeout=45)
                self.assertEqual(proc.returncode, 0, (profile, output))
                status, rows = api.request(f"/api/ExamSessions/by-student/{student}", token=self.teacher)
                self.assertEqual(status, 200)
                attempt, = rows
                self.assertEqual(attempt["savedAnswers"], answers)
                self.assertEqual(attempt["score"], 100)
                self.assertEqual(attempt["evidenceStatus"], "NotRequired" if profile == "Light" else "Delivered")
                self.assertEqual(attempt["proctoring"]["profile"], profile)
                for stream in ("camera", "screen", "desk"):
                    status, clips = api.request(f"/api/video/{attempt['id']}/chunks?stream={stream}", token=self.teacher)
                    expected = stream == "camera" and profile != "Light" or stream == "screen" and profile == "Verified"
                    self.assertEqual(status, 200)
                    self.assertEqual(bool(clips), expected, (profile, stream))

    def test_individual_disconnect(self):
        container = os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"]
        self.assertRegex(container, r"^examguardian-contract-api-[0-9a-f]{10}$")
        binding = subprocess.check_output(["docker", "port", container, "8080/tcp"], text=True).strip()
        self.assertEqual("http://" + binding, api.URL)
        exam = self.exam["id"]
        port = int(os.environ["EXAMGUARDIAN_TEST_TLS_PORT"])
        answers = [{str(self.exam["questions"][0]["id"]): i} for i in range(2)]
        with ExitStack() as stack:
            gate = stack.enter_context(socketserver.ThreadingTCPServer(("127.0.0.1", 0), Link))
            gate.daemon_threads = True
            gate.port = port
            gate.down = threading.Event()
            threading.Thread(target=gate.serve_forever, daemon=True).start()
            stack.callback(gate.shutdown)
            pool = stack.enter_context(ThreadPoolExecutor(2))
            clients = []
            for i, (_, _, login, password) in enumerate(self.students):
                target = port if i else gate.server_address[1]
                env = dict(os.environ, EXAMGUARDIAN_TEST_TLS_PORT=str(target),
                           EXAMGUARDIAN_URL=f"https://127.0.0.1:{target}",
                           EXAMGUARDIAN_TEST_STUDENT_LOGIN=login, EXAMGUARDIAN_TEST_STUDENT_PASSWORD=password,
                           EXAMGUARDIAN_TEST_ADMISSION=self.admission(i), EXAMGUARDIAN_TEST_EXAM_ID=str(exam),
                           EXAMGUARDIAN_TEST_ANSWERS=json.dumps(answers[i]),
                           QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software")
                if i == 0:
                    env["EXAMGUARDIAN_TEST_OFFLINE"] = "1"
                proc = stack.enter_context(subprocess.Popen([env["EXAMGUARDIAN_REHEARSAL_CLIENT"], "--rehearsal"],
                    env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True))
                stack.callback(lambda p=proc: p.kill() if p.poll() is None else None)
                clients.append(proc)

            def expect(client, *events):
                seen = {pool.submit(client.stdout.readline).result(timeout=40).strip() for _ in events}
                if "Partial" in seen:
                    for student, *_ in self.students:
                        _, rows = api.request(f"/api/ExamSessions/by-student/{student}", token=self.teacher)
                        for session in rows:
                            print("Coverage", session["id"], session["startTime"], session.get("endTime"), session.get("evidenceStatus"))
                            for stream in ("camera", "screen"):
                                _, clips = api.request(f"/api/video/{session['id']}/chunks?stream={stream}", token=self.teacher)
                                print(stream, [(r["chunkIndex"], r.get("startOffsetSeconds"), r.get("durationSeconds")) for r in clips])
                self.assertEqual(seen, set(events))

            for client in clients:
                expect(client, "ready")
            gate.down.set()
            time.sleep(.25)
            for client in clients:
                client.stdin.write("edit\n")
                client.stdin.flush()
            expect(clients[0], "offline", "encoded")
            expect(clients[1], "saved", "encoded")
            # Apply once during the outage. Replay the lost receipt after a server restart.
            operation = {"operationId": str(uuid4()), "minutes": 5, "reason": "Rehearsal disconnect"}
            url = f"/api/Exams/{exam}/extend"
            receipt = api.request(url, "POST", operation, self.teacher)
            self.assertEqual(receipt[0], 200, receipt)
            self.assertEqual(receipt[1]["updatedSessions"], 2)
            subprocess.run(["docker", "restart", "-t", "0", container], check=True, timeout=40)
            for _ in range(60):
                try:
                    if api.request("/health/ready")[0] == 200:
                        break
                except OSError:
                    pass
                time.sleep(.5)
            self.assertEqual(api.request(url, "POST", operation, self.teacher), receipt)
            gate.down.clear()
            expect(clients[0], "saved", "Delivered")
            expect(clients[1], "Delivered")
            for client in clients:
                self.assertEqual(client.wait(timeout=10), 0)

        for i, (student, *_) in enumerate(self.students):
            code, rows = api.request(f"/api/ExamSessions/by-student/{student}", token=self.teacher)
            self.assertEqual(code, 200)
            self.assertEqual(len(rows), 1)
            session = rows[0]
            self.assertEqual(session["savedAnswers"], answers[i])
            self.assertTrue(session["isFinished"])
            self.assertEqual(session["score"], 100 * (1-i))
            for stream in ("camera", "screen"):
                status, clips = api.request(f"/api/video/{session['id']}/chunks?stream={stream}", token=self.teacher)
                self.assertEqual(status, 200)
                self.assertGreaterEqual(len(clips), 2)
                self.assertEqual([c["chunkIndex"] for c in clips], list(range(1, len(clips)+1)))
                status, video = api.request(clips[-1]["url"])
                self.assertEqual(status, 200)
                self.assertEqual(len(video), clips[-1]["sizeBytes"])
                result = decode_first_frame(container, video)
                self.assertEqual(len(result), 320 * 240 * 3)

    def test_offline_client_with_expired_local_timer_resumes_after_group_extension(self):
        container = os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"]
        self.assertRegex(container, r"^examguardian-contract-api-[0-9a-f]{10}$")
        port = int(os.environ["EXAMGUARDIAN_TEST_TLS_PORT"])
        start_utc = (datetime.now(timezone.utc) - timedelta(seconds=48)).isoformat()
        status, short_exam = api.request(
            "/api/Exams",
            "POST",
            {
                "title": "Short Timer Rehearsal " + uuid4().hex[:6],
                "scheduledStartTime": start_utc,
                "durationMinutes": 1,
                "lobbyMinutes": 0,
                "entryWindowMinutes": 0,
                "disconnectPolicy": "Strict",
                "recordScreen": True,
                "questions": [
                    {
                        "text": "2 + 2 = ?",
                        "points": 1,
                        "correctIndex": 0,
                        "orderIndex": 0,
                        "options": ["4", "5", "6"],
                    }
                ],
            },
            self.teacher,
        )
        self.assertEqual(status, 201, short_exam)
        exam = short_exam["id"]
        qid = str(short_exam["questions"][0]["id"])
        long_outage = os.environ.get("EXAMGUARDIAN_TEST_LONG_OUTAGE") == "1"
        offline_answers = {qid: 1}       # wrong answer during outage
        post_resume_answers = {qid: 0}   # corrected answer after local timer expires and server resumes
        student_id, _, login, password = self.students[0]

        with ExitStack() as stack:
            gate = stack.enter_context(socketserver.ThreadingTCPServer(("127.0.0.1", 0), Link))
            gate.daemon_threads = True
            gate.port = port
            gate.down = threading.Event()
            threading.Thread(target=gate.serve_forever, daemon=True).start()
            stack.callback(gate.shutdown)
            pool = stack.enter_context(ThreadPoolExecutor(1))

            target = gate.server_address[1]
            env = dict(
                os.environ,
                EXAMGUARDIAN_TEST_TLS_PORT=str(target),
                EXAMGUARDIAN_URL=f"https://127.0.0.1:{target}",
                EXAMGUARDIAN_TEST_STUDENT_LOGIN=login,
                EXAMGUARDIAN_TEST_STUDENT_PASSWORD=password,
                EXAMGUARDIAN_TEST_ADMISSION=self.admission(0, exam_id=exam),
                EXAMGUARDIAN_TEST_EXAM_ID=str(exam),
                EXAMGUARDIAN_TEST_MODE="expired_timer",
                EXAMGUARDIAN_TEST_OFFLINE="1",
                EXAMGUARDIAN_TEST_ANSWERS=json.dumps(offline_answers),
                EXAMGUARDIAN_TEST_POST_RESUME_ANSWERS=json.dumps(post_resume_answers),
                QT_QPA_PLATFORM="offscreen",
                QT_QUICK_BACKEND="software",
            )
            proc = stack.enter_context(
                subprocess.Popen(
                    [env["EXAMGUARDIAN_REHEARSAL_CLIENT"], "--rehearsal"],
                    env=env,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    text=True,
                )
            )
            stack.callback(lambda p=proc: p.kill() if p.poll() is None else None)

            def read_event(timeout=40):
                return pool.submit(proc.stdout.readline).result(timeout=timeout).strip()

            self.assertEqual(read_event(), "ready")
            gate.down.set()
            time.sleep(0.25)
            proc.stdin.write("edit\n")
            proc.stdin.flush()

            def snapshot():
                status, rows = api.request(f"/api/ExamSessions/by-student/{student_id}", token=self.teacher)
                self.assertEqual(status, 200)
                attempts = [r for r in rows if r["examId"] == exam]
                self.assertEqual(len(attempts), 1)
                self.assertFalse(attempts[0]["isFinished"])
                return attempts[0]

            initial = snapshot()
            self.assertEqual(initial["savedAnswers"], {qid: 2})

            # Wait for offline failure + first encoded pair, then extend BEFORE the 12s original deadline.
            seen = {read_event(), read_event()}
            self.assertEqual(seen, {"offline", "encoded"})
            ext_status, ext_body = api.request(
                f"/api/Exams/{exam}/extend",
                "POST",
                {"operationId": str(uuid4()), "minutes": 10 if long_outage else 5, "reason": "Offline timer expiry rehearsal"},
                self.teacher,
            )
            self.assertEqual(ext_status, 200, ext_body)
            self.assertEqual(ext_body["updatedSessions"], 1)

            # Wait until the offline client's local countdown actually reaches 0 and triggers localTimerElapsed.
            self.assertEqual(read_event(timeout=25), "local_expired")
            if long_outage:
                self.assertEqual(read_event(timeout=330), "paused")
                time.sleep(8)  # A real gap must stay visible in the examiner's evidence status.
            gate.down.clear()

            # Client must resume (not prematurely finish), save post-resume answer, and deliver complete clips.
            self.assertEqual(read_event(timeout=30), "resumed")
            self.assertEqual(read_event(timeout=30), "saved")
            restored = snapshot()
            self.assertEqual(restored["id"], initial["id"])
            self.assertGreater(restored["answerRevision"], initial["answerRevision"])
            self.assertEqual(restored["savedAnswers"], post_resume_answers)
            proc.stdin.write("submit\n")
            proc.stdin.flush()
            delivery = read_event(timeout=40)
            expected_delivery = "Partial" if long_outage else "Delivered"
            if delivery != expected_delivery:
                _, rows = api.request(f"/api/ExamSessions/by-student/{student_id}", token=self.teacher)
                for s in rows:
                    if s["examId"] == exam:
                        print("ExpiredTimerCoverage", s["id"], s["startTime"], s.get("endTime"), s.get("evidenceStatus"))
                        for stream in ("camera", "screen"):
                            _, clips = api.request(f"/api/video/{s['id']}/chunks?stream={stream}", token=self.teacher)
                            print(stream, [(r["chunkIndex"], r.get("startOffsetSeconds"), r.get("durationSeconds")) for r in clips])
            self.assertEqual(delivery, expected_delivery)
            self.assertEqual(proc.wait(timeout=10), 0)

        code, rows = api.request(f"/api/ExamSessions/by-student/{student_id}", token=self.teacher)
        self.assertEqual(code, 200, rows)
        sessions = [r for r in rows if r["examId"] == exam]
        self.assertEqual(len(sessions), 1, sessions)
        session = sessions[0]
        self.assertTrue(session["isFinished"])
        self.assertEqual(session["evidenceStatus"], expected_delivery)
        self.assertEqual(session["savedAnswers"], post_resume_answers)
        self.assertEqual(session["score"], 100)
        for stream in ("camera", "screen"):
            st, clips = api.request(f"/api/video/{session['id']}/chunks?stream={stream}", token=self.teacher)
            self.assertEqual(st, 200)
            self.assertGreaterEqual(len(clips), 2)
            self.assertEqual([c["chunkIndex"] for c in clips], list(range(1, len(clips) + 1)))
            st, video = api.request(clips[-1]["url"])
            self.assertEqual(st, 200)
            self.assertEqual(len(video), clips[-1]["sizeBytes"])
            raw = decode_first_frame(container, video)
            if long_outage:
                spans = [clip["metadata"] for clip in clips]
                gaps = [b["startOffsetSeconds"] - a["startOffsetSeconds"] - a["durationSeconds"]
                        for a, b in zip(spans, spans[1:])]
                self.assertEqual(sum(gap > 3 for gap in gaps), 1, gaps)
            self.assertEqual(len(raw), 320 * 240 * 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
