# <picture><source media="(prefers-color-scheme: dark)" srcset="monitor/public/logo-dark.svg"><img src="web-site/public/favicon.svg" width="34" height="34" alt=""></picture> ExamGuardian

**ExamGuardian is an open-source platform for running and supervising online exams.** A teacher sets up an exam in a browser. Students take it in a desktop app. The school or university hosts the system and keeps the recordings on its own servers.

[**Visit website**](https://andbriha.github.io/ExamGuardian/) · [Why & limits](web-site/src/pages/why.mdx) · [Data & privacy](web-site/src/pages/docs/privacy.mdx) · [Teacher guide](web-site/src/pages/guide/index.mdx) · [Install the system](web-site/src/pages/start/index.mdx)

## What does an exam look like?

Imagine an English listening exam. The teacher uploads an audio clip, adds multiple-choice questions and asks students to write a short summary.

| Stage | Student | Teacher |
| --- | --- | --- |
| Before the exam | Signs in, reads the rules and checks the devices listed on the exam card. | Chooses a group, a start time and a proctoring profile. |
| During the exam | Plays the clip and answers questions. The app saves drafts and follows the recording agreement. | Checks progress, connections and any observations. |
| After an interruption | Keeps the app open to reconnect. After a restart, requests permission to continue. | Reviews restart requests and decides whether to allow continuation. |
| After the exam | Submits answers for grading. | Grades written answers, reviews flagged moments and exports approved results. |

**The teacher makes the final decision.** For example, a student looking down might be writing on paper. The teacher can check the recording and the exam rules before deciding what happened. The academic score and the decision about exam integrity are recorded separately.

## How much supervision does an exam need?

| Profile | Entry | Recording |
| --- | --- | --- |
| **Light** | Account only | No video or sound |
| **Standard** | Account only, no profile photo | One silent camera with automated observations |
| **Verified** (default) | Photo and speech checks with an examiner fallback | Camera, microphone and screen with periodic face checks |

Teachers can [customize the checks](web-site/src/pages/guide/index.mdx#choose-the-least-intrusive-setup-that-fits-the-task), including adding a desk camera for written work. Students see their requirements before starting. Automated observations go to the teacher without covering questions or stopping listening exercises.

## How many students can take an exam together?

**Rehearse before relying on live alerts.** In ten-minute Docker tests on one CPU host, all answers and recordings arrived. With 30 simulated students the teacher saw all 213 scripted visual events. At 50, the journal showed only 157 of 353. Automatic review of the recordings was still running after both exams. [Compare both runs with faces, speech and two cameras](web-site/reference/performance.md#ten-minutes-with-faces-speech-and-two-cameras).

[See the test results](#classroom-test-results) · [See how interruptions are handled](#what-if-something-goes-wrong)

## Can students use paper?

The teacher can allow paper and require a second camera. Students check both views before starting. The teacher can compare the desk, face and screen recordings at the same moment. Optional analysis highlights possible phones for human review.

**Experimental gaze estimates** are off by default. A student can skip calibration. When enabled and calibrated, the teacher can compare the face video with a rough gaze area, even without screen recording. Looking down does not establish what the student was doing. Gaze estimates never change a grade or close an attempt.

A phone can be missed, and an ordinary object can be flagged by mistake. [Camera setup and detection tests](web-site/reference/desk-camera.md) explain what to check.

## What if something goes wrong?

| Situation | What happens |
|---|---|
| The internet drops but the app stays open | The app keeps a local answer draft and queues clips locally with backoff and jitter. Near the deadline, the exam's frozen reconnection policy applies: **Strict** (server-saved answers only), **Balanced** (edits received within five minutes can be reviewed later, with an unverified-time warning), or **Lenient** (one 1–15 min teacher-approved extension). |
| The computer loses power or the app closes | The student can explain the interruption and attach a photo. The teacher can approve continuation or close access to that exam. If the deadline passes before the teacher responds, Core preserves and scores server-saved answers into `UnderReview` instead of discarding them. |
| A recording arrives late or has a technical gap | The teacher sees incomplete delivery after submission and can accept a documented technical gap (`AcceptedWithGap`) with a written reason. Once a final verdict (`Accepted`, `Rejected`, `Retake`) is recorded, late evidence is logged in history (`LateEvidenceReceived`) without silently reopening the grade. |
| The camera shows no face or more than one | Sliding-window live checks and VFR-accurate background recording review flag intervals for human inspection. The teacher checks the recording alongside the student’s explanation. |

[Read the recovery tests](web-site/reference/performance.md#back-to-back-exams-and-recovery) · [See what AI can detect](Inference/OBSERVATION_WORKFLOW.md)

## What does the teacher see afterwards?

Choose a group and an exam to see **50 students per page**, including students who never started. The latest attempt appears first, even if it is unfinished. Search by name or login, show only attempts awaiting a decision, or open an earlier recording.

The totals describe the whole group. Download the group CSV for internal review, including unconfirmed results. For an LMS, use the separate [approved-grade CSV](web-site/src/pages/guide/index.mdx#6-export-approved-grades-to-an-lms). The gradebook must be able to match usernames and import scores on a 0–100 scale.

## Where should I start?

| I want to… | Start here | Then check |
| --- | --- | --- |
| Run the server | [Installation and configuration](web-site/src/pages/start/index.mdx) | [Startup diagnostics](web-site/src/pages/docs/diagnostics.mdx) |
| Understand the system | [Architecture overview](web-site/src/pages/dev/index.mdx) | [Attempt lifecycle and recovery](web-site/src/pages/docs/08-runtime-view.mdx) |
| Make a change | [Code entry points and tests](web-site/src/pages/docs/code.mdx) | [Open classes and tests](web-site/reference/code-map.md#open-the-implementation) |

## Try it locally

For a development setup, install Docker with Linux containers and Docker Compose, then open PowerShell in the repository root. The first launch needs internet access to download dependencies and model files.

```powershell
./run.ps1 --check
./run.ps1
./run.ps1 --status
```

The launcher prints the local URLs. Wait for the API and AI service to be ready before starting the first attempt. The student app is installed separately. Use `./run.ps1 --stop` to stop the development environment.

[Setup and desktop client instructions](web-site/src/pages/start/index.mdx) · [Deployment and operations](web-site/src/pages/start/index.mdx#production) · [Current capabilities and limits](web-site/src/pages/docs/11-current-contract.mdx)

## Classroom test results

The table covers shorter trials with face and screen recordings, synthetic frames and silent audio. The 10–20 student trials used an earlier single-worker configuration. The last two used four CPU workers and adaptive sampling.

| Students at once | What we observed |
|---|---|
| 10 | In a one-minute run, all 40 camera and screen clips matched the originals. One arrived after a retry. |
| 15 | In 30 seconds, the system processed all 450 scheduled camera frames. The test also verified 1,500 answers and 60 clips. |
| 20 | At the same camera rate, the system processed 547 of 600 frames. All 80 clips arrived, but live monitoring missed 53 samples. |
| 30 | With four CPU workers and five-second audio batches, all 874 scheduled frames, 900 answers and 120 clips were verified. Each participant had 29–30 frames in 30 seconds. |
| 50 | With [staggered starts](web-site/reference/performance.md#sharing-a-measured-frame-rate), two runs each verified all 750 scheduled frames, 1,500 answers and 200 clips. With queue feedback alone, clients missed 47 of 953 scheduled frames. |

**With a second camera**, 15 simulated students sent 450 live face frames and 90 clips across the face, desk and screen views. All arrived. After the last upload, the test took another 16.68 seconds to finish checking the recordings and analysis. [Compare groups of 5, 10 and 15](web-site/reference/desk-camera.md#classroom-load-with-three-recordings).

These tests used simulated clients on one CPU host. They do not establish a safe class size for a full-length exam with real cameras, microphones and campus Wi-Fi. For a pilot, use the intended devices and exam duration. Check for missed camera samples, delayed answers and gaps in each recording before increasing the group size.

[Compare adaptive and full-rate tests](web-site/reference/performance.md#adaptive-classroom-load)

## What runs where?

| Who uses it | What it does |
|---|---|
| Student desktop app | Shows questions, saves answers and captures only the media enabled for the attempt. |
| Teacher web panel | Manages groups and exams, tracks session status and lets teachers review recordings and results. |
| Exam server | Checks access, controls deadlines, saves answers, calculates scores and records teacher decisions. |
| AI service | Checks identity and analyses camera frames and audio samples for moments worth reviewing. |
| Database and file storage | Keep accounts, attempts and decisions in PostgreSQL, with photos and recordings in file storage. |

## License and branding

The source code is available under the [MIT License](LICENSE). You can use, modify, distribute and sell it, including in commercial products. Third-party components keep their own licenses.

The **ExamGuardian** name and logo identify the original project. The [trademark policy](TRADEMARK.md) explains how to use them when hosting an exam, sharing an installer or publishing a fork.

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

[Detailed code map](web-site/reference/code-map.md) · [Angular development](monitor/README.md) · [Archive performance](web-site/reference/performance.md#archive-queries)

## How the services communicate

The diagram shows the main data paths. In the standard deployment, Nginx routes requests to Core and Inference. The teacher panel periodically asks Core for updates.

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
