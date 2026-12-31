"""Real-time, two-camera replay for disposable Docker contracts only."""

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
from http.client import HTTPConnection
import json
import math
import os
import subprocess
import sys
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

import contract_client as core
from exam_fixture import ExamFixture
from replay_diagnostics import checked, log, resources
from replay_media import Replay
from replay_report import check_replay, verify
from test_ai_http_contract import AI, call, file_body

STREAMS = ("camera", "desk", "screen")


def p95(samples):
    return round(sorted(samples)[math.ceil(0.95 * len(samples)) - 1], 1) if samples else None


def monitor(stop, start, names, profile=None):
    samples = []
    while not stop.is_set():
        stats = subprocess.check_output(
            ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}} {{.CPUPerc}}", *names],
            timeout=20,
            text=True,
        ).splitlines()
        health = checked(call("/health/ready"))
        log(
            "sample",
            second=round(time.monotonic() - start),
            containers=stats,
            delivery=health["delivery"],
            degraded=health["degraded"],
            **resources(),
        )
        if profile:
            samples.append(server_sample(names))
        stop.wait(6 if profile else 13)
    return samples


class Student:
    def __init__(self, i, token, session, media, stack):
        self.i, self.token, self.session, self.media = i, token, session, media
        self.sid = session["id"]
        self.frames = []
        self.next_tick = session.get("initialCameraDelaySeconds", 0)
        self.timings = defaultdict(list)
        self.errors = Counter()
        self.hashes = {}
        self.connections = {}
        self.last = defaultdict(float)
        endpoint = urlsplit(AI)
        for channel in ("frame", "audio"):
            conn = HTTPConnection(endpoint.hostname, endpoint.port, timeout=30)
            stack.callback(conn.close)
            self.connections[channel] = conn

    def analyze(self, channel, tick):
        camera = channel == "frame"
        content = self.media.frame(self.i, tick) if camera else self.media.pcm(self.i, tick)
        body, mime = file_body(content, "camera.jpg" if camera else "audio.pcm")
        start = time.monotonic()
        conn = self.connections[channel]
        if start - self.last[channel] >= 4:
            conn.close()
        conn.request(
            "POST",
            f"/analyze/{channel}?session_id={self.sid}&relative_ts={tick}",
            body,
            {
                "Content-Type": mime,
                "Authorization": "Bearer " + self.token,
                "X-Session-Token": self.session["attemptToken"],
            },
        )
        with conn.getresponse() as response:
            data = response.read()
            self.last[channel] = time.monotonic()
            if response.status != 200:
                self.errors[f"{channel}-{response.status}"] += 1
                if camera:
                    self.next_tick = tick + 2
                return
        result = json.loads(data)
        assert result["status"] == "processed", result
        self.timings[channel].append(1000 * (time.monotonic() - start))
        if camera:
            self.frames.append(tick)
            self.next_tick = tick + result["next_frame_interval_seconds"]
        else:
            assert result["window_end"] == tick + 5

    def save(self, revision):
        start = time.monotonic()
        result = checked(
            core.request(
                f"/api/ExamSessions/{self.sid}/answers",
                "PUT",
                self.answers,
                self.token,
                extra_headers={"X-Answer-Revision": str(revision)},
            )
        )
        assert result["savedAnswers"] == self.answers and result["answerRevision"] == revision
        self.timings["save"].append(1000 * (time.monotonic() - start))

    def upload(self, stream, minute):
        start = time.monotonic()
        data = self.media.clip(self.i, minute, stream)
        digest = hashlib.sha256(data).hexdigest()
        result = checked(core.upload_video(self.sid, minute + 1, self.token, stream, data, 60, minute * 60))
        assert result["sha256"].lower() == digest
        self.hashes[stream, minute] = digest
        self.timings["upload"].append(1000 * (time.monotonic() - start))

    def submit(self, exam, minutes):
        result = checked(
            core.request(
                f"/api/Exams/{exam}/submit",
                "POST",
                {"sessionId": self.sid, "answers": self.answers, "answerRevision": minutes * 6},
                self.token,
            )
        )
        assert result["score"] == (100 if self.i % 2 == 0 else 0)


def live_summary(students, seconds):
    counts = [len(s.frames) for s in students]
    gaps = [max(b - a for a, b in zip([0] + s.frames, s.frames + [seconds])) for s in students]
    timings = {
        key: [t for s in students for t in s.timings[key]] for key in ("frame", "audio", "save", "upload")
    }
    errors = sum((s.errors for s in students), Counter())
    log(
        "coverage",
        seconds=seconds,
        frames=sum(counts),
        minimum=min(counts),
        maximum=max(counts),
        longestGap=max(gaps),
        latestFirstFrame=max((s.frames[0] for s in students if s.frames), default=None),
        noFrames=counts.count(0),
        fairness=round(sum(counts) ** 2 / max(1, len(counts) * sum(c * c for c in counts)), 5),
        successful={k: len(v) for k, v in timings.items()},
        p95ms={k: p95(v) for k, v in timings.items()},
        errors=errors,
    )


def server_sample(names):
    # Read Linux cgroup counters. The runner creates new containers for each profile.
    # Count inbound bytes only so responses are not counted twice on the same host.
    sample = {}
    for role, container in zip(("ai", "api", "db"), names):
        data = subprocess.check_output(["docker", "exec", container, "cat", "/sys/fs/cgroup/cpu.stat",
                                       "/sys/fs/cgroup/memory.stat", "/proc/net/dev"], text=True, timeout=10)
        counters = {row.split()[0]: int(row.split()[1]) for row in data.splitlines() if len(row.split()) == 2}
        rx = sum(int(row.split()[1]) for row in data.splitlines() if row.strip().startswith("eth"))
        sample[role] = (counters["usage_usec"], counters["anon"], rx)
    return sample


def run(minutes, profile=None):
    if not core.is_disposable_ai_contract_env() or not 1 <= minutes <= 15 or not __debug__:
        raise RuntimeError("Use the disposable classroom runner with assertions enabled")
    count = int(os.environ["EXAMGUARDIAN_TEST_STUDENTS"])
    names = [os.environ["EXAMGUARDIAN_TEST_" + key + "_CONTAINER"] for key in ("AI", "API", "DB")]
    if profile not in (None, "Light", "Standard", "Verified"):
        raise ValueError("Unknown replay profile")
    media = Replay() if profile != "Light" else None
    log(
        "prepared", profile=profile, sizeMiB=round(sum(map(len, media.clips.values())) / 1048576, 1) if media else 0
    )
    ExamFixture.setUpClass()
    fixture = ExamFixture()
    fixture.student_count = count
    fixture.question_count = int(os.environ["EXAMGUARDIAN_TEST_QUESTIONS"])
    fixture.require_desk_camera = True
    fixture.setUp()
    keys = [uuid4().hex for _ in range(count)]
    if profile:
        from test_proctoring_contract import exam_body, login_session
        body = exam_body(profile)
        body["questions"] *= fixture.question_count
        status, fixture.exam = core.request("/api/Exams", "POST", body, fixture.teacher)
        assert status == 201, fixture.exam
    if profile in (None, "Verified"):
        media.install_references(keys)
    streams = {"Light": (), "Standard": ("camera",), "Verified": ("camera", "screen")}.get(profile, STREAMS)
    channels = {"Light": (), "Standard": ("frame",)}.get(profile, ("frame", "audio"))
    if profile:
        initial = server_sample(names)
        wall = time.monotonic()

    def start(i):
        if profile:
            token = fixture.admission(i, jti=keys[i], sid=login_session(fixture.students[i][1]),
                                      policy_version=1) if profile == "Verified" else ""
            return checked(fixture.start(i, admissionToken=token, proctoringVersion=1, expectedPolicyVersion=1,
                                         supportsAnswerRevisions=True, supportsRecordingOptions=True))
        return checked(
            fixture.start(
                i,
                deskCameraReady=True,
                supportsAnswerRevisions=True,
                admissionToken=fixture.admission(i, jti=keys[i]),
            )
        )

    with ExitStack() as stack:
        pool = stack.enter_context(ThreadPoolExecutor(6 * count + 4))
        attempts = list(pool.map(start, range(count)))
        students = [
            Student(i, fixture.students[i][1], attempt, media, stack) for i, attempt in enumerate(attempts)
        ]
        for s in students:
            s.answers = {str(q["id"]): s.i % 2 for q in fixture.exam["questions"]}
        stop = threading.Event()
        begin = time.monotonic()
        stats = pool.submit(monitor, stop, begin, names, profile)
        stack.callback(stop.set)
        log("started", students=count, minutes=minutes, delayed=sum(s.next_tick for s in students))
        tasks, pending = set(), {}
        for tick in range(minutes * 60):
            for s in students:
                time.sleep(max(0, begin + tick + s.i / count - time.monotonic()))
                for channel in channels:
                    key = (s.i, channel)
                    if key in pending and pending[key].done():
                        pending.pop(key).result()
                    if (channel == "frame" and tick < s.next_tick) or (channel == "audio" and tick % 5 != 4):
                        continue
                    if key in pending:
                        s.errors[channel + "-busy"] += 1
                    else:
                        pending[key] = pool.submit(
                            s.analyze, channel, tick if channel == "frame" else tick - 4
                        )
                if tick % 10 == 0:
                    tasks.add(pool.submit(s.save, tick // 10 + 1))
                if tick and tick % 60 == 0:
                    for stream in streams:
                        tasks.add(pool.submit(s.upload, stream, tick // 60 - 1))
            for job in list(tasks):
                if job.done():
                    job.result()
                    tasks.remove(job)
            if tick % 60 == 59:
                live_summary(students, tick + 1)
        # Close the attempt on the recording clock. Waiting for the final frame
        # result here would create a real gap between the last clip and submission.
        time.sleep(max(0, begin + minutes * 60 - time.monotonic()))
        list(pool.map(lambda s: s.submit(fixture.exam["id"], minutes), students))
        log("submission", elapsed=round(time.monotonic() - begin, 3))
        for job in [*tasks, *pending.values()]:
            job.result()
        live_summary(students, 60 * minutes)
        jobs = [pool.submit(s.upload, stream, minutes - 1) for s in students for stream in streams]
        for job in jobs:
            job.result()
        log("submitted", **resources())
        if profile:
            def finish(s):
                if streams:
                    result = checked(core.request(f"/api/video/{s.sid}/finalize", "POST",
                                                  {stream: minutes for stream in streams}, s.token))
                    assert result["status"] == "Delivered", result
                detail = checked(core.request(f"/api/ExamSessions/{s.sid}", token=fixture.teacher))
                assert detail["evidenceStatus"] == ("Delivered" if streams else "NotRequired")
                assert detail["isFinished"] and detail["savedAnswers"] == s.answers
                if profile != "Verified":
                    assert not detail["identityChecksCount"] and not detail["lastAudioAt"]
                return detail["identityChecksCount"]
            checks = list(pool.map(finish, students))
            stop.set()
            samples = stats.result()
            final = server_sample(names)
            elapsed = time.monotonic() - wall
            log("profile", name=profile, finished=len(checks), seconds=round(elapsed, 2),
                matches=sum(checks), meanCores={k: round((v[0] - initial[k][0]) / 1e6 / elapsed, 3)
                                                for k, v in final.items()},
                peakAnonMiB=round(max(sum(c[1] for c in sample.values())
                                      for sample in [initial, *samples, final]) / 1048576, 1),
                incomingMiB=round(sum(v[2] - initial[k][2] for k, v in final.items()) / 1048576, 1),
                clipMiB=round(sum(len(media.clip(s.i, minute, stream)) for s in students
                                  for stream, minute in s.hashes) / 1048576, 1))
            return
        quality, scores, identity = verify(students, minutes, fixture.teacher, pool)
        stop.set()
        stats.result()
        check_replay(students, minutes, quality, scores, identity)


if __name__ == "__main__":
    run(int(sys.argv[1]), (sys.argv[2] or None) if len(sys.argv) > 2 else None)
