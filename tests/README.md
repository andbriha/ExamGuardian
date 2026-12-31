# ExamGuardian Cross-Service & AI Realism Test Suite (`tests/`)

Component-local unit tests live inside each service (`Inference/tests/`, `Client/tests/`, `monitor/src/**/*.spec.ts`).
This root `tests/` directory verifies **cross-service contracts**, **deployment/TLS boundaries**, and **end-to-end AI temporal scenario realism** (`tests/ai_realism/`).

## Architecture & Interaction Map

| Layer | Files | Services / Boundaries Exercised | Runtime Requirements |
| --- | --- | --- | --- |
| **1. Fast Offline Checks (CI PR)** | `test_linux_launcher.py`, `WorkflowChecks/` | `scripts/start_environment.py` secret bootstrap; `Core` observation policy, roster CSV/TSV parser, credential protection & multi-page PDF export | Python 3.11+ / .NET 10 SDK (no Docker, `< 5 s`) |
| **2. AI Realism & ExamScript (`tests/ai_realism/`)** | `runtime.py`, `registry.py`, `fetcher.py`, `camera_optics.py`, `gate_simulator.py`, `examscript.py`, `runner.py`, `playbooks/*.exam` | Full temporal `Inference` pipeline (`challenges` + `visual.check_frame` -> `process_frame` / `process_audio` -> SQLite `outbox` -> `inspect_clip` / `PaperReview`) + 8 operational UX/workload metrics | Tier 0: Python + `Inference/requirements-test.txt` (`$0`, offline). Tier 1–2 (`--backend real`): `Inference/venv` neural weights |
| **3. Disposable Core / DB / JWKS Contracts** | `run-core-contracts.ps1`, `contract_client.py`, `exam_fixture.py`, `test_core_contract.py`, `test_group_workflow.py`, `test_security_workflow.py`, `test_retention_contract.py`, `test_gdpr_contract.py`, `inference_core_auth_contract.py` | Ephemeral Docker PostgreSQL 16 + `Core` API (`Production` migration guard, offline recovery modes, scoring, retention, GDPR DSAR/erasure, live `Inference` JWKS token verification & logout revocation) | Docker daemon + PowerShell (`pwsh` / Windows PowerShell) |
| **4. Multi-Student Live AI & Native Qt Wire Contracts** | `test_two_students.py`, `test_ai_http_contract.py`, `test_inference_restart.py`, `test_native_contract.py` | Concurrent classroom load (`2..30` students), adaptive frame cadence, second-camera `PaperReview`, `Inference` container crash/restart durability, and headless `appClient` wire protocol | Docker + `examguardian-dev_deepface_cache` weights volume (+ built `appClient` for `test_native_contract.py`) |
| **5. Edge TLS & Hardened Stack Smoke** | `test_nginx_security.py`, `test_development_routing.py`, `check_docker_stack.py` | `monitor/nginx.tls.conf` HTTPS redirects, HSTS/CSP/nosniff headers, dev/prod installer artifact isolation, and non-root (`uid 1654`) full Compose deployment | Docker daemon + Python `cryptography` |

## Safety Guard Against Live Environments

Destructive contract tests never connect to standard development (`:8081`, `:8000`, `:4200`, `:4321`) or production (`:80`, `:443`, `:8080`, `:5432`) ports.
The contract runner prefers loopback ports 55111 (Core), 55112 (Inference) and 55113 (native HTTPS). If a default port is busy or reserved, the runner prints a replacement before starting Docker. The autonomous trial uses the same fallback for 56411 and 56412. Explicit `-ApiPort`, `-AiPort` and `-NativeHttpsPort` overrides stay fixed.

`contract_client.py` checks the loopback URLs supplied by the runner in `EXAMGUARDIAN_TEST_URL` and `EXAMGUARDIAN_TEST_AI_URL` before running the matching contracts.

## Common Commands

```powershell
# 1. Fast offline launcher + Tier-0 AI scenario & ExamScript (.exam) checks
python -m unittest tests/test_linux_launcher.py -v
python -m unittest discover -s tests/ai_realism -t . -v

# 2. Domain policy, roster import & PDF generation checks
dotnet run --project tests/WorkflowChecks/WorkflowChecks.csproj --configuration Release

# 3. Nginx TLS & security header verification (ephemeral nginx:alpine container)
python -m unittest tests/test_nginx_security.py -v

# 4. Full Core + PostgreSQL + JWKS production contract suite
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -InferencePython ./Inference/venv/Scripts/python.exe

# 5. Multi-student Core + live Inference classroom & crash-recovery contracts
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 2 -PaperActivity
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -RestartInference
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -RestartCore

# 6. Real neural weights + open-licensed real human webcam/audio mini-dataset & all 3 .exam playbooks
./Inference/venv/Scripts/python.exe -m tests.ai_realism.scripts.run_real_dataset_eval
./Inference/venv/Scripts/python.exe -m tests.ai_realism.examscript tests/ai_realism/playbooks/cohort_5_realistic.exam --use-real-pack --backend real

# 7. Autonomous 2-stage 3D camera-geometry sweep + 6-student Production Docker cohort trial (resumable via -Resume)
pwsh -NoProfile -File tests/run-autonomous-trial.ps1
```

For `ExamScript (.exam)` grammar, catalog overlays (`catalog_overlay.json` / `catalog_patch.json`), and operational proctoring metrics, see [`tests/ai_realism/README.md`](ai_realism/README.md).

## Recovery tests

Use only the disposable runner. `-RestartCore` creates a fresh PostgreSQL volume, runs Nginx without AI and kills the isolated Core and database containers in turn. It discards a committed save receipt and tests identical retries, delayed saves, conflicting submission, video bytes and journal entries. The runner removes its volume on exit unless you pass `-KeepEnvironment`. The AI restart test separately needs the local Inference image and model cache.

For the Qt HTTPS test, build `native_core_contract` with `EXAMGUARDIAN_BUILD_TESTS=ON`. Put Qt and the compiler runtime on PATH and install the test Python dependencies. The example uses the Windows single-configuration build. Adjust the build directory or executable suffix as needed.

```powershell
$env:EXAMGUARDIAN_NATIVE_CLIENT = (Resolve-Path Client/build-ci/native_core_contract.exe).Path
$env:EXAMGUARDIAN_TEST_RECONNECT_STUDENTS = '6'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -NativeOnly
```

The shared outage test starts 2–100 independent headless Qt processes (six by default). Each saves an answer, encounters a failed edit while Core is down and reverts the edit before reconnecting. The examiner API must show revision 3 and the expected score for every attempt. No webcams, UI automation or AI admission checks run in this test. Use a dedicated host for larger runs.

## Classroom capacity

Run on an idle Docker host with the existing Inference image and model cache. Each command creates disposable containers, database and media. The matrix runs sequentially and reports failure if any group fails. The larger groups deliberately probe overload.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
$failed = @()
foreach ($size in 10, 20, 30, 50) {
    pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -Students $size -Questions 30 -ChunkSeconds 15 -AdaptiveFrames
    if ($LASTEXITCODE -ne 0) { $failed += $size }
}
if ($failed) { throw "Classroom checks failed for $($failed -join ', ')" }
```

For the multi-process CPU trial use a fresh PowerShell session and run one group at a time.

```powershell
$env:INFERENCE_FRAME_WORKERS = '4'
$env:INFERENCE_FRAME_BUDGET_FPS = '30'
$env:INFERENCE_STAGGER_CAMERA_START = 'true'
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -Students 30 -Questions 30 -ChunkSeconds 15 -AdaptiveFrames -QtAudio -QueueLimit 50
```

Repeat with `-Students 50`. The optional `-QtAudio` sends five seconds of silent PCM per request, as in the Qt exam client. Omit it to stress the same endpoint with alternating one- and two-second batches. The load generator simulates clients over HTTP. It skips admission and uses test patterns. These results do not measure identity accuracy or the cost of a room full of real faces.

The optional `$env:INFERENCE_FRAME_BUDGET_FPS = '30'` asks the server to share a measured total rate across the recently active students. Set it to `'0'` to use only queue feedback. For a separate timing control replace `-AdaptiveFrames` with `-FrameInterval 2`. This staggers simulated clients across alternating seconds from the first sample. The adaptive trial starts every student at the initial rate and applies each response to the next capture. Set `$env:INFERENCE_STAGGER_CAMERA_START = 'false'` to disable the initial delay from Core and the first two-second spacing hint. The harness checks the hint for every attempt. The Qt `continuous_frame_delivery` test covers the first frame and immediate restart.

Read the `live coverage` line before the averages. `minProcessed` and `maxProcessed` count successful frames per student, including participants with no frames. `maxGapSeconds` includes the start and end of the run. A Jain fairness index near 1 means similar counts across students, even if all counts are low. Check missed ticks, refusals and the longest gap separately. Docker's container memory includes the detector processes. The RSS field covers only the API process.

### Longer replay with both cameras and audio

Run on an idle host. Use the local pack from [the realism suite](ai_realism/README.md) at `.cache/ai_realism/real_mini_dataset` and a Python environment with OpenCV. The replay validates the pack against its local manifest. It does not download files. The following command uses real elapsed time and a disposable database, recording volume and AI state. Allow several GiB of free disk and extra time for media preparation, the 90-second review checkpoint and downloads.

```powershell
$env:INFERENCE_FRAME_WORKERS = '4'
$env:INFERENCE_CPU_THREADS = '2'
$env:INFERENCE_FRAME_BUDGET_FPS = '30'
$env:INFERENCE_STAGGER_CAMERA_START = 'true'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -Students 30 -ReplayMinutes 10 -QueueLimit 50 -PythonExecutable Inference/venv/Scripts/python.exe
```

To compare presets, add `-ReplayProfile Light`, `-ReplayProfile Standard` or `-ReplayProfile Verified` to the command above. Run each separately with the same duration and student count. Start with `-ReplayMinutes 1` to check delivery. Without a profile the runner exercises all streams including the desk camera.

The `profile` line reports mean CPU cores by service, sampled peak anonymous memory across the three containers, aggregate incoming traffic (including internal requests) and uploaded clip sizes. The AI service stays warm even for Light. The generated clips and separate audio windows test routing and throughput. They cannot predict disk use on physical devices or the time to finish background review.

The replay uses 30 questions by default. A shorter control with `-Students 2 -ReplayMinutes 4` covers every scene type. Use `-Questions` to override this. Run for 1–15 minutes with fixed 60-second clips. Repeat with `-Students 50` after the first run has finished. A failed coverage check is an actionable result. The runner emits the metrics before failing. It never disables admission checks in the service. It creates fixture admission proofs and reference files, then exercises the real periodic face comparison, live video and speech detection, recording uploads, answer snapshots, grading and teacher read APIs. It does not measure the lobby, TLS, physical clients or an Angular rendering session.

- `sample` reports Docker memory and CPU in Inference, Core, PostgreSQL order. The Inference cgroup also reports anonymous and file-backed memory separately, OOM kills and unfinished review jobs.
- `coverage` counts successful frames and busy ticks. The last line after submission includes outstanding requests. `quality` counts one hit per labeled window per participant. A second face and an extra-person signal in the same window count as one detection. A negative minute is a minute without that type of scripted event. False-positive minutes count at most once per event type.
- `coverageByMinute` groups successful frames by the time they were captured, including those whose responses arrived in the next minute. The periodic `coverage` lines count responses received so far.
- `identityQueue` reports outstanding and completed work, the peak number of attempts in the queue, deferred samples and worker failures. The driver gives periodic checks up to 75 seconds to finish inside the recording review observation period. `identity` reads comparison results from Inference. `identityReceipts` checks each teacher-facing attempt for the same comparison count and a matching indication of whether any check succeeded.
- `reviewSnapshot` counts unfinished camera jobs about 90 seconds after the final upload. Subtract `deskPending` from `totalPending` for the face camera backlog. Use the logged `afterSeconds` for the actual delay. Set `EXAMGUARDIAN_TEST_OBSERVE_DRAIN=1` to keep sampling a backlog for up to 420 seconds after the last upload. `reviewDrainCoverage` reports completed work separately. The strict verdict always uses the original snapshot.
- `recordings` checks file digests for all three streams. Only completed camera reviews enter recognition counts. Pending footage is unassessed. The review queue is measured before file downloads and can change while files download.
- The inputs repeat two face videos, two levels of the same speech, keyboard taps and a brief cough. A desk scene cycles among clean paper, writing, shadow and a phone composite. A camera scene uses a frontal view, an empty seat, two people or a phone composite. The screen is a test pattern. A unique MP4 marker identifies each upload. These are regression scenarios, not independent people or a population accuracy estimate.

The driver submits at the recording boundary and then waits for the last analysis requests to finish. Check the HTTP 403 and 503 counts for requests that overlapped submission. The strict check fails on busy or refused requests, missing identity matches, incorrect or missed scripted live events, incomplete reviews and selected errors in completed reviews. Use `python -m unittest discover -s tests -p test_replay_report.py -v` to check scoring without a running stack. See [measured results](../web-site/src/pages/docs/performance.mdx).

### Sequential groups

For two groups on the same services, including the desk camera and question timeline, run separately.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -ProductionEnvironment -Students 2 -Questions 30 -ChunkSeconds 60 -AdaptiveFrames -PaperActivity -Cohorts 2 -CooldownSeconds 5
```

Use the `live coverage` line to distinguish server-directed pauses, busy clients and HTTP 429 responses. The test still checks answer revisions, scores, recovered uploads, clip contents and observation isolation when requests are refused. It fails on any refusal, busy camera skip or adaptive schedule below one frame per two seconds for any participant. A pass allows intentional pauses. Compare the client timings with the Core and AI snapshots. The negative upload checks intentionally generate 404 and 409 responses. See [method and results](../web-site/reference/performance.md).
