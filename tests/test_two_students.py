"""Run with run-core-contracts.ps1 -Students 5 -ChunkSeconds 30."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import base64
import hashlib
from http.client import HTTPConnection
import os
import math
import json
import threading
import subprocess
import time
import unittest
from uuid import uuid4
from urllib.parse import urlsplit

from exam_fixture import ExamFixture
import contract_client as core
from test_ai_http_contract import AI, call, file_body


def media(source, *options):
    return subprocess.check_output([
        "docker", "exec", os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"],
        "ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", source, *options, "pipe:1"
    ], timeout=30)


def transition_frames(frames):
    # Generate fixed test inputs once, outside the timed interval.
    script = """
import base64, cv2, numpy as np, sys
from pathlib import Path
import matplotlib
sample = Path(matplotlib.get_data_path()) / 'sample_data' / 'grace_hopper.jpg'
portrait = cv2.imread(str(sample))
if portrait is None:
    raise RuntimeError('Matplotlib portrait sample unavailable')
crop = portrait[:360, 76:436]
for line in sys.stdin.buffer:
    background = cv2.imdecode(np.frombuffer(base64.b64decode(line), np.uint8), cv2.IMREAD_COLOR)
    for left in (96, 184):
        image = background.copy()
        image[:, left:left+360] = crop
        print(base64.b64encode(cv2.imencode('.jpg', image)[1]).decode())
    for code in (0, 1):
        print(base64.b64encode(cv2.imencode('.jpg', cv2.flip(background, code))[1]).decode())
"""
    output = run_image_script(script, frames)
    if len(output) != 4 * len(frames):
        raise ValueError("Incomplete camera sequence")
    return [tuple(base64.b64decode(line) for line in output[i:i+4])
            for i in range(0, len(output), 4)]


def run_image_script(script, frames):
    output = subprocess.check_output([
        "docker", "exec", "-i", os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"],
        "python", "-c", script
    ], input=b"".join(base64.b64encode(frame) + b"\n" for frame in frames), timeout=30)
    return output.splitlines()


def expected_images(frames):
    # Use the service's JPEG codec, without requiring OpenCV on the test host.
    script = """
import base64, cv2, hashlib, json, numpy as np, sys
for line in sys.stdin.buffer:
    image = cv2.imdecode(np.frombuffer(base64.b64decode(line), np.uint8), cv2.IMREAD_COLOR)
    assert image.shape[:2] == (360, 640)
    small = cv2.resize(image, (480, 270), interpolation=cv2.INTER_LINEAR)
    preview = cv2.imencode('.jpg', small, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]
    evidence = cv2.imencode('.jpg', image)[1]
    print(json.dumps([hashlib.sha256(data).hexdigest() for data in (preview, evidence)]))
"""
    return [json.loads(line) for line in run_image_script(script, frames)]


def process_memory(container):
    # Report the model process separately from the container's filesystem cache.
    status = subprocess.check_output(["docker", "exec", container, "cat", "/proc/1/status"],
                                     text=True, timeout=10)
    fields = {line.split(":")[0]: int(line.split()[1]) for line in status.splitlines()
              if line.startswith(("VmRSS:", "RssAnon:", "RssFile:", "Threads:"))}
    return {name: round(fields[name] / 1024, 1) for name in ("VmRSS", "RssAnon", "RssFile")} | {
        "threads": fields["Threads"]}


@unittest.skipUnless(core.is_disposable_ai_contract_env(), "Requires disposable API and AI")
class ConcurrentStudents(unittest.TestCase):
    def test_parallel_attempts(self):
        cohorts = int(os.environ.get("EXAMGUARDIAN_TEST_COHORTS", "1"))
        self.assertIn(cohorts, range(1, 11))
        self.previous = {}
        self.preview_hashes = set()
        names = [os.environ["EXAMGUARDIAN_TEST_" + service + "_CONTAINER"]
                 for service in ("AI", "API", "DB")]
        def instances():
            return subprocess.check_output(["docker", "inspect", "--format",
                "{{.Id}} {{.State.StartedAt}} {{.RestartCount}}", *names], timeout=15)
        initial = instances()
        missed_ticks = []
        for index in range(cohorts):
            print("cohort", index + 1, "of", cohorts, flush=True)
            with ExitStack() as resources:
                resources.callback(core.CAPABILITIES.clear)
                missed_ticks.append(self.run_cohort(index, cohorts, resources))
            self.assertEqual(instances(), initial, "A service restarted during the test")
        if cohorts > 1:
            for sid, (preview_hash, video_hashes, evidence_url, evidence_hash) in self.previous.items():
                status, preview = core.request(f"/api/ExamSessions/{sid}/preview", token=ExamFixture.teacher)
                self.assertEqual(status, 200)
                self.assertEqual(hashlib.sha256(preview).digest(), preview_hash)
                status, evidence = core.request(evidence_url, token=ExamFixture.teacher)
                self.assertEqual(status, 200)
                self.assertEqual(hashlib.sha256(evidence).hexdigest(), evidence_hash)
                for stream, expected in video_hashes.items():
                    status, chunks = core.request(f"/api/video/{sid}/chunks?stream={stream}", token=ExamFixture.teacher)
                    self.assertEqual(status, 200)
                    self.assertEqual([c["chunkIndex"] for c in chunks], [1, 2])
                    for chunk, digest in zip(chunks, expected):
                        status, data = core.request(chunk["url"])
                        self.assertEqual(status, 200)
                        self.assertEqual(hashlib.sha256(data).digest(), digest)
            self.assertEqual(instances(), initial)
            print("reverified attempts", len(self.previous), flush=True)

        # Capacity counters are cumulative across groups. Check missed ticks
        # after verifying the earlier recordings.
        self.assertEqual(missed_ticks, [0] * cohorts, "Camera cadence exceeded available capacity")
        final_health = call("/health/ready")[1]
        self.assertFalse(final_health.get("detector_fallback", False), "Detector process failed")
        capacity = final_health["capacity"]
        for channel in ("analysis", "audio"):
            self.assertEqual(capacity[channel]["rejected"], 0, channel)

    def run_cohort(self, index, cohorts, resources):
        ExamFixture.setUpClass()
        fixture = ExamFixture()
        count = int(os.environ.get("EXAMGUARDIAN_TEST_STUDENTS", "2"))
        self.assertIn(count, range(2, 51))
        interval = int(os.environ.get("EXAMGUARDIAN_TEST_FRAME_INTERVAL", "1"))
        self.assertIn(interval, range(1, 4))
        adaptive = os.environ.get("EXAMGUARDIAN_TEST_ADAPTIVE_FRAMES") == "1"
        next_tick = [0] * count
        fixture.student_count = count
        fixture.question_count = int(os.environ.get("EXAMGUARDIAN_TEST_QUESTIONS", "1"))
        self.assertIn(fixture.question_count, range(1, 501))
        fixture.require_desk_camera = os.environ.get("EXAMGUARDIAN_TEST_DESK_CAMERA") == "1"
        paper = os.environ.get("EXAMGUARDIAN_TEST_PAPER_ACTIVITY") == "1"
        if paper:
            self.assertTrue(fixture.require_desk_camera and count == 2 and fixture.question_count >= 3)
        fixture.setUp()
        streams = ("camera", "screen", "desk") if fixture.require_desk_camera else ("camera", "screen")
        delayed_stream = streams[-1]
        tokens = [student[1] for student in fixture.students]
        if paper:
            for token in tokens:
                status, exams = core.request("/api/Exams", token=token)
                self.assertEqual(status, 200)
                selected = next(exam for exam in exams if exam["id"] == fixture.exam["id"])
                self.assertIn(selected["deskCheckHands"], (1, 2))
        phase = index / cohorts
        frames = [media(f"testsrc2=size=640x360:rate=1, hue=h={(i+phase)*360/count}",
                        "-frames:v", "1", "-f", "mjpeg") for i in range(count)]
        expected = expected_images(frames)
        self.assertEqual(len(expected), count)
        transitions = os.environ.get("EXAMGUARDIAN_TEST_FACE_TRANSITIONS") == "1"
        if transitions:
            self.assertEqual(interval, 1)
            sequences = transition_frames(frames)
            final = expected_images([seq[1] for seq in sequences])
        else:
            final = expected
        duration = int(os.environ.get("EXAMGUARDIAN_TEST_CHUNK_SECONDS", "15"))
        if paper:
            self.assertGreaterEqual(duration, 9)
        clips = {}
        clips_per_student = 2 * len(streams)

        def make_clips(i):
            for stream_index, stream in enumerate(streams):
                for n in (1, 2):
                    clip_index = i * clips_per_student + 2 * stream_index + n - 1
                    hue = 360 * (clip_index + phase) / (clips_per_student * count)
                    source = f"testsrc2=size=320x180:rate=10:duration={duration},hue=h={hue}"
                    if stream == "desk":
                        # A blank sheet should trigger neither a phone nor a missing-face alert.
                        x = 100 + (2 * i + n) * 6 + index * 2
                        source = (f"color=c=gray:s=1280x720:r=10:d={duration},"
                                  f"drawbox=x={x}:y=60:w=450:h=600:color=white:t=fill")
                        if paper:
                            # Three dark strokes appear at a different time in each attempt.
                            second = 4 + i * 2
                            for y in (180, 210, 240):
                                source += (f",drawbox=x={x+65}:y={y}:w=180:h=6:color=black:"
                                           f"t=fill:enable='gte(t,{second})'")
                    clips[i, stream, n] = media(
                        source,
                        "-c:v", "libx264", "-preset", "ultrafast", "-movflags",
                        "frag_keyframe+empty_moov", "-f", "mp4")
        with ThreadPoolExecutor(max_workers=4) as encoders:
            list(encoders.map(make_clips, range(count)))
        self.assertEqual(len(set(clips.values())), 2 * len(streams) * count)
        print("MP4 bytes by stream", json.dumps({
            stream: sum(len(data) for (_, source, _), data in clips.items() if source == stream)
            for stream in streams}), flush=True)
        # Keep each student's camera and audio connections independent. Close
        # them only after the worker pool has drained, including on failure.
        endpoint = urlsplit(AI)
        connections = {}
        last_response = {}
        # Qt captures five seconds of PCM at a time. Keep the original
        # alternating one/two-second uploads as the default stress profile.
        qt_audio = os.environ.get("EXAMGUARDIAN_TEST_QT_AUDIO") == "1"
        audio_seconds = [5 if qt_audio else i % 2 + 1 for i in range(count)]
        audio_start = [0] * count
        for i in range(count):
            for channel in ("frame", "audio"):
                connection = HTTPConnection(endpoint.hostname, endpoint.port, timeout=30)
                resources.callback(connection.close)
                connections[i, channel] = connection, threading.Lock()
        pool = resources.enter_context(ThreadPoolExecutor(5 * count + 3))
        def start_attempt(i):
            return fixture.start(i, deskCameraReady=fixture.require_desk_camera, supportsAnswerRevisions=True)

        starts = list(pool.map(start_attempt, range(count)))
        self.assertEqual([s for s, _ in starts], [200] * count)
        ids = [attempt["id"] for _, attempt in starts]
        self.assertEqual(len(set(ids)), count)
        if adaptive:
            stagger = os.environ.get("INFERENCE_STAGGER_CAMERA_START", "").lower() == "true"
            next_tick = [attempt.get("initialCameraDelaySeconds", 0) for _, attempt in starts]
            self.assertEqual(next_tick, [sid % 2 if stagger else 0 for sid in ids])
            print("initial camera deferrals", sum(next_tick), flush=True)
        self.assertTrue(self.previous.keys().isdisjoint(ids))
        if self.previous:
            old = next(iter(self.previous))
            self.assertEqual(core.request(f"/api/ExamSessions/{old}/preview", token=tokens[0])[0], 404)
            self.assertEqual(core.request(f"/api/video/{old}/chunks", token=tokens[0])[0], 404)
            self.assertEqual(core.request(self.previous[old][2], token=tokens[0])[0], 403)
        questions = [str(q["id"]) for q in fixture.exam["questions"]]
        self.assertEqual(len(set(questions)), fixture.question_count)
        answers = [{q: i % 2 for q in questions} for i in range(count)]
        sql = ('SELECT min(octet_length("ExamSnapshotJson")), max(octet_length("ExamSnapshotJson")) '
               'FROM "Sessions" WHERE "Id" IN (' + ",".join(str(int(s)) for s in ids) + ')')
        sizes = subprocess.check_output(["docker", "exec", os.environ["EXAMGUARDIAN_TEST_DB_CONTAINER"],
            "psql", "-U", "tester", "-d", "examguardian_test", "-Atc", sql], text=True, timeout=10)
        print("questions", len(questions), "snapshot bytes min|max", sizes.strip(), flush=True)

        def analyze(i, channel, tick):
            if channel == "frame":
                gap = 4 + i % 8
                visible = transitions and not gap <= tick < gap + 5
                image = frames[i]
                if transitions:
                    before, after, early, late = sequences[i]
                    if visible:
                        image = before if tick < gap else after
                    elif tick != gap + 3:
                        # Only the fourth missing sample should become evidence.
                        image = early if tick < gap + 3 else late
                body, mime = file_body(image, "camera.jpg")
            else:
                body, mime = file_body(bytes(32000 * audio_seconds[i]), "audio.pcm")
            start = time.monotonic()
            try:
                connection, lock = connections[i, channel]
                with lock:
                    # Adaptive spacing can reach six seconds, beyond Uvicorn's
                    # five-second idle timeout. Retire idle sockets before sending.
                    if time.monotonic() - last_response.get((i, channel), start) >= 4:
                        connection.close()
                    connection.request("POST", f"/analyze/{channel}?session_id={ids[i]}&relative_ts={tick}",
                                       body, {"Content-Type": mime, "Authorization": "Bearer " + tokens[i],
                                              "X-Session-Token": starts[i][1]["attemptToken"]})
                    with connection.getresponse() as response:
                        status, data = response.status, response.read()
                        last_response[i, channel] = time.monotonic()
                    if channel == "audio":
                        # An unprocessed chunk breaks continuity. The next window
                        # must never include PCM from before the gap.
                        if status == 429:
                            audio_start[i] = tick + audio_seconds[i]
                        window_start = max(audio_start[i], tick + audio_seconds[i] - 10)
            except OSError as error:
                raise RuntimeError(f"{channel} request failed for student {i} at {tick}s") from error
            if status == 429:
                return (None, tick + 2) if channel == "frame" else None
            self.assertEqual(status, 200, data)
            data = json.loads(data)
            if channel == "frame":
                self.assertEqual(data["status"], "processed", (i, tick, data))
                self.assertIs(data["violation"], False, (i, tick, data))
                self.assertNotIn("has_face", data)
                self.assertNotIn("violations", data)
                spacing = data["next_frame_interval_seconds"]
                self.assertIn(spacing, (1, 2, 3, 4, 6))
            else:
                self.assertEqual(data["status"], "processed", (i, tick, data))
                self.assertEqual(data["window_end"], tick + audio_seconds[i])
                self.assertEqual(data["window_start"], window_start)
                self.assertNotIn("speech_detected", data)
                self.assertNotIn("violation", data)
            elapsed = round((time.monotonic() - start) * 1000)
            return (elapsed, tick + spacing) if channel == "frame" else elapsed

        def upload(i, stream, n):
            content = clips[i, stream, n]
            status, ack = core.upload_video(ids[i], n, tokens[i], stream, content, duration, (n-1)*duration)
            self.assertEqual(status, 200, ack)
            self.assertEqual(ack["sha256"].lower(), hashlib.sha256(content).hexdigest())

        def save(i, revision):
            status, data = core.request(f"/api/ExamSessions/{ids[i]}/answers", "PUT",
                                        answers[i], tokens[i], extra_headers={"X-Answer-Revision": str(revision)})
            self.assertEqual(status, 200, data)
            self.assertEqual(data["savedAnswers"], answers[i])
            self.assertEqual(data["answerRevision"], revision)

        stop = threading.Event()
        cooldown = int(os.environ.get("EXAMGUARDIAN_TEST_COOLDOWN", "0"))
        self.assertIn(cooldown, range(601))
        def dashboard(active):
            status, cards = core.request("/api/Exams/active-summary", token=fixture.teacher)
            self.assertEqual(status, 200, cards)
            matches = [card for card in cards if card["id"] == fixture.exam["id"]]
            self.assertEqual(len(matches), 1)
            self.assertEqual(matches[0]["activeAttempts"], active)
            self.assertEqual(matches[0]["totalAttempts"], count)

        live_path = f"/api/Exams/{fixture.exam['id']}/live-attempts"
        def participants():
            status, rows = core.request(live_path, token=fixture.teacher)
            self.assertEqual(status, 200, rows)
            self.assertCountEqual([row["id"] for row in rows], ids)
            for row in rows:
                self.assertFalse(row["isFinished"])
                self.assertIsNone(row.get("score"))
                self.assertNotIn("savedAnswers", row)

        def sample():
            names = [os.environ["EXAMGUARDIAN_TEST_" + service + "_CONTAINER"]
                     for service in ("AI", "API", "DB")]
            highest_rss = 0
            while not stop.is_set():
                stats = subprocess.check_output(["docker", "stats", "--no-stream", "--format",
                    "{{.Name}} {{.MemUsage}} {{.CPUPerc}}", *names], text=True, timeout=15)
                health = call("/health/ready")[1]
                memory = process_memory(names[0])
                highest_rss = max(highest_rss, memory["VmRSS"])
                print("sample", round(time.monotonic()-begin), stats.strip().replace("\n", " | "),
                      json.dumps(health["delivery"]), "AI process MiB", json.dumps(memory), flush=True)
                stop.wait(5)
            return highest_rss
        begin = time.monotonic()
        monitor = pool.submit(sample)
        resources.callback(stop.set)
        audio_times, saves, uploads, polls, roster_times = [], [], [], [], []
        audio_rejections = 0
        def timed(fn, timings, *args):
            start = time.monotonic()
            fn(*args)
            timings.append(round((time.monotonic()-start)*1000))
        latencies = []
        pending = {}
        last_capture = [None] * count
        max_gap = [0] * count
        busy_ticks = {}
        skipped = [0] * count
        deferred = [0] * count
        audio, jobs = set(), set()
        rejected = [0] * count
        scheduled = [0] * count
        def collect_frame(i):
            capture, task = pending.pop(i)
            elapsed, next_tick[i] = task.result()
            if elapsed is None:
                rejected[i] += 1
            else:
                previous = last_capture[i]
                max_gap[i] = max(max_gap[i], capture - previous if previous is not None else capture)
                last_capture[i] = capture
                latencies.append(elapsed)

        def collect(wait=False):
            nonlocal audio_rejections
            # Keep only outstanding futures, even during long classroom tests.
            def ready(group):
                return [job for job in group if wait or job.done()]
            for job in ready(jobs):
                job.result()
                jobs.remove(job)
            for job in ready(audio):
                elapsed = job.result()
                if elapsed is None:
                    audio_rejections += 1
                else:
                    audio_times.append(elapsed)
                audio.remove(job)
            for i in list(pending):
                if wait or pending[i][1].done():
                    collect_frame(i)
        for tick in range(2 * duration):
            time.sleep(max(0, begin + tick - time.monotonic()))
            # At classroom scale, stagger capture clocks. Like the Qt client,
            # skip a camera tick if the preceding request is still in flight.
            for i in range(count):
                if count > 10:
                    time.sleep(max(0, begin + tick + i / count - time.monotonic()))
                if i in pending and pending[i][1].done():
                    collect_frame(i)
                if adaptive and tick < next_tick[i]:
                    deferred[i] += 1
                elif (tick - i) % interval == 0:
                    scheduled[i] += 1
                    if i in pending:
                        skipped[i] += 1
                        busy_ticks[tick] = busy_ticks.get(tick, 0) + 1
                    else:
                        pending[i] = (tick, pool.submit(analyze, i, "frame", tick))
                audio_tick = tick - (audio_seconds[i] - 1) if qt_audio else tick
                if audio_tick >= 0 and audio_tick % audio_seconds[i] == 0:
                    audio.add(pool.submit(analyze, i, "audio", audio_tick))
                if tick % 10 == 0:
                    jobs.add(pool.submit(timed, save, saves, i, tick // 10 + 1))
                if tick in (0, duration):
                    for stream in streams:
                        if (tick, i, stream) != (duration, 1, delayed_stream):
                            jobs.add(pool.submit(timed, upload, uploads, i, stream, 1 + tick//duration))
                if i == 0 and tick % 8 == 0:
                    jobs.add(pool.submit(timed, participants, roster_times))
                if i == 0 and tick % 10 == 0:
                    jobs.add(pool.submit(timed, dashboard, polls, count))
            collect(wait=count <= 10)
        collect(wait=True)
        accepted = [n - s - r for n, s, r in zip(scheduled, skipped, rejected)]
        print("frames scheduled/processed/429/min per student", sum(scheduled), len(latencies),
              sum(rejected), min(accepted), flush=True)
        if adaptive:
            print("intentional deferrals total/min/max", sum(deferred), min(deferred), max(deferred), flush=True)
            self.assertEqual(sum(scheduled) + sum(deferred), 2 * duration * count)
        print("camera ticks skipped total/min/max", sum(skipped), min(skipped), max(skipped), flush=True)
        if busy_ticks:
            print("busy by capture second", json.dumps(busy_ticks), flush=True)
        for i, last in enumerate(last_capture):
            max_gap[i] = max(max_gap[i], 2 * duration - (last or 0))
        fairness = sum(accepted) ** 2 / max(1, count * sum(x * x for x in accepted))
        print("live coverage", json.dumps({
            "students": count, "seconds": 2 * duration, "scheduled": sum(scheduled),
            "processed": len(latencies), "deferred": sum(deferred), "busy": sum(skipped),
            "frame429": sum(rejected), "audio429": audio_rejections, "audioProcessed": len(audio_times),
            "audioProfile": "qt-5s" if qt_audio else "stress-1s-2s",
            "minProcessed": min(accepted), "maxProcessed": max(accepted),
            "maxGapSeconds": max(max_gap), "jainFairness": round(fairness, 4)}), flush=True)
        self.assertEqual(sum(accepted), len(latencies))
        self.assertGreater(min(accepted), 0)
        print("elapsed", round(time.monotonic()-begin, 2), flush=True)
        print("audio 429", audio_rejections, flush=True)
        print("frames >= 1000 ms", sum(t >= 1000 for t in latencies), flush=True)
        for name, values in (("frame", latencies), ("audio", audio_times), ("save", saves),
                             ("upload", uploads), ("dashboard", polls), ("participants", roster_times)):
            if not values:
                print(name, "no successful requests", flush=True)
                continue
            print(name, "ms count/min/p95/max", len(values), min(values),
                  sorted(values)[math.ceil(.95*len(values))-1], max(values), flush=True)

        upload(0, "camera", 1)
        self.assertEqual(core.upload_video(ids[0], 1, tokens[1], content=clips[1,"camera",1], duration=duration)[0], 404)
        self.assertEqual(core.upload_video(ids[0], 1, tokens[0], content=clips[1,"camera",1], duration=duration)[0], 409)
        def read(path):
            status, data = core.request(path, token=fixture.teacher)
            self.assertEqual(status, 200)
            return data

        if paper:
            print("paper exam", fixture.exam["id"], "sessions", ids, flush=True)
            for i, sid in enumerate(ids):
                change = 4 + i * 2
                events = [(change - 2, i + 1, "context"), (change - .5, i + 1, "answer"),
                          (duration + change - 2, i + 1, "context"),
                          (duration + change - .5, i + 2, "question"),
                          (duration + change - .25, i + 2, "answer")]
                rows = [dict(time=t, question=q, activity=action, state="activity",
                             aspect=1, promptTop=0, promptBottom=0, scroll=0, calibration=0)
                        for t, q, action in events]
                path = f"/api/video/{sid}/timeline"
                body = {"eventId": str(uuid4()), "rows": rows}
                self.assertEqual(core.request(path, "POST", body, tokens[1-i])[0], 403)
                self.assertEqual(core.request(path, "POST", body, tokens[i])[0], 200)
                self.assertEqual([(r["time"], r["question"], r["activity"]) for r in read(path)], events)
                self.assertEqual(core.request(path, token=tokens[i])[0], 403)
                gaze = dict(rows[0], state="tracked", x=.5, y=.5, error=.1)
                self.assertEqual(core.request(path, "POST", {"eventId": str(uuid4()), "rows": [gaze]}, tokens[i])[0], 403)

        def submit(i):
            body = {"sessionId": ids[i], "answers": answers[i], "answerRevision": math.ceil(2 * duration / 10)}
            status, result = core.request(f"/api/Exams/{fixture.exam['id']}/submit", "POST", body, tokens[i])
            self.assertEqual(status, 200, result)
            self.assertEqual(result["score"], 100 if i % 2 == 0 else 0)

        list(pool.map(submit, range(count)))
        dashboard(0)
        attempts = read(live_path)
        full = read(f"/api/ExamSessions/by-exam/{fixture.exam['id']}")
        def size(rows):
            return len(json.dumps(rows, ensure_ascii=False, separators=(",", ":")).encode())
        print("roster JSON bytes full/live", size(full), size(attempts), flush=True)
        self.assertCountEqual([row["id"] for row in attempts], ids)
        self.assertLess(size(attempts), size(full))
        for row in attempts:
            detail = next(s for s in full if s["id"] == row["id"])
            self.assertTrue(row["isFinished"])
            for key in ("examId", "studentId", "studentName", "score", "violationCount",
                        "pendingObservationCount", "confirmedObservationCount", "evidenceStatus"):
                self.assertEqual(row[key], detail[key], key)
        # Capture the counters before evidence checks, which can fail under overload.
        def report_metrics(stage, health):
            status, metrics = core.request("/api/internal/diagnostics", extra_headers={"X-Api-Key": core.AI_KEY})
            self.assertEqual(status, 200)
            print("Core metrics", stage, json.dumps(metrics), flush=True)
            print("AI capacity", stage, json.dumps(health["capacity"]), flush=True)

        report_metrics("at submission", call("/health/ready")[1])

        # Verify persistence for everyone even when live analysis has gaps.
        sessions = [read(f"/api/ExamSessions/{sid}") for sid in ids]
        for i, session in enumerate(sessions):
            self.assertEqual(session["savedAnswers"], answers[i])
        print("verified saved answers", len(questions) * count, flush=True)

        def finalize(i):
            status, data = core.request(f"/api/video/{ids[i]}/finalize", "POST",
                                        {stream: 2 for stream in streams}, tokens[i])
            self.assertEqual(status, 200, data)
            return data["status"]
        self.assertEqual(list(pool.map(finalize, range(count))), ["Delivered", "Partial"] + ["Delivered"] * (count - 2))
        upload(1, delayed_stream, 2)
        last_upload = time.monotonic()
        self.assertEqual(finalize(1), "Delivered")
        for i, sid in enumerate(ids):
            for stream in streams:
                chunks = read(f"/api/video/{sid}/chunks?stream={stream}")
                if stream in ("camera", "desk"):
                    until = last_upload + 180 if fixture.require_desk_camera else time.monotonic() + 60
                    while any(c["cameraReview"]["status"] == "pending" for c in chunks) and time.monotonic() < until:
                        time.sleep(.5)
                        chunks = read(f"/api/video/{sid}/chunks?stream={stream}")
                    for chunk in chunks:
                        review = chunk["cameraReview"]
                        self.assertEqual("motion" in review, fixture.require_desk_camera)
                        if paper and stream == "desk":
                            self.assertIn(4 + i * 2, review["motion"]["page"])
                            self.assertFalse(review["motion"].get("handMoved"))
                            self.assertEqual(review["paper"]["changes"], [{"before": 3 + i * 2, "after": 4 + i * 2}])
                        self.assertEqual(review["status"], "review" if stream == "camera" else "clear", review)
                        self.assertGreaterEqual(review["samples"], duration)
                        self.assertEqual(bool(review["intervals"]), stream == "camera")
                self.assertEqual([c["chunkIndex"] for c in chunks], [1, 2])
                for chunk in chunks:
                    status, actual = core.request(chunk["url"])
                    self.assertEqual(status, 200)
                    self.assertTrue(actual == clips[i, stream, chunk["chunkIndex"]], "Wrong clip contents")
            session = read(f"/api/ExamSessions/{sid}")
            checks = session["recordingReview"]
            self.assertEqual(checks["pending"], 0)
            self.assertEqual([(c["stream"], c["index"]) for c in checks["clips"]],
                             [("camera", 1), ("camera", 2)])
            self.assertNotIn("recordingReview", core.request(f"/api/ExamSessions/{sid}", token=tokens[i])[1])
            roster = read(f"/api/Exams/{session['examId']}/live-attempts")
            self.assertEqual(next(a for a in roster if a["id"] == sid)["recordingChecks"]["required"], 2)
            status, error = core.request(f"/api/ExamSessions/{sid}/review", "POST",
                {"verdict":"Accepted", "notes":"Recordings received",
                 "expectedVersion":session["reviewVersion"]}, fixture.teacher)
            self.assertEqual(status, 409, error)
            self.assertEqual(error["code"], "check_recording")
            status, error = core.request(f"/api/ExamSessions/{sid}/review", "POST",
                {"verdict": "Accepted", "notes": "Outdated checklist", "recordingChecked": True,
                 "recordingVersion": "stale", "expectedVersion": session["reviewVersion"]}, fixture.teacher)
            self.assertEqual(status, 409, error)
            self.assertEqual(error["code"], "recording_changed")
        print("verified clips", len(clips), "seconds after final upload",
              round(time.monotonic() - last_upload, 2), flush=True)
        preview_bytes = evidence_bytes = 0
        for i, sid in enumerate(ids):
            session = sessions[i]
            self.assertTrue(session["lastAnalysisAt"] and session["lastAudioAt"])
            preview = read(f"/api/ExamSessions/{sid}/preview")
            digest = hashlib.sha256(preview).digest()
            self.assertEqual(digest.hex(), final[i][0], "Wrong student preview")
            self.assertNotIn(digest, self.preview_hashes)
            self.preview_hashes.add(digest)
            preview_bytes += len(preview)
            for _ in range(20):
                events = read(f"/api/Violations/by-session/{sid}")
                missing = [e for e in events if e["violationType"] == "face_missing"]
                if missing and (not transitions or json.loads(missing[0]["metadata"])["episode"]["status"] == "ended"):
                    break
                time.sleep(.2)
            self.assertEqual(len(missing), 1, f"Expected one missing-face event for participant {i}, "
                             f"processed {accepted[i]} frames, received {len(missing)} events")
            if transitions:
                gap = 4 + i % 8
                self.assertEqual(missing[0]["relativeTimestampSeconds"], gap)
                self.assertEqual(json.loads(missing[0]["metadata"])["episode"], {
                    "revision": 2, "start": gap, "last_observed": gap + 4,
                    "samples": 5, "status": "ended"})
            evidence = read(missing[0]["evidenceUrl"])
            self.assertEqual(hashlib.sha256(evidence).hexdigest(), expected[i][1], "Wrong full-size evidence")
            video_hashes = {stream: [hashlib.sha256(clips[i, stream, n]).digest() for n in (1, 2)]
                            for stream in streams}
            self.previous[sid] = digest, video_hashes, missing[0]["evidenceUrl"], expected[i][1]
            evidence_bytes += len(evidence)
            self.assertEqual(core.request(missing[0]["evidenceUrl"], token=tokens[i])[0], 403)
            self.assertEqual(core.request(missing[0]["evidenceUrl"], token=tokens[(i+1) % count])[0], 403)
            self.assertEqual(core.request(f"/api/Violations/by-session/{sid}", token=tokens[i])[0], 403)
        print("preview/full-size bytes", preview_bytes, evidence_bytes, flush=True)

        for _ in range(25):
            health = call("/health/ready")[1]
            if not health["delivery"]["pending"]:
                break
            time.sleep(.2)
        self.assertEqual(health["delivery"], {"pending":0, "failed":0})
        if cooldown:
            print("cooldown starts", round(time.monotonic()-begin, 2), flush=True)
            time.sleep(cooldown)
        stop.set()
        print("highest sampled AI process RSS MiB", monitor.result(), flush=True)
        report_metrics("after review", health)
        print("AI process memory MiB after cohort", index + 1,
              json.dumps(process_memory(os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"])), flush=True)
        if adaptive:
            self.assertGreaterEqual(min(scheduled), duration, "Below one scheduled frame per two seconds")
        self.assertEqual(audio_rejections, 0, "Audio capacity exceeded")
        self.assertEqual(sum(rejected), 0, "Frame capacity exceeded")
        return sum(skipped)


if __name__ == "__main__":
    unittest.main(verbosity=2)
