# ExamGuardian

ExamGuardian helps a teacher run a remote exam, see who needs help and review what happened afterwards. Students take the exam in a desktop app. Teachers use a web browser. The school or university runs the services and stores the recordings on its own infrastructure.

**How many students can take an exam together?** The largest group that passed the full camera workload in our short CPU tests was **15 simulated students at once**. We recommend starting with a small practice exam on your own equipment before scheduling a graded session.

[First practice exam](web-site/src/pages/docs/first-run.mdx) · [Teacher guide](web-site/src/pages/guide/index.mdx) · [Test results](docs/performance.md) · [Repository map](#repository-map)

## Where should I start?

| I want to… | Start here | Then check |
| --- | --- | --- |
| Run the server | [Installation and configuration](web-site/src/pages/start/index.mdx) | [Startup diagnostics](web-site/src/pages/docs/diagnostics.mdx) |
| Understand the system | [Architecture overview](web-site/src/pages/dev/index.mdx) | [Attempt lifecycle and recovery](web-site/src/pages/docs/08-runtime-view.mdx) |
| Make a change | [Code entry points and tests](web-site/src/pages/docs/code.mdx) | [Open classes and tests](docs/code-map.md#open-the-implementation) |

## What happens during an exam?

1. **The teacher prepares the class.** Import a roster, issue logins, register reference photos and set the questions, time limit and rules.
2. **Students check in.** The desktop app checks their equipment and guides them through an identity check.
3. **Students answer questions.** The app saves changes and records the camera and screen. The teacher can see connection status, recent camera images and moments flagged for review.
4. **The teacher checks the context.** Open a flagged moment, compare the camera and screen recordings and record a decision with a reason.
5. **The teacher shares results.** Prepare a group PDF or export approved grades as a CSV file for a compatible learning management system (LMS). The answer score and the teacher’s integrity decision stay separate.

For example, a student might look down to think. A camera observation alone cannot tell the teacher why. It gives the teacher a point in the recording to check before drawing a conclusion.

## Can students use paper?

The teacher can allow paper and require a second camera. Students check both views before starting. The teacher can compare the desk, face and screen recordings at the same moment. Optional analysis highlights possible phones for human review.

**A clear scan cannot rule out phone use.** The default detector located a phone in 59 of 214 [COCO photographs](https://cocodataset.org/#home) labeled with phones. These were general photographs. Accuracy on real exam desks still needs testing. [See camera setup, the scoring method and four detector configurations](docs/desk-camera.md).

## How large a class can I plan for?

The table covers face and screen recordings.

| Students at once | What we observed |
|---|---|
| 10 | In a one-minute run, all 40 camera and screen clips matched the originals. One arrived after a retry. |
| 15 | In 30 seconds, the system processed all 450 scheduled camera frames. The test also verified 1,500 answers and 60 clips. |
| 20 | At the same camera rate, the system processed 547 of 600 frames. All 80 clips arrived, but live monitoring missed 53 samples. |
| 30 | An earlier test processed all scheduled frames only after reducing sampling to once every three seconds. The desktop app normally requests one frame per second. |

**Six groups of 15 ran one after another** without restarting the services. That adds up to 90 attempts with 15 students active at a time.

**With a second camera**, 15 simulated students sent 450 live face frames and 90 clips across the face, desk and screen views. All arrived. After the last upload, the test took another 16.68 seconds to finish checking the recordings and analysis. [Compare groups of 5, 10 and 15](docs/desk-camera.md#classroom-load-with-three-recordings).

These tests used simulated clients on one CPU host. They do not establish a safe class size for a full-length exam with real cameras, microphones and campus Wi-Fi. For a pilot, use the intended devices and exam duration. Check for missed camera samples, delayed answers and gaps in each recording before increasing the group size.

[See the workload, measurements and commands](docs/performance.md#full-rate-camera-processing)

## What if something goes wrong?

| Situation | What happens |
|---|---|
| The internet drops but the app stays open | The app keeps a local answer draft and records clips while capture and disk space are available. It retries delivery after reconnection. Core grades the answers received by the deadline. |
| The computer loses power or the app closes | The student can explain the interruption and attach a photo. The teacher can allow one continuation or close access to that exam. The original deadline still applies. |
| A recording arrives late | The teacher can see incomplete delivery after submission. Late evidence can reopen the review. A delivered file still needs to be checked for a usable image. |
| The camera shows no face or more than one | Background review can flag intervals in uploaded camera clips. The teacher checks the recording alongside the student’s explanation. |

[Read the recovery tests](docs/performance.md#back-to-back-exams-and-recovery) · [See what AI can detect](Inference/OBSERVATION_WORKFLOW.md)

## What does the teacher see afterwards?

Choose a group and an exam to see **50 students per page**, including students who never started. The latest attempt appears first, even if it is unfinished. Search by name or login, show only attempts awaiting a decision, or open an earlier recording.

The totals describe the whole group. Download the group CSV for internal review, including unconfirmed results. For an LMS, use the separate [approved-grade CSV](web-site/src/pages/guide/index.mdx#6-export-approved-grades-to-an-lms). The gradebook must be able to match usernames and import scores on a 0–100 scale.

## What runs where?

| Who uses it | What it does |
|---|---|
| Student desktop app | Shows questions, saves answers and captures camera, microphone and screen data. |
| Teacher web panel | Manages groups and exams, shows recent previews and lets teachers review recordings and results. |
| Exam server | Checks access, controls deadlines, saves answers, calculates scores and records teacher decisions. |
| AI service | Checks identity and analyses camera frames and audio samples for moments worth reviewing. |
| Database and file storage | Keep accounts, attempts and decisions in PostgreSQL, with photos and recordings in file storage. |

## Try it locally

For a development setup, install Docker with Linux containers and Docker Compose, then open PowerShell in the repository root. The first launch needs internet access to download dependencies and model files.

```powershell
./run.ps1 --check
./run.ps1
./run.ps1 --status
```

The launcher prints the local URLs. Wait for the API and AI service to be ready before starting the first attempt. The student app is installed separately. Use `./run.ps1 --stop` to stop the development environment.

[Setup and desktop client instructions](web-site/src/pages/start/index.mdx) · [Deployment and operations](web-site/src/pages/start/index.mdx#production) · [Current capabilities and limits](web-site/src/pages/docs/11-current-contract.mdx)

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

[Detailed code map](docs/code-map.md) · [Angular development](monitor/README.md) · [Archive performance](docs/performance.md#archive-queries)

## How the services communicate

The diagram shows the main data paths. In the standard deployment, Nginx routes requests to Core and Inference. The teacher panel periodically asks Core for updates. A camera preview shows the last received image and can become stale during a connection loss.

```mermaid
flowchart TD
    Student["Student · Qt desktop app"]
    Teacher["Teacher · Angular panel"]
    Gateway["Nginx"]
    Student -->|"Sign-in, answers, recordings, camera and audio samples"| Gateway
    Teacher -->|"Exam setup, monitoring and decisions"| Gateway
    subgraph Host["Institution infrastructure"]
        Gateway -->|"Exam API"| Core["ASP.NET Core"]
        Gateway -->|"Verification and analysis"| AI["Python · FastAPI"]
        AI -->|"Attempt checks and observations"| Core
        Core -->|"Accounts, answers and decisions"| DB[("PostgreSQL")]
        Core -->|"Recordings"| Video[("Video storage")]
        AI --> Images[("Shared photos and evidence")]
        Core --> Images
    end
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

GPU throughput has not been measured. The [classroom results](docs/performance.md#full-rate-camera-processing) were collected on CPU.
