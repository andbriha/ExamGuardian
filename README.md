# ExamGuardian

ExamGuardian helps educational institutions run remote exams, check who is taking them and review whether the exam rules were followed. It brings student groups, questions, identity checks, recordings and results into one system.

Students take exams in a desktop application. Teachers prepare and review them in a web panel. The institution can host the system on its own servers and manage access to exam materials.

**10 simultaneous test participants · 600 frames analysed · 40 video clips verified byte for byte**

[See the test results](#tested-with-concurrent-exams) · [Explore the repository](#repository-map) · [Read the teacher guide](web-site/src/pages/guide/index.mdx)

## What it solves

A test score shows how many answers were correct, but says little about who completed the work or whether they received outside help. Watching a whole group over a video call also makes it difficult to follow each participant and find relevant moments afterwards.

ExamGuardian combines identity checks, checks for prohibited software, and camera and audio analysis. It keeps observations alongside recordings of the camera and screen, helping teachers understand what happened during each attempt. Saved answers and recordings can be sent again after a temporary connection loss, within the exam's time limits and recording delivery period.

## What the system consists of

The student application and teacher panel connect to shared services hosted by the institution. Each part has a clear role:

```mermaid
flowchart LR
    Student["Student application<br/>Equipment checks, questions and answers<br/>Camera, microphone and screen recording"]
    Teacher["Teacher web panel<br/>Groups and exam preparation<br/>Review and reports"]

    subgraph Institution["Institution's servers"]
        Exams["Exam management<br/>Schedules, rules and saved answers<br/>Scores and teacher decisions"]
        Analysis["AI analysis<br/>Identity checks<br/>Image and audio analysis"]
        Storage[("Data and recordings<br/>Student records and exam attempts<br/>Photos, recordings and results")]
    end

    Student <-->|"Questions, answers and recordings"| Exams
    Student -->|"Images and audio"| Analysis
    Analysis -->|"Identity check results"| Student
    Analysis -->|"Observations for review"| Exams
    Teacher <-->|"Exam setup, review and results"| Exams
    Exams <-->|"Save and retrieve"| Storage
```

AI analysis highlights moments that may need attention. Exam management keeps them with the student's attempt, and the teacher uses the panel to review the recordings and make a decision.

## An exam from start to finish

1. **Prepare the group.** The teacher adds or imports a student list, registers reference photos and provides students with their login details.
2. **Set the exam.** The teacher creates or imports supported questions, sets the schedule and decides which materials and activities are allowed.
3. **Check readiness.** Students install the application, check their camera and microphone, and complete short identity checks before starting.
4. **Complete the work.** The application saves answers and records the exam. The teacher can follow progress, while automated analysis highlights moments for review.
5. **Review and share results.** The teacher examines relevant recordings, explains their decision and prepares a group report or exports approved grades for import into Moodle.

An automated flag asks the teacher to look more closely. The teacher decides whether a rule was broken. The score for answers stays separate from that decision, and missing recordings are shown as incomplete information.

## Tested with concurrent exams

What happens if one student's screen recording arrives late while the rest of the class submits their answers? In our ten-participant test, **nine attempts showed complete recordings immediately**. The remaining attempt stayed marked as incomplete until the missing clip arrived. All 40 camera and screen clips matched the originals byte for byte after download.

The same automated test checks each participant's saved answers, score, camera preview and AI observation. It also checks that one student cannot read another student's evidence or overwrite a recording with different content.

| Concurrent participants | Camera frames | Audio packets | Verified MP4 clips | Recording delivery after retry |
|---:|---:|---:|---:|---:|
| 2 | 60 | 45 | 8 | 2 of 2 complete |
| 5 | 300 | 240 | 20 | 5 of 5 complete |
| 10 | 600 | 450 | 40 | 10 of 10 complete |

**597 of 600 frame requests finished in under one second** in the latest ten-participant run. The 95th percentile was 829 ms. The highest sampled AI container memory usage was 1.37 GiB, up from 1.21 GiB in the previous run with the same thread settings.

These short tests ran against the real API, PostgreSQL and AI services using simulated HTTP clients, synthetic video patterns and silent audio. The two-participant run lasted 30 seconds and the larger runs lasted one minute each. Live identity checks, speech recognition accuracy, desktop capture and full-length classroom capacity still need field testing.

### Repeat the test

With Docker Desktop, PowerShell 7, Python, the local Inference image and cached model weights available, run this from the repository root.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 10 -ChunkSeconds 30
```

The runner creates a temporary database and recording storage. See the [test implementation](tests/test_two_students.py) for the assertions and the [resource sampler](scripts/sample_resources.py) for Docker memory and CPU measurements.

Add `-Questions 100` to exercise a longer exam. The runner accepts 1–500 questions, reports the stored exam snapshot size and checks every saved answer and final score.

In a separate one-minute run with **5 participants × 100 questions**, all 500 answers and 20 MP4 clips matched after retrieval. The 95th percentile was 419 ms for frame analysis, 154 ms for audio, 216 ms for saving answers and 354 ms for the 19 initial uploads. The delayed clip was verified separately.

With `-Students 5 -Questions 500 -ChunkSeconds 30`, the test verified **2,500 answers and 20 MP4 clips**. In a separate PostgreSQL trace of 101 sequential analysis checks for one attempt, Core loaded the 500-question snapshot once and checked the live session 101 times. The cache holds only the analysis rules for up to 512 attempts per API process for up to ten minutes.

### Camera transitions and evidence

Use `-FaceTransitions` to test what happens when a face disappears and returns. The runner uses the Matplotlib portrait sample bundled with the Inference image, a distinct background per participant and a staggered five-second absence. It sends one camera frame per second.

The test checks that each session produces one missing-face episode, that the event starts at the first missing sample and that it closes when the face returns. The third missing frame differs from its neighbours. Its full-resolution JPEG must match the stored evidence, while the latest preview must show the returning face. A missing-face observation requires human review.

**Two consecutive groups of 15** processed all 900 camera frames and 690 audio requests without a service restart. Frame p95 was 389 ms and 231 ms respectively. After the second group, the test downloaded and verified the 30 previews, 30 evidence images and 120 MP4 clips again. It also checked that a new participant could not retrieve an earlier participant's evidence.

The load client reuses separate camera and audio connections per participant. Two earlier runs that opened a connection for each request hit Windows TCP connection timeouts. The passing run used 30 seconds of traffic per group and one portrait across all backgrounds. It tests event timing and recording isolation. Recognition accuracy across people and full-exam capacity remain unmeasured.

```powershell
$env:INFERENCE_CPU_THREADS = '4'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -FaceTransitions -Students 15 -Cohorts 2 -Questions 100 -ChunkSeconds 15 -QueueLimit 16
```

### Classroom load and camera coverage

For 11–30 simulated participants, the runner staggers capture times across each second. Like the Qt client, it skips a camera tick when the previous frame is still in flight. It reports those skips separately from HTTP 429 responses and fails the coverage check on either. Runs with up to ten clients retain the original synchronized batches.

These baseline trials preceded the dedicated frame worker. Each used 100 questions per participant, 30 seconds of capture and two PyTorch threads. The frame interval controls the synthetic load only. The desktop client still requests one frame per second.

| Participants | Camera interval | Queue limit | Frames processed / scheduled | Frame p95 | MP4 clips verified |
|---:|---:|---:|---:|---:|---:|
| 20 | 1 s | 32 | 380 / 600 | 1,639 ms | 80 |
| 20 | 2 s | 16 | 300 / 300 | 157 and 211 ms in two runs | 80 per run |
| 30 | 1 s | 16 | 395 / 900 | 1,679 ms | 120 |
| 30 | 3 s | 16 | 300 / 300 | 486 ms | 120 |

At 20 participants and one frame per second, the default queue returned HTTP 429. Increasing the limit to 32 eliminated those responses but still left 220 camera ticks unsent. At 30 participants with the default settings, the server rejected 131 frames and clients skipped 374 ticks. All 3,000 answers and 120 video clips passed verification in that run. The slower schedules sample fewer moments, so these results do not establish equivalent detection quality or full-rate classroom capacity.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 20 -Questions 100 -FrameInterval 2
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 30 -Questions 100 -FrameInterval 3
```

#### Full-rate camera processing

The inference service now warms up and runs object detection on the same worker. Facial landmark detection runs alongside it on the same decoded image. This keeps CPU thread settings consistent and avoids loading another copy of the object detector.

These CPU-only runs used four PyTorch threads, a queue limit of 16 and one frame per second per participant for 30 seconds.

| Participants and implementation | Frames processed / scheduled | HTTP 429 | Skipped ticks | Frame p95 | MP4 clips verified |
|---|---:|---:|---:|---:|---:|
| 20, original | 354 / 600 | 37 | 209 | 1,590 ms | 80 |
| 20, dedicated worker with parallel landmarks | 547 / 600 | 17 | 36 | 1,040 ms | 80 |
| 15, dedicated worker with parallel landmarks | 450 / 450 | 0 | 0 | 176 ms | 60 |

Both 20-participant runs **failed camera coverage** despite passing the recording checks. The 15-participant run passed all checks, including 1,500 answers and 345 audio requests. These synthetic runs measure throughput on one host. They do not measure detection accuracy with real students.

In a separate test, **three consecutive groups of 15** completed 4,500 answers, 1,350 of 1,350 camera frames and 1,035 audio requests without a service restart. The runner rechecked previews and 180 MP4 clips for all 45 attempts after the last group. Frame p95 was 366, 158 and 141 ms respectively. Inference process RSS after each cooldown was 1,391.8, 1,394.3 and 1,397.0 MiB. This three-minute test cannot establish long-term memory stability.

```powershell
$env:INFERENCE_CPU_THREADS = '4'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 15 -Questions 100 -ChunkSeconds 15 -QueueLimit 16 -FrameInterval 1
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 15 -Questions 100 -ChunkSeconds 15 -QueueLimit 16 -FrameInterval 1 -Cohorts 3 -CooldownSeconds 10
```

### Live monitoring under load

The monitor receives a JPEG preview that fits within 480 × 270 pixels and preserves the camera aspect ratio. Inference still uses the full frame. When several observations need evidence from the same frame, the service encodes one full-resolution JPEG and reuses it for those observations.

In a 15-participant run with synthetic 640 × 360 camera images, the 15 previews totalled **189,859 bytes, 56.8% smaller** than the corresponding full-resolution JPEGs (439,843 bytes). The test matched both images to each participant using independent SHA-256 checks. All 450 scheduled frames were processed with a p95 of 223 ms, and all 60 MP4 clips passed verification. The size reduction depends on the camera content and resolution.

The teacher dashboard refreshes active exam counts with one request every ten seconds. Opening an exam fetches a compact participant list every eight seconds. Saved answers and review history stay out of both responses.

For five submitted attempts with 500 questions each, the participant list was **92% smaller** than the full session list (1,875 vs. 24,190 bytes of compact UTF-8 JSON before compression). The test compared scores, participant identities, observation counts and recording status across both endpoints.

In a three-minute test with five simulated participants, 500 questions each and the dashboard counts refreshing, **all 900 frames finished in under one second**. Frame latency was 442 ms at p95. The test also processed 720 audio packets and verified 20 video clips. The AI container held about 1.02 GiB through the final minute and the 35-second observation period after submission. This short run cannot establish long-term memory stability.

To repeat the workload with both dashboard and participant polling enabled, run the following command with the same prerequisites and thread setting as above.

```powershell
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 5 -Questions 500 -ChunkSeconds 90 -CooldownSeconds 35
```

Run `pwsh -NoProfile -File tests/run-core-contracts.ps1` without load options to test recording recovery. The [Core tests](tests/test_core_contract.py) send four concurrent copies of a clip, simulate a missing MP4 and verify that only the original content can restore it while its metadata survives.

### Back-to-back exams and recovery

**When the connection drops**, the running desktop client continues recording camera and screen clips to disk. It sends queued clips in sequence when the connection returns. The [Qt queue test](Client/tests/upload_queue_test.cpp) takes the receiver offline, queues four clips and verifies that a receipt for a different session cannot clear the final delivery request.

**After a restart**, a student can explain the interruption and attach a photo in the desktop client. The examiner can authorize one continuation of the same attempt or close access to that exam, including unused attempts. The original deadline still applies. An interruption request that has not led to a resumed attempt by then closes access. The [Qt and Core integration test](tests/test_native_contract.py) verifies that edits from two client processes survive an approved restart.

**Recorded camera review** runs in the background in the Compose deployment. It samples roughly one frame per second and marks intervals with no face, multiple faces or unclear images. The examiner checks flagged clips alongside the screen recording. An approved interruption can cover a gap between the last server contact and the authorized restart. The examiner must explicitly check the recordings before accepting the result. Missing numbered clips still count as incomplete.

The [two-student integration test](tests/test_two_students.py) verified eight synthetic MP4 clips, including a delayed screen upload, and checked that the server required manual review of the flagged camera clips. This checks delivery and review behavior. Detection accuracy with real students and physical power failures still needs a supervised trial.

**Classroom load with recorded camera review enabled.** A 10-student run checked 40 MP4 files. In the first 15-student run, one return-to-camera event arrived one sample late and failed the test. The background worker now yields to live analysis between samples. A repeat with the same assertions processed **450 of 450 live frames, 345 audio requests and 60 MP4 files** across 15 students with 100 questions each. No live camera ticks were skipped. Over 30 seconds of traffic, p95 latency was 344 ms for frames, 62 ms for audio, 52 ms for answer saves and 165 ms for the first 59 uploads. One screen clip was deliberately delayed. These synthetic measurements describe one CPU host and do not guarantee sustained capacity.

**Crash and storage checks.** A Qt test feeds synthetic frames into the real MP4 recorder and exits the process abruptly during the second recording. The completed clip returned to the queue. The unfinished file was unreadable and remained on disk for review. The client rotates clips every 30 seconds and checks for at least 256 MiB of available space before opening each new file. A simulated low-space test verifies that the existing queue stays intact. A missing clip still prevents automatic confirmation of complete delivery.

**Two devices and expired deadlines.** The [Core tests](tests/test_core_contract.py) start two independent logins for one student concurrently. Only one gets control. An approved restart belongs to the login that requested it. The [native client tests](tests/test_native_contract.py) simulate a failed authorization refresh and a separate outage through an accelerated deadline. The client reconnects without opening a second attempt, and late edits cannot replace the answers saved before the deadline.

On resume, the client compares each local edit with the last known server answers and the current attempt. Independent changes are combined. If both copies changed the same answer differently, the server choice stays selected and the exam screen marks the local alternative for review. Older drafts lack a baseline, so differing choices also require review.

The desktop client keeps a local draft until Core confirms the attempt ID and the latest answers. Rapid edits are combined while a save is in progress. The five-second timer retries unconfirmed changes and skips unchanged answers after confirmation. Heartbeats continue independently.

The [Qt answer tests](Client/tests/answer_sync_test.cpp) interrupt a response mid-transfer, replay a draft after restarting the sync component and deliver an old acknowledgement during a new attempt. They also check that a damaged draft leaves the server answers intact. A local draft cannot extend an exam deadline. Core grades the answers it received in time.

**30 attempts across three groups of ten** ran on the same API, Inference and PostgreSQL containers. Each group took a one-minute synthetic exam with 100 questions and a 20-second pause after submission. Across the three groups, the test checked 3,000 answers, 1,800 frames and 1,350 audio packets. After the last group finished, it downloaded **all 120 MP4 files and 30 previews again** and verified their SHA-256 hashes.

| Group | Frame p95 | Audio p95 | Frames taking at least one second |
|---|---:|---:|---:|
| 1 | 835 ms | 330 ms | 2 of 600 |
| 2 | 864 ms | 322 ms | 4 of 600 |
| 3 | 820 ms | 297 ms | 1 of 600 |

The [restart test](tests/test_inference_restart.py) stops the disposable Inference container between captured frames. Core accepts an answer and an MP4 while AI is offline. After restart, the test sends the next frame twice and checks for a single observation with the correct evidence. This exercises a restart of the same container with its state intact.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 10 -Cohorts 3 -Questions 100 -ChunkSeconds 30 -CooldownSeconds 20
pwsh -NoProfile -File tests/run-core-contracts.ps1 -RestartInference
```

The [Qt upload queue tests](Client/tests/upload_queue_test.cpp) also switch accounts during an unacknowledged upload. They verify that the second student starts with a separate queue and the first student's file remains available for retry.

Another Qt test breaks a local TCP connection partway through a 4 MiB synthetic upload. It checks that the file stays on disk, the client resends the complete payload without restarting, and cleanup happens only after a matching acknowledgement.

### AI memory and latency

Before the preview resize, a **six-group run with 15 concurrent participants** completed 90 attempts on one set of containers in 391 seconds. All 2,700 scheduled frames were processed, with no HTTP 429 responses or skipped camera ticks. The test checked 9,000 answers and 2,070 audio requests, then downloaded and verified all 90 previews and 360 recordings again.

| Group | 1 | 2 | 3 | 4 | 5 | 6 |
|---|---:|---:|---:|---:|---:|---:|
| Inference process RSS after cooldown (MiB) | 1,396.2 | 1,402.4 | 1,402.8 | 1,403.1 | 1,403.5 | 1,403.7 |
| Frame p95 (ms) | 401 | 151 | 313 | 384 | 280 | 165 |

RSS increased by 7.5 MiB across the six measurements, including 1.3 MiB from group two to group six. Each group generated 30 seconds of traffic. A full-length exam may behave differently.

```powershell
$env:INFERENCE_CPU_THREADS = '4'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 15 -Cohorts 6 -Questions 100 -ChunkSeconds 15 -QueueLimit 16 -CooldownSeconds 10
```

Two separate runs used three consecutive groups of ten, 100 questions, 30 seconds of traffic per group and a ten-second cooldown. Each run rechecked all 120 recordings. The Linux process measurements below are resident memory (VmRSS) after each cooldown, which includes shared file-backed pages. Docker container memory uses different accounting.

| Inference allocator | RSS after groups 1 / 2 / 3 (MiB) | Frame p95 by group (ms) |
|---|---|---|
| glibc default | 1,683 / 1,781 / 1,766 | 832 / 803 / 807 |
| Two glibc arenas | 1,412 / 1,426 / 1,429 | 839 / 856 / 855 |

The two-arena run used **337 MiB less resident memory** after group three and had higher frame latency in all three groups. This is a single comparison on one machine. Compose passes through `MALLOC_ARENA_MAX` to Inference when set. Leave it unset for the default allocator behavior.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
$load = @{ Students = 10; Cohorts = 3; Questions = 100; ChunkSeconds = 15; CooldownSeconds = 10 }
./tests/run-core-contracts.ps1 @load
./tests/run-core-contracts.ps1 @load -AiMallocArenas 2
```

## Optional NVIDIA GPU hosting

The default image uses CPU PyTorch. For a first GPU trial, keep the stack on one Linux x86-64 VM with an NVIDIA GPU, a CUDA 12.6 compatible driver, Docker and the [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html). Only Inference requests GPU access. Core and Inference share the `shared_images` volume for reference photos, previews and evidence. Splitting them across hosts requires shared storage and network configuration.

After configuring the production environment, TLS and model weights, add the GPU override last. Use the same Compose project name and volume configuration as the rest of the deployment.

```sh
docker compose -f compose.base.yml -f compose.production.yml -f compose.gpu.yml up -d --build
```

The override selects CUDA wheels and requires YOLO predictions on the GPU during warmup. A missing GPU or CPU-only PyTorch build prevents readiness. The CPU image remains the default without the override. Rebuild when switching modes.

For a separate benchmark on a GPU host with the test weights volume populated, use the following commands.

```powershell
docker build --build-arg TORCH_BACKEND=cu126 -t examguardian-inference:cu126 ./Inference
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Gpu -AiImage examguardian-inference:cu126 -FaceTransitions -Students 20 -Questions 100 -ChunkSeconds 15
```

GPU throughput has not been measured. The classroom results above were collected on CPU.

## Repository map

| Directory | What lives here |
|---|---|
| [Client/](Client/) | Qt and C++ student application. [QML screens](Client/qml/screens/) guide the exam, while [network code](Client/src/network/) handles API calls and queued uploads. |
| [Core/](Core/) | ASP.NET Core backend. [API](Core/Core/), [exam and grading logic](Core/BusinessLogicLayer/) and [PostgreSQL data access](Core/DataAccessLayer/) are separate projects. |
| [Inference/](Inference/) | FastAPI service with [HTTP routes](Inference/api/routes/), [frame processing and event delivery](Inference/core/) and [model adapters](Inference/models/). |
| [monitor/](monitor/) | Angular teacher panel for groups, exam setup, live monitoring and review. Includes Nginx configuration. |
| [Landing/](Landing/) | Student download page and desktop release packages. |
| [web-site/](web-site/) | Astro documentation site with setup instructions, guides and architecture diagrams. |
| [tests/](tests/) | Integration tests for exam workflows, permissions, recordings and concurrent participants. |
| [scripts/](scripts/) | Environment launchers, backup and restore tools, and [Docker resource sampling](scripts/sample_resources.py). |
| [.github/workflows/](.github/workflows/) | Continuous integration checks for the services, desktop client and documentation. |

### Finding backend code

Start with the [API controllers](Core/Core/Controllers/) for the HTTP route, then follow its injected services. Folder names do not change public URLs.

| Area | Where to look |
|---|---|
| Sign-in and access | [Authentication](Core/Core/Controllers/Authentication/) and [security checks](Core/Core/Security/) |
| Exam setup, active exams and QTI import | [Exams](Core/Core/Controllers/Exams/) |
| Attempts, saved answers and restart requests | [Sessions](Core/Core/Controllers/Sessions/) and [session services](Core/Core/Services/Sessions/) |
| Starting, saving and submitting attempts | [ExamSessionService](Core/BusinessLogicLayer/Services/Sessions/ExamSessionService.cs) |
| Reading attempt details and questions | [ExamSessionQueries](Core/BusinessLogicLayer/Services/Sessions/ExamSessionQueries.cs) and [question snapshots](Core/BusinessLogicLayer/Services/Sessions/SessionSnapshot.cs) |
| Scoring and teacher decisions | [SessionGrading](Core/BusinessLogicLayer/Services/Sessions/SessionGrading.cs) and [SessionReviewService](Core/BusinessLogicLayer/Services/Sessions/SessionReviewService.cs) |
| Camera, screen and observations | [Proctoring](Core/Core/Controllers/Proctoring/) and [recording services](Core/Core/Services/Recordings/) |
| Student accounts, groups and roster imports | [Students](Core/Core/Controllers/Students/) |
| Grades and group results | [Reports](Core/Core/Controllers/Reports/) and [exports](Core/Core/Exports/) |
| Inference callbacks and system capabilities | [Internal](Core/Core/Controllers/Internal/) and [Platform](Core/Core/Controllers/Platform/) |

[Program.cs](Core/Core/Program.cs) configures the HTTP pipeline. [ApiServices.cs](Core/Core/Configuration/ApiServices.cs) registers API dependencies. [DeadlineWorker](Core/Core/BackgroundWorkers/DeadlineWorker.cs) closes expired attempts.

For video uploads, [RecordingService](Core/Core/Services/Recordings/RecordingService.cs) coordinates access checks and database transactions. [RecordingStorage](Core/Core/Services/Recordings/RecordingStorage.cs) handles MP4 files, hashes and metadata. [RecordingCoverage](Core/Core/Services/Recordings/RecordingCoverage.cs) checks both timelines against the exam duration and approved interruptions.

The [attempt isolation test](tests/test_core_contract.py) starts a second attempt for one student while another student takes the same exam. It verifies that only the first student's current attempt token opens their questions. An earlier token and the other student's token both fail.

### Reviewing recordings in Angular

The [live monitor](monitor/src/app/pages/live/monitor/monitor.ts) and [archived observation view](monitor/src/app/pages/archive/violation-detail/violation-detail.ts) each own an [EvidencePlayer](monitor/src/app/services/evidence-player.ts). It handles clip selection, seeking and one retry when a video link expires. Switching sources cancels outstanding requests. The [timeline](monitor/src/app/services/evidence-timeline.ts) maps observation times to actual capture intervals, including gaps between clips.

The [player tests](monitor/src/app/services/evidence-player.spec.ts) cover delayed recordings, switching streams, preserving a paused position and manual seeks during link renewal. Run the monitor suite from `monitor/` with `npm test -- --watch=false --browsers=ChromeHeadless`.

### Finding Qt exam and recording code

[ExamViewModel](Client/src/viewmodels/exam_viewmodel.cpp) exposes the exam to QML. The following components handle catalog updates, requests to resume an attempt and recording delivery.

| Responsibility | Implementation |
|---|---|
| Starting an attempt, rotating recordings and waiting for both streams to close | [ExamSession](Client/qml/session/ExamSession.qml) |
| Camera preview, microphone and screen capture | [ExamCapture](Client/qml/session/ExamCapture.qml) |
| Reserving and closing individual camera or screen files | [RecordingStream](Client/qml/session/RecordingStream.qml) |
| Periodic environment checks during an attempt | [EnvironmentMonitor](Client/qml/session/EnvironmentMonitor.qml) |
| Exam cards, selection lookup and server time | [ExamCatalog](Client/src/network/exams/exam_catalog.cpp) |
| A student's explanation and optional photo after an interruption | [InterruptionClient](Client/src/network/exams/interruption_client.cpp) |
| Queues by server and student, saved delivery tokens and upload order | [UploadStore](Client/src/network/recordings/upload_store.cpp) |
| Checking unfinished recordings one at a time after restart | [RecordingRecovery](Client/src/network/recordings/recording_recovery.cpp) |
| Sending clips, observations and finalization requests, then checking receipts | [CoreApiClient](Client/src/network/core_api_client.cpp) |

The [catalog tests](Client/tests/exam_catalog_test.cpp) check that a clock update leaves unchanged exam cards in place. The [recording tests](Client/tests/upload_queue_test.cpp) cover interrupted uploads, switching students and independent camera and screen numbering. A local clip is removed only after the server confirms its contents and the client saves the updated queue.

The [recording lifecycle tests](Client/tests/session/tst_recording.qml) use simulated recorders to reproduce delayed stops, a full disk and a deadline that passes before recording starts. They check that finalization happens once, with the last allocated index for each stream.

### Following a camera frame from Qt to Python

The Qt client uses separate workflows for identity verification and live monitoring. Both use [MlApiClient](Client/src/network/ml_api_client.h) and share [one HTTP connection manager](Client/src/network/inference/inference_transport.h).

| Responsibility | Implementation |
|---|---|
| Pre-exam challenges and identity checks | [VerificationClient](Client/src/network/inference/verification_client.cpp) |
| Camera requests, audio queue and attempt changes | [ContinuousAnalysisClient](Client/src/network/inference/continuous_analysis_client.cpp) |
| JPEG sizing and quality for each workflow | [FrameEncoder](Client/src/media/frame_encoder.cpp) |
| HTTP upload limits, session validation and analysis receipts | [Camera route](Inference/api/routes/frame.py) |
| Worker lifetime, model warmup and cancellation | [FrameRuntime](Inference/core/video/runtime.py) |
| Decoding, face and object analysis, observation rules | [Video pipeline](Inference/core/video/pipeline.py) |
| Reference images, monitor previews and event snapshots | [FrameStorage](Inference/core/video/storage.py) |

The [Qt delivery test](Client/tests/continuous_frame_test.cpp) uses a local HTTP server to exercise a busy connection and a switch between attempts. The [Python route tests](Inference/tests/test_continuous_routes.py) use controlled model outputs to check cancellation, image handling and recovery after errors. These tests cover delivery and processing behaviour, not model accuracy.

### Verification and microphone audio

[ExamAudioSession](Client/src/media/exam_audio_session.cpp) manages microphone capture in Qt. During verification it pauses capture while the pronunciation sample plays. During the exam it sends timestamped audio to the monitoring client.

| Workflow | Where to look |
|---|---|
| Pre-exam HTTP requests and supported protocols | [Verification routes](Inference/api/routes/verify_session.py) |
| Challenge ownership, expiry and reference photos | [Challenge storage](Inference/core/verification/challenges.py) |
| Face checks, gesture progress and spoken challenges | [Visual verification](Inference/core/verification/visual.py) and [speech verification](Inference/core/verification/speech.py) |
| Signing the admission token after the last step | [Admission](Inference/core/verification/admission.py) |
| Exam audio, duplicate packets and gaps | [Audio route](Inference/api/routes/audio.py), [PCM window](Inference/core/audio/window.py) and [audio pipeline](Inference/core/audio/pipeline.py) |

The [Qt capture tests](Client/tests/verification_capture_test.cpp) check that a late challenge cannot restart pronunciation after verification stops. The [Python route tests](Inference/tests/test_continuous_routes.py) check that a repeated audio packet produces only one analysis and one receipt.

## Using ExamGuardian in an institution

The institution arranges hosting and support, chooses its exam rules, and decides who may access recordings and how long to keep them. Teachers then organise exams through the web panel; students receive the application and preparation instructions.

A practical introduction starts with a small trial group. Students check their equipment and practise the admission steps, while teachers become familiar with reviewing recordings and producing results.

ExamGuardian is a working pilot under active development. Recognition quality, device compatibility and performance with larger groups still need practical evaluation before wider adoption.

See the [teacher guide](web-site/src/pages/guide/index.mdx) for the exam workflow and the [documentation](web-site/README.md) for setup and technical details.
