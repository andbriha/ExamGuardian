# Where to find the code

[Project overview](../../README.md#repository-map) · [Teacher panel](../../monitor/README.md) · [Test results](performance.md)

## Open the implementation

Use these links in a checkout or on GitHub to open the files from the same revision as this guide. For a walkthrough, see [one answer from edit to submission](../src/pages/docs/code.mdx#walk-through-one-answer) and [one recording from capture to review](../src/pages/docs/recording-trace.mdx).

| Task | Entry point | Follow next | Regression test |
| --- | --- | --- | --- |
| Start or save an attempt | [ExamViewModel](../../Client/src/viewmodels/exam_viewmodel.cpp) | [AnswerSync](../../Client/src/network/answer_sync.cpp) → [ExamSessionsController](../../Core/Core/Controllers/Sessions/ExamSessionsController.cs) → [ExamSessionService](../../Core/BusinessLogicLayer/Services/Sessions/ExamSessionService.cs) | [Answer sync](../../Client/tests/answer_sync_test.cpp) |
| Check two cameras | [CameraCheckDialog](../../Client/qml/screens/CameraCheckDialog.qml) | [CameraPreview](../../Client/qml/screens/CameraPreview.qml) → [ExamCapture](../../Client/qml/session/ExamCapture.qml) | [Camera preflight](../../Client/tests/cameras/tst_camera_check.qml) |
| Investigate missing clips | [VideoUploadController](../../Core/Core/Controllers/Proctoring/VideoUploadController.cs) | [RecordingService](../../Core/Core/Services/Recordings/RecordingService.cs) → [RecordingCoverage](../../Core/Core/Services/Recordings/RecordingCoverage.cs) | [Parallel attempts](../../tests/test_core_contract.py) |
| Investigate a pending review | [RecordingReview](../../Core/Core/Services/Recordings/RecordingReview.cs) | [Python recording worker](../../Inference/core/recording_review.py) → [EvidencePlayer](../../monitor/src/app/services/evidence-player.ts) | [Recording review](../../Inference/tests/test_recording_review.py) |
| Review an interruption | [AttemptDecisions](../../monitor/src/app/pages/live/monitor/attempt-decisions.ts) | [InterruptionController](../../Core/Core/Controllers/Sessions/InterruptionController.cs) | [Teacher decisions](../../monitor/src/app/pages/live/monitor/attempt-decisions.spec.ts) |
| Explain an excluded grade | [GradeExportComponent](../../monitor/src/app/pages/archive/grade-export/grade-export.ts) | [GradeExportsController](../../Core/Core/Controllers/Reports/GradeExportsController.cs) → [GradeExportService](../../Core/Core/Exports/GradeExportService.cs) | [Export selection](../../monitor/src/app/pages/archive/grade-export/grade-export.spec.ts) |

## Following a group report

The [teacher panel](../../monitor/src/app/pages/archive/group-results/group-results.ts) requests a page through [ReportArchiveService](../../monitor/src/app/pages/archive/group-results/report-archive.service.ts). The [archive controller](../../Core/Core/Controllers/Reports/ReportArchiveController.cs) checks group access and exam ownership. It selects the latest attempt before applying the pending filter, orders students by name and ID and fetches attempt history for that page. [PostgreSQL configuration](../../Core/DataAccessLayer/Configurations/ExamSessionConfiguration.cs) defines the archive index.

## Finding integration tests

[ExamFixture](../../tests/exam_fixture.py) creates the teacher session, students, exam and attempts. The [HTTP client](../../tests/contract_client.py) handles test credentials, requests and clip uploads. Both the [Core scenarios](../../tests/test_core_contract.py) and [group workflows](../../tests/test_group_workflow.py) use these helpers. Run the suites against the [disposable test environment](../../tests/run-core-contracts.ps1).

### Finding backend code

Start with the [API controllers](../../Core/Core/Controllers/) for the HTTP route, then follow its injected services. Folder names do not change public URLs.

| Area | Where to look |
|---|---|
| Sign-in and access | [Authentication](../../Core/Core/Controllers/Authentication/) and [security checks](../../Core/Core/Security/) |
| Exam setup, active exams and QTI import | [Exams](../../Core/Core/Controllers/Exams/) |
| Attempts, saved answers and restart requests | [Sessions](../../Core/Core/Controllers/Sessions/) and [session services](../../Core/Core/Services/Sessions/) |
| Starting, saving and submitting attempts | [ExamSessionService](../../Core/BusinessLogicLayer/Services/Sessions/ExamSessionService.cs) |
| Reading attempt details and questions | [ExamSessionQueries](../../Core/BusinessLogicLayer/Services/Sessions/ExamSessionQueries.cs) and [question snapshots](../../Core/BusinessLogicLayer/Services/Sessions/SessionSnapshot.cs) |
| Scoring and teacher decisions | [SessionGrading](../../Core/BusinessLogicLayer/Services/Sessions/SessionGrading.cs) and [SessionReviewService](../../Core/BusinessLogicLayer/Services/Sessions/SessionReviewService.cs) |
| Camera, screen and observations | [Proctoring](../../Core/Core/Controllers/Proctoring/) and [recording services](../../Core/Core/Services/Recordings/) |
| Student accounts, groups and roster imports | [Students](../../Core/Core/Controllers/Students/) |
| Grades and group results | [Reports](../../Core/Core/Controllers/Reports/) and [exports](../../Core/Core/Exports/) |
| Inference callbacks and system capabilities | [Internal](../../Core/Core/Controllers/Internal/) and [Platform](../../Core/Core/Controllers/Platform/) |

[Program.cs](../../Core/Core/Program.cs) configures the HTTP pipeline. [ApiServices.cs](../../Core/Core/Configuration/ApiServices.cs) registers API dependencies. [DeadlineWorker](../../Core/Core/BackgroundWorkers/DeadlineWorker.cs) closes expired attempts.

For video uploads, [RecordingService](../../Core/Core/Services/Recordings/RecordingService.cs) coordinates access checks and database transactions. [RecordingStorage](../../Core/Core/Services/Recordings/RecordingStorage.cs) handles MP4 files, hashes and metadata. [RecordingCoverage](../../Core/Core/Services/Recordings/RecordingCoverage.cs) checks both timelines against the exam duration and approved interruptions.

The [attempt isolation test](../../tests/test_core_contract.py) starts a second attempt for one student while another student takes the same exam. It verifies that only the first student's current attempt token opens their questions. An earlier token and the other student's token both fail.

### Reviewing recordings in Angular

The [live monitor](../../monitor/src/app/pages/live/monitor/monitor.ts) and [archived observation view](../../monitor/src/app/pages/archive/violation-detail/violation-detail.ts) each own an [EvidencePlayer](../../monitor/src/app/services/evidence-player.ts). It handles clip selection, seeking and one retry when a video link expires. Switching sources cancels outstanding requests. The [timeline](../../monitor/src/app/services/evidence-timeline.ts) maps observation times to actual capture intervals, including gaps between clips.

The [player tests](../../monitor/src/app/services/evidence-player.spec.ts) cover delayed recordings, switching streams, preserving a paused position and manual seeks during link renewal. Run the monitor suite from `monitor/` with `npm test -- --watch=false --browsers=ChromeHeadless`.

### Finding Qt exam and recording code

[ExamViewModel](../../Client/src/viewmodels/exam_viewmodel.cpp) exposes the exam to QML. The following components handle catalog updates, requests to resume an attempt and recording delivery.

| Responsibility | Implementation |
|---|---|
| Starting an attempt, rotating recordings and waiting for both streams to close | [ExamSession](../../Client/qml/session/ExamSession.qml) |
| Camera preview, microphone and screen capture | [ExamCapture](../../Client/qml/session/ExamCapture.qml) |
| Reserving and closing individual face, screen or desk files | [RecordingStream](../../Client/qml/session/RecordingStream.qml) |
| Periodic environment checks during an attempt | [EnvironmentMonitor](../../Client/qml/session/EnvironmentMonitor.qml) |
| Exam cards, selection lookup and server time | [ExamCatalog](../../Client/src/network/exams/exam_catalog.cpp) |
| A student's explanation and optional photo after an interruption | [InterruptionClient](../../Client/src/network/exams/interruption_client.cpp) |
| Queues by server and student, saved delivery tokens and upload order | [UploadStore](../../Client/src/network/recordings/upload_store.cpp) |
| Checking unfinished recordings one at a time after restart | [RecordingRecovery](../../Client/src/network/recordings/recording_recovery.cpp) |
| Sending clips, observations and finalization requests, then checking receipts | [CoreApiClient](../../Client/src/network/core_api_client.cpp) |

The [catalog tests](../../Client/tests/exam_catalog_test.cpp) check that a clock update leaves unchanged exam cards in place. The [recording tests](../../Client/tests/upload_queue_test.cpp) cover interrupted uploads, switching students and independent face, screen and desk numbering. A local clip is removed only after the server confirms its contents and the client saves the updated queue.

The [recording lifecycle tests](../../Client/tests/session/tst_recording.qml) use simulated recorders to reproduce delayed stops, a full disk and a deadline that passes before recording starts. They check that finalization happens once, with the last allocated index for each stream.

### Following a camera frame from Qt to Python

The Qt client uses separate workflows for identity verification and live monitoring. Both use [MlApiClient](../../Client/src/network/ml_api_client.h) and share [one HTTP connection manager](../../Client/src/network/inference/inference_transport.h).

| Responsibility | Implementation |
|---|---|
| Pre-exam challenges and identity checks | [VerificationClient](../../Client/src/network/inference/verification_client.cpp) |
| Camera requests, audio queue and attempt changes | [ContinuousAnalysisClient](../../Client/src/network/inference/continuous_analysis_client.cpp) |
| JPEG sizing and quality for each workflow | [FrameEncoder](../../Client/src/media/frame_encoder.cpp) |
| HTTP upload limits, session validation and analysis receipts | [Camera route](../../Inference/api/routes/frame.py) |
| Worker lifetime, model warmup and cancellation | [FrameRuntime](../../Inference/core/video/runtime.py) |
| Decoding, face and object analysis, observation rules | [Video pipeline](../../Inference/core/video/pipeline.py) |
| Reference images, monitor previews and event snapshots | [FrameStorage](../../Inference/core/video/storage.py) |

The [Qt delivery test](../../Client/tests/continuous_frame_test.cpp) uses a local HTTP server to exercise a busy connection and a switch between attempts. The [Python route tests](../../Inference/tests/test_continuous_routes.py) use controlled model outputs to check cancellation, image handling and recovery after errors. These tests cover delivery and processing behaviour, not model accuracy.

### Verification and microphone audio

[ExamAudioSession](../../Client/src/media/exam_audio_session.cpp) manages microphone capture in Qt. During verification it pauses capture while the pronunciation sample plays. During the exam it sends timestamped audio to the monitoring client.

| Workflow | Where to look |
|---|---|
| Pre-exam HTTP requests and supported protocols | [Verification routes](../../Inference/api/routes/verify_session.py) |
| Challenge ownership, expiry and reference photos | [Challenge storage](../../Inference/core/verification/challenges.py) |
| Face checks, gesture progress and spoken challenges | [Visual verification](../../Inference/core/verification/visual.py) and [speech verification](../../Inference/core/verification/speech.py) |
| Signing the admission token after the last step | [Admission](../../Inference/core/verification/admission.py) |
| Exam audio, duplicate packets and gaps | [Audio route](../../Inference/api/routes/audio.py), [PCM window](../../Inference/core/audio/window.py) and [audio pipeline](../../Inference/core/audio/pipeline.py) |

The [Qt capture tests](../../Client/tests/verification_capture_test.cpp) check that a late challenge cannot restart pronunciation after verification stops. The [Python route tests](../../Inference/tests/test_continuous_routes.py) check that a repeated audio packet produces only one analysis and one receipt.


## Trace a paper exam

To check the documentation after changing a workflow, run `npm run check:docs` from `web-site/` after installing the locked dependencies with `npm ci`. This command parses Mermaid diagrams, builds Astro pages and checks local links and fragment IDs in the generated HTML. It does not test external URLs or visual layout.

| If the problem concerns | Start here | Then check |
| --- | --- | --- |
| Primary input missing or duplicate cameras | [Camera selection](../../Client/qml/screens/CameraCheckDialog.qml) | [Live preview](../../Client/qml/screens/CameraPreview.qml) |
| Recording stops when rotating clips | [Session coordinator](../../Client/qml/session/ExamSession.qml) | [Capture sources](../../Client/qml/session/ExamCapture.qml) and [stream lifecycle](../../Client/qml/session/RecordingStream.qml) |
| A file arrived but delivery remains Partial | [Manifest handling](../../Core/Core/Services/Recordings/RecordingService.cs) | [Coverage calculation](../../Core/Core/Services/Recordings/RecordingCoverage.cs) |
| A desk interval is missing | [Review jobs](../../Core/Core/Services/Recordings/RecordingReview.cs) | [Recording worker](../../Inference/core/recording_review.py) and [detector](../../Inference/models/object_detector.py) |
| Two views open at different times | [Playback](../../monitor/src/app/services/evidence-player.ts) | [Time mapping tests](../../monitor/src/app/services/evidence-player.spec.ts) |

## Trace a question from creation to grading

1. [Draft question types](../../monitor/src/app/pages/setup/exam-builder/question-types.ts) define editor rows. [Listening conversion](../../monitor/src/app/pages/setup/exam-builder/listening-audio.ts) prepares the WAV payload.
2. [Exam creation](../../Core/BusinessLogicLayer/Services/Exams/ExamService.cs) validates the question. [InteractionKey](../../Core/BusinessLogicLayer/DTOs/Exam/InteractionKey.cs) separates the accepted answers from the student view.
3. [SessionSnapshot](../../Core/BusinessLogicLayer/Services/Sessions/SessionSnapshot.cs) freezes the question and shuffles matching choices. [ExamSessionQueries](../../Core/BusinessLogicLayer/Services/Sessions/ExamSessionQueries.cs) prepares the student response.
4. [ExamScreen](../../Client/qml/screens/ExamScreen.qml) displays the prompt and [AnswerSync](../../Client/src/network/answer_sync.cpp) reconciles local and server state.
5. [SessionGrading](../../Core/BusinessLogicLayer/Services/Sessions/SessionGrading.cs) calculates objective marks. [SessionReviewService](../../Core/BusinessLogicLayer/Services/Sessions/SessionReviewService.cs) applies written marks and records review history. [GroupResultsService](../../Core/Core/Exports/GroupResultsService.cs) aggregates the saved marks for reports.
