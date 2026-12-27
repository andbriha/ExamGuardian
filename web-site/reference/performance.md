# ExamGuardian performance and recovery tests

[Project overview](../../README.md) · [Full-rate camera results](#full-rate-camera-processing) · [Recovery tests](#back-to-back-exams-and-recovery) · [Memory](#ai-memory-and-latency) · [Archive queries](#archive-queries)

These are recorded experiments from different stages of development. Each section describes its own settings. For classroom planning, compare the adaptive and full-rate tests. A frame counts as processed when the service handles the request. This tells us about throughput. It cannot tell us whether the model interpreted a real situation correctly.

**Reading the tables.** A p95 of 176 ms means 95% of measured requests finished within 176 ms. HTTP 429 means the service refused a request under load. A skipped tick means the client missed a scheduled sample before sending it. Both reduce live coverage even if every MP4 arrives.

Start with the [ten-minute two-camera replays](#ten-minutes-with-faces-speech-and-two-cameras). Compare smaller cohorts in the [three-stream classroom test](desk-camera.md#classroom-load-with-three-recordings). It runs live requests alongside recorded face and desk analysis. The separate [phone detection comparison](desk-camera.md#cpu-model-comparison) measures how often the detector locates a phone in a photograph.

For a separate deployment and benchmark on accelerated hardware, see [optional GPU hosting](gpu-hosting.md).

## Ten minutes with faces, speech and two cameras

Each configuration had one real-time Docker run per group on an AMD Ryzen 7 7735HS with 16 logical CPUs and 7.57 GiB available to Docker. The services used the CPU, four frame workers, two PyTorch threads, a queue limit of 50, a shared target of 30 frames/s and staggered camera starts. The HTTP driver ran on the same machine. Each cohort started with fresh services and a disposable PostgreSQL database. See [how to run the replay](../../tests/README.md#longer-replay-with-both-cameras-and-audio).

Each participant submitted a 30-answer snapshot every ten seconds and finished after ten minutes. The answer map stayed constant across revisions. Participants alternated between two known scores. The driver compared the teacher's saved answers and the submit result with the expected values. It also downloaded and checked the digest and ordering of every minute of face, desk and simulated screen video. Each file had a unique participant and minute marker.

Live analysis used one outstanding camera request per seat, server pacing and five-second PCM batches. The desk camera was analyzed from recordings. The script repeated two face videos and one recorded speech sample at two volumes. The remaining audio included typing, a cough and silence. The camera alternated between a single face, a ten-second absence, ten seconds with two people and an eight-second phone composite. The desk showed paper, writing, shadow or a phone composite. The screen showed a test pattern.

The driver created fixture admission proofs and separate reference files. Periodic face comparisons ran during the exam. This excludes the lobby, speech transcription, physical Qt clients, browser rendering and campus network conditions. The tests measure repetition under load. They cannot estimate recognition accuracy across different people, camera positions or languages.

### What changed when identity checks left the frame workers?

**For 30 seats, the journal contained all 213 scripted visual events, even with fewer frames overall. At 50 it contained only 157 of 353.** The longest gap fell to five and eleven seconds respectively. All saved answers and all three streams matched their expected contents in both repeats. Neither repeat passed the strict replay check.

The original configuration waited for identity matching in the frame worker. The current multi-worker CPU configuration uses a [bounded comparison queue](../../Inference/core/video/identity.py) and a [dedicated model process](../../Inference/core/video/identity_process.py). Face and desk recordings advance independently. Both slow down when live queues grow. Model weights, event thresholds and one-second recorded sampling stayed the same. These are single runs on a shared host, so the results include normal machine variability.

#### What reached the teacher

| Measure | 30 before | 30 now | 50 before | 50 now |
|---|---:|---:|---:|---:|
| Answers verified | 900 | 900 | 1500 | 1500 |
| Clips downloaded and verified | 900 | 900 | 1500 | 1500 |
| Empty seat | 79/88 | 88/88 | 51/146 | 57/146 |
| Second person | 87/88 | 88/88 | 55/145 | 63/145 |
| Phone in front view | 31/37 | 37/37 | 34/62 | 37/62 |
| Speech | 151/151 | 151/151 | 251/251 | 251/251 |
| Visual events only | 197/213 | 213/213 | 140/353 | 157/353 |
| Visual misses with too few samples | 13 | 0 | 213 | 196 |
| False-positive minutes across the four types | 0 | 0 | 0 | 0 |

At 50 seats the first minute improved from 0/34 visual events to 33/34. The remaining nine minutes accounted for 195 misses. All 196 missed windows had fewer successful frame responses than the event threshold required. With 30 seats all nine first-minute absences were visible. Speech was detected at both volumes. The keyboard and brief cough controls produced no speech flags.

| Measure | 30 before | 30 now | 50 before | 50 now |
|---|---:|---:|---:|---:|
| Seats with at least one match | 30 | 30 | 50 | 50 |
| Fewest matches per seat | 10 | 10 | 6 | 6 |
| Face comparisons | 440 | 469 | 933 | 617 |
| Matches | 333 | 311 | 374 | 398 |
| Inconclusive | 107 | 158 | 559 | 219 |
| Mismatches | 0 | 0 | 0 | 0 |

Each repeat compared the count and presence of a successful match in the examiner API against Inference for every attempt. All 30 and 50 agreed. Peak identity queue occupancy was 29 and 49 attempts. No queue failure or capacity deferral was recorded. The minimum number of matches held steady, though the 30-seat group had fewer successful matches in total. Reusing two portraits does not test resistance to impersonation.

#### How much background work remained

| Measure | 30 before | 30 now | 50 before | 50 now |
|---|---:|---:|---:|---:|
| Pending at final upload | 574 | 536 | 982 | 974 |
| Seconds to checkpoint | 93 | 95 | 91 | 90 |
| Face clips pending at checkpoint | 294 | 180 | 500 | 413 |
| Desk clips pending at checkpoint | 259 | 266 | 462 | 475 |
| Total pending at checkpoint | 553 | 446 | 962 | 888 |
| Completed face reviews at read time | 6 | 120 | 0 | 96 |
| Completed desk reviews at read time | 42 | 34 | 39 | 26 |
| Desk phone flags among reviewed phone clips | 11/11 | 8/8 | 10/10 | 7/7 |

The checkpoint counts pending jobs out of 600 or 1,000. The last three rows use the later download pass. Face review made most of the progress. Desk review finished fewer clips than before in both groups. Among completed clips, all 70 and 57 scripted face events were found. None of the reviewed clean, writing or shadow clips triggered a phone flag. The job queue was discarded with the disposable test stack. A pending clip has no automatic verdict, and the total time to finish all jobs remains unknown.

An intermediate build with isolated identity and little delay between background samples completed more reviews. It left 362 and 766 pending at comparable checkpoints. On 50 seats it caught only 50 of 353 visual events. Prioritizing live traffic recovered 107 events on that workload, at the cost of a longer review backlog.

#### Request timing and resources

| Measure | 30 before | 30 now | 50 before | 50 now |
|---|---:|---:|---:|---:|
| Audio batches processed | 3600 | 3599 | 6000 | 5973 |
| Face frames processed | 12323 | 10170 | 8907 | 9626 |
| Frames per seat | 400–420 | 330–346 | 175–182 | 189–196 |
| Longest camera gap, s | 19 | 5 | 44 | 11 |
| Skipped camera ticks while busy | 3123 | 2372 | 16195 | 16447 |
| Camera request timeouts (HTTP 429) | 55 | 0 | 482 | 90 |
| Peak queue length, limit 50 | 26 | 26 | 46 | 46 |
| Face frame p95, ms | 2202 | 1750 | 4445 | 4042 |
| Audio batch p95, ms | 192 | 1074 | 1316 | 2539 |
| Answer save p95, ms | 509 | 1661 | 2005 | 3257 |
| Clip upload p95 before submission, ms | 2401 | 4901 | 4830 | 7865 |

The updated driver submits at the recording boundary. All 80 attempts reported *Delivered*. The old 50-seat driver waited for responses before submission, which explains the earlier *Partial* results. The change in delivery status cannot be attributed to model isolation. The updated runs saw 10 and 34 HTTP 403 or 503 responses around submission. Logs place them at second 599 for camera images and 595 for the final five-second audio batch. These are separate from the queue timeouts above. The strict check counts both unsuccessful requests and busy ticks.

| Measure | 30 before | 30 now | 50 before | 50 now |
|---|---:|---:|---:|---:|
| Inference memory, peak MiB | 3290 | 3345 | 2841 | 3367 |
| Core memory, peak MiB | 602 | 432 | 445 | 576 |
| PostgreSQL memory, peak MiB | 183 | 164 | 213 | 213 |
| Inference mean CPU, cores | 4.25 | 6.49 | 4.22 | 5.98 |
| Inference anonymous memory, MiB | 2485 → 2583 → 2619 → 2636 → 2656 | 2766 → 2812 → 2816 → 2827 → 2838 | 2535 → 2651 → 2667 → 2671 → 2697 | 2782 → 2833 → 2853 → 2863 → 2862 |

Peaks cover the ten live minutes and exclude final uploads and downloads. The last row gives two-minute medians of anonymous memory. No Inference OOM kills were recorded. Compared with the original runs, camera p95 improved but CPU usage rose, and audio, answer saves and clip uploads took longer. Rehearse the complete workload before choosing a class size.

### Original configuration before isolation

Both groups missed live events and had outstanding reviews. All expected answers and video files were retrievable. The 50-seat run also failed the recording duration check.

### Submission and live sampling

| Measure | 30 seats | 50 seats |
|---|---:|---:|
| Answers verified | 900 | 1500 |
| Clips downloaded and verified | 900 | 1500 |
| Audio batches processed | 3600 | 6000 |
| Face frames processed | 12323 | 8907 |
| Frames per seat | 400–420 | 175–182 |
| Longest camera gap, s | 19 | 44 |
| Skipped camera ticks while busy | 3123 | 16195 |
| Camera request timeouts (HTTP 429) | 55 | 482 |
| Peak queue length, limit 50 | 26 | 46 |
| Face frame p95, ms | 2202 | 4445 |
| Audio batch p95, ms | 192 | 1316 |
| Answer save p95, ms | 509 | 2005 |
| Clip upload p95 before submission, ms | 2401 | 4830 |

**Why all 50 attempts showed partial recordings.** The original driver stopped recording at 600 seconds but waited for the last live AI responses before submitting. PostgreSQL showed attempts lasting 605.77–605.96 seconds. All 1,500 files matched. [Core's coverage check](../../Core/Core/Services/Recordings/RecordingCoverage.cs) correctly detected a gap beyond the three-second tolerance. All 30 attempts in the smaller run showed delivered. The updated replay submits at the recording boundary and collects the outstanding AI responses afterwards. The [Qt submission path](../../Client/src/viewmodels/exam_viewmodel.cpp) already gives submission high priority. This was a driver issue. These HTTP runs do not establish how a physical Qt client behaves at submission.

Frame counts use the capture timestamp, including responses that finished later. Busy ticks are skipped locally because the prior request is still in flight. The server can also deliberately defer a sample. Neither category is an HTTP refusal. Latencies cover successful requests only.

| Minute | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 | 10 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 30 seats | 760 | 1049 | 1269 | 1292 | 1386 | 1336 | 1407 | 1391 | 1256 | 1177 |
| 50 seats | 327 | 659 | 1050 | 966 | 941 | 913 | 964 | 976 | 1019 | 1092 |

### Memory and CPU during the ten minutes

| Measure | 30 seats | 50 seats |
|---|---:|---:|
| Inference memory, peak MiB | 3290 | 2841 |
| Core memory, peak MiB | 602 | 445 |
| PostgreSQL memory, peak MiB | 183 | 213 |
| Inference mean CPU, cores | 4.25 | 4.22 |
| Inference anonymous memory, MiB | 2485 → 2583 → 2619 → 2636 → 2656 | 2535 → 2651 → 2667 → 2671 → 2697 |

Docker was sampled about every 15 seconds. Peaks exclude final uploads and the separate download pass. The last row shows median anonymous memory in successive two-minute windows, measured from the Inference cgroup. File-backed pages varied between runs. The lower Docker reading for 50 seats does not imply that adding seats saves memory. Neither run recorded an Inference OOM kill. Ten minutes cannot establish stability over a full exam or successive classes. During the separate bulk download check, Core reached 1.62 GiB and 1.74 GiB respectively in sampled Docker output. That phase fetched every file with four parallel readers and is different from a single teacher viewing a clip.

### Teacher-visible live observations

| Measure | 30 seats | 50 seats |
|---|---:|---:|
| Empty seat | 79/88 | 51/146 |
| Second person | 87/88 | 55/145 |
| Phone in front view | 31/37 | 34/62 |
| Speech | 151/151 | 251/251 |
| Visual events only | 197/213 | 140/353 |
| Visual misses with too few samples | 13 | 213 |
| False-positive minutes across the four types | 0 | 0 |

During minute one the 30-seat run missed all nine absences. The 50-seat run missed all 34 scripted visual events that minute. At 50, all 213 missed visual windows across the exam contained fewer processed frames than required by the event rules. Speech was flagged in both volume settings. None of the 149 and 249 negative audio minutes respectively produced a voice alert. The exercise did not test transcription or speaker identification.

### Periodic identity checks

| Measure | 30 seats | 50 seats |
|---|---:|---:|
| Seats with at least one match | 30 | 50 |
| Fewest matches per seat | 10 | 6 |
| Face comparisons | 440 | 933 |
| Matches | 333 | 374 |
| Inconclusive | 107 | 559 |
| Mismatches | 0 | 0 |

An inconclusive check is an attempted comparison with neither a match nor a mismatch. The pipeline can retry. Each participant had a matching reference. These runs do not test identity substitution.

### Recorded review progress

| Measure | 30 seats | 50 seats |
|---|---:|---:|
| Pending at final upload | 574 | 982 |
| Seconds to checkpoint | 93 | 91 |
| Face clips pending at checkpoint | 294 | 500 |
| Desk clips pending at checkpoint | 259 | 462 |
| Total pending at checkpoint | 553 | 962 |
| Desk phone flags among reviewed phone clips | 11/11 | 10/10 |
| Completed face reviews at read time | 6 | 0 |
| Completed desk reviews at read time | 42 | 39 |

The checkpoint starts after delivery finalization and the identity snapshot. The teacher API reads clip lists in batches during the download pass. Those later totals may include jobs completed since the checkpoint.

### Why a recording can arrive before its analysis

A live phone alert needs at least three detections. A face alert normally needs four. If too few images land in the event window, the detector cannot meet the threshold. A score counts one event when its episode starts inside the scripted interval. Extra-person and multiple-face alerts for the same incident count once. A voice episode is timed by its first triggered window, allowing up to five seconds after the ten-second sound ends. A false-positive minute has an alert of a given type with no scripted event of that type that minute. A missed alert is missing information.

In the original implementation many first checks coincided. [Identity comparison](../../Inference/models/identity_analyzer.py) held one shared lock while [the frame pipeline](../../Inference/core/video/pipeline.py) waited for a result. Several frame workers could therefore be occupied by one serialized operation. In both trials the queue limit exceeded the peak waiting count. The five-second wait expired. Increasing queue length alone would not prevent these refusals. The tests did not isolate the cost of each model.

The original [recording review](../../Inference/core/recording_review.py) processed one clip at a time. It checked desk clips first within a batch and yielded for up to 250 ms per sample while live work is waiting. Each minute adds two one-minute camera clips per student. Screen files are verified separately. Delivery confirms that a teacher can retrieve a file. Unfinished review means the teacher may still need to watch it manually.

### Controls after correcting the submission clock

In a four-minute, two-seat control all 60 answers and 24 files matched. Both attempts reported delivered. All nine scripted live events were visible, including one phone in the front view. The review queue was empty at the 16-second checkpoint. Both desk phone clips were flagged and the writing loops produced 24 change markers, with none on the clean or shadow controls. Three camera ticks were skipped while a prior request was busy. The strict test reports that loss even though it caught every scripted event.

A separate two-minute repeat with 50 seats verified 1,500 answers and all 300 files. All 50 attempts reported delivered. PostgreSQL measured 120.16–120.53 seconds for 120 seconds of footage. This repeat checks the submission fix only. It does not replace the ten-minute results.

The repeat also exposed an end-of-attempt race. Fifteen camera requests for seconds 118–119 and 24 audio requests for the last five-second batch returned HTTP 403 or 503 around submission. Those responses are not confirmed live coverage. There were also 296 camera queue timeouts. The journal contained 6 of 70 scripted visual events and all 51 speech windows. All scripted speech occurred earlier in each minute. Full file delivery cannot guarantee live analysis of the last seconds.

### Submission-boundary drain and timestamped receipts

[Core's internal session endpoint](../../Core/Core/Controllers/Internal/InternalController.cs) now permits a bounded ten-second drain after submission or deadline strictly for captures stamped before `EndTime` or `DeadlineUtc` (never for proctor-terminated or interrupted attempts), and accepts monotonic `observedAt <= EndTime` receipts for camera and audio channels alongside identity checks. [Inference](../../Inference/api/auth.py) forwards the capture second during session validation and the Core-issued `serverTimeUtc` with each analysis receipt.

The ten-minute tables above remain from the run before this fix. Three follow-up Docker replays on the same four-worker CPU profile (`INFERENCE_CPU_THREADS=2`, `INFERENCE_FRAME_WORKERS=4`, `INFERENCE_FRAME_BUDGET_FPS=30`, `INFERENCE_STAGGER_CAMERA_START=true`, queue limit 50) verified the submission boundary:

| Replay | Answers | Clips | Audio batches | Frames processed | HTTP 403 / 503 | HTTP 429 | Busy ticks | Longest gap | Live events | Identity receipts | Delivery |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 2 seats, 1 min | 60/60 | 6/6 | 24/24 | 117 | 0 / 0 | 0 | 0 | 2 s | 2/2 | 2/2 | 2 Delivered |
| 30 seats, 2 min | 900/900 | 180/180 | 720/720 | 3,171 | 0 / 0 | 0 | 9 | 2 s | 74/74 | 30/30 | 30 Delivered |
| 50 seats, 2 min | 1,500/1,500 | 300/300 | 1,200/1,200 | 2,928 | 0 / 0 | 0 | 405 | 4 s | 121/121 | 50/50 | 50 Delivered |

In all three runs, every final camera frame and final five-second audio batch still in flight at submission completed with HTTP 200 and zero outbox failures (`1` frame + `1` audio at 2 seats; `14` + `6` at 30 seats; `10` + `20` at 50 seats). The two-seat control passed the strict check (`exit 0`, zero pending reviews). The 30- and 50-seat two-minute runs still finished with busy ticks and unfinished background desk reviews (`36` and `80` desk clips pending at the 94-second checkpoint), as expected on this CPU-only host, and do not replace ten-minute sustained capacity tests.

### Rechecking saved examples after the exam

One saved clip from each of the 11 distinct camera scripts in the 30-seat test was processed separately on the idle host. Each clip was sampled 60 times. A face clip took 0.91–1.02 s and a desk clip took 4.48–4.70 s, excluding initialization.

| Saved example | Result |
|---|---|
| Empty seat and second face | Both portraits yielded the expected 10–20 s absence and 25–35 s second-face intervals in the respective clips. Both single-face controls were clear. |
| Phone in the front view | Recorded front-camera review checks faces and image quality only. The phone did not produce a recorded flag. A teacher can still see it in the file. |
| Phone on the desk | The full 60 seconds were flagged. No phone appeared in the results for the other three desk scripts. |
| Paper | The writing loop produced 12 change markers. Clean paper and the shadow loop each produced zero. These markers locate changes, without reading the answer. |

These examples confirm what the recorded pipeline checks. They do not establish that all pending jobs would produce the same results. The temporary services and pending jobs were removed after verification. The test did not measure time to drain the entire queue.

## Adaptive classroom load

### Four CPU workers

A 16-logical-CPU Docker host with 7.57 GiB available to Docker ran one 30-second trial per row. The [runner](../../tests/README.md#classroom-capacity) starts disposable Core, PostgreSQL and Inference containers. Set `INFERENCE_FRAME_WORKERS=4` and `INFERENCE_CPU_THREADS=2`. Use `-QueueLimit 50 -AdaptiveFrames -Questions 30 -ChunkSeconds 15`. Add `-QtAudio` for five-second PCM batches. Without this switch the test alternates one- and two-second batches across students.

| Students | Audio batch | Processed / scheduled | Busy | Min–max per student | Longest gap | Jain index | Frame p95 | Audio p95 |
|---:|---|---:|---:|---:|---:|---:|---:|---:|
| 30 | 5 s | 874 / 874 | 0 | 29–30 | 2 s | 0.9999 | 249 ms | 79 ms |
| 50 | 5 s | 906 / 953 | 47 | 17–20 | 3 s | 0.9983 | 1,012 ms | 621 ms |
| 30 | 1–2 s | 846 / 868 | 22 | 28–29 | 2 s | 0.9998 | 400 ms | 472 ms |
| 50 | 1–2 s | 813 / 994 | 181 | 14–19 | 4 s | 0.9937 | 1,740 ms | 1,912 ms |

Only the 30-person trial with five-second audio passed every assertion. All four trials had zero HTTP 429s and verified all answers, clips, previews and missing-face events. The other three failed on busy ticks. The Jain index measures how evenly successful frames are distributed. An index close to 1 can coexist with poor coverage. Check the minimum and longest gap first.

At 50 students under the original audio stress profile, the earlier configuration processed 240 frames and the least observed student had two. The new profile processed 813 frames with a minimum of 14. This comparison changes the queue limit as well as the execution model. It does not attribute the speedup to a single change. Docker sampled about 2.1 GiB for the Inference container with four detector processes. The API process RSS alone excludes them.

The fixtures use test patterns, silence, simulated HTTP clients and a temporary PostgreSQL data directory in memory. They bypass admission. An independent comparison on 92 local images and video frames gave identical YOLO classes, person counts, returned boxes and confidence scores between the single predictor and the parallel CPU path. This comparison checks implementation consistency. It cannot establish accuracy on a classroom or detect events between samples.

### Sharing a measured frame rate

The optional `INFERENCE_FRAME_BUDGET_FPS=30` setting tells the server to suggest a two-second interval when 31–60 distinct students have used the analysis queue in the last eight seconds. Queue pressure can increase the delay. Two runs of the 50-student Qt audio profile processed 752 and 753 frames. Every participant had 15–16 samples. Both runs missed busy ticks (38 and 48) only in the first two seconds, when the harness also uploads the first video chunks. Neither had server refusals.

The separate `INFERENCE_STAGGER_CAMERA_START=true` switch lets Core ask updated Qt clients with odd attempt IDs to defer the first live frame by one tick. It leaves local recording and the exam clock unchanged. Old clients ignore the hint. The eight-second count is based on admitted requests, so this is a pacing hint, not a guaranteed throughput limit.

When staggering is enabled, Inference also suggests at least two seconds after the first sample. With the complete profile in [the runner instructions](../../tests/README.md#classroom-capacity), an idle-host trial handled 750 of 750 scheduled frames, all 300 audio batches, 1,500 answers and 200 clips. The first 25 students sent a frame immediately and the remaining 25 waited one tick. All 50 had exactly 15 frames. Frame p95 was 620 ms, audio p95 was 374 ms and answer-save p95 was 133 ms. While compiling the Qt application on the same host, another trial still processed 750 frames but missed 92 ticks and had gaps of up to three seconds. Keep build jobs off the exam host.

| Students | Scheduled | Processed | Per student | Busy ticks | Longest gap | Frame p95 | Audio p95 |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 30 | 829 | 829 | 27–29 | 0 | 2 s | 221 ms | 73 ms |
| 50, first run | 750 | 750 | 15 | 0 | 2 s | 620 ms | 374 ms |
| 50, repeat | 750 | 750 | 15 | 0 | 2 s | 666 ms | 597 ms |

All three idle-host checks passed with the same settings. Each checked the complete set of answers, recordings and missing-face observations. The two-second spacing intentionally trades temporal detail for more predictable coverage. A phone visible for less than the gap can escape live analysis.

### Fixed two-second comparison

With `-FrameInterval 2` instead of `-AdaptiveFrames`, the 50 simulated students started on alternating seconds. Each received exactly 15 processed frames. All 750 arrived with a p95 of 394 ms. The test verified all 300 audio uploads, 1,500 answers and 200 clips. A fixed schedule can miss brief events between frames. Starting every client simultaneously may give a different result.

### Face disappearance and return

A separate four-worker trial used `-Students 30 -Questions 30 -ChunkSeconds 15 -FaceTransitions -QtAudio -QueueLimit 50` in place of adaptive sampling. Each simulated camera showed a sample portrait on a distinct background, removed it for five seconds and brought it back. The service processed 900 of 900 frames. The test verified one missing-face episode per participant, the capture timestamp, the full-size evidence image and closure after the face returned. Frame p95 was 522 ms. No student identity comparison was tested.

### Single-worker baseline

**Start with a small rehearsal.** A group of 20 passed this short adaptive run. At 30, requests began to queue for longer than a second and some were refused. At 50, a student with no face visible did not generate the expected live observation. All four groups retained their answers and recordings. A quiet monitor can still mean poor coverage.

### What reached the teacher

Each participant had 30 questions and 30 seconds of traffic. Every second offered one opportunity to sample each camera. The server can recommend a longer interval for the next frame. A busy client skips a scheduled tick when the previous frame is still in flight. A refusal is an HTTP 429 response. These are separate counts.

| Students | Possible | Deferred by design | Scheduled | Processed | Busy | Refused | Fewest processed per student | Audio refused / sent |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 10 | 300 | 95 | 205 | 205 | 0 | 0 | 18 | 0 / 225 |
| 20 | 600 | 183 | 417 | 417 | 0 | 0 | 19 | 0 / 450 |
| 30 | 900 | 465 | 435 | 386 | 36 | 13 | 10 | 1 / 675 |
| 50 | 1,500 | 703 | 797 | 240 | 324 | 233 | 2 | 87 / 1,125 |

**10 and 20 passed. 30 and 50 failed.** At 30, the camera queue reached its limit of 16, the 95th percentile wait was 1,168 ms and the slot was occupied for 108 ms at p95. At 50, each participant had only 2–7 processed frames. A missing-face episode needs repeated observations. The 50-person test failed during the live evidence check, before it could verify every preview or finish checking observation delivery. Recorded review still found intervals for inspection on the archived camera clips. Increasing queue length alone would allow more stale frames to wait.

### What reached storage

| Students | Verified answer values | Verified clips | Save p95 | Upload p95 | Frame p95 | Audio p95 |
|---:|---:|---:|---:|---:|---:|---:|
| 10 | 300 | 40 | 263 ms | 513 ms | 580 ms | 220 ms |
| 20 | 600 | 80 | 43 ms | 168 ms | 555 ms | 74 ms |
| 30 | 900 | 120 | 116 ms | 331 ms | 1,270 ms | 170 ms |
| 50 | 1,500 | 200 | 105 ms | 1,131 ms | 3,173 ms | 541 ms |

These are client timings for successful requests, excluding the delayed upload, deliberate retries and negative checks. The 10-person group sent synchronized batches. Larger groups spread requests across each second, which helps explain the lower save latency at 20. Every participant saved the same answer map three times with increasing revisions before submitting it. The test checked receipt revisions, final scores and stored answers. It delayed one screen clip until after submission, then compared the downloaded files byte for byte. The synthetic clips used about 2.2 MiB per student for 30 seconds. For real storage planning, measure the sum of the enabled streams on actual devices over a representative exam.

### Resource samples

| Students | Inference CPU / MiB | Core CPU / MiB | PostgreSQL CPU / MiB |
|---:|---:|---:|---:|
| 10 | 115% / 1,126 | 283% / 282 | 63% / 199 |
| 20 | 212% / 856 | 251% / 293 | 47% / 133 |
| 30 | 219% / 862 | 317% / 338 | 9% / 156 |
| 50 | 213% / 879 | 660% / 414 | 58% / 214 |

Each cell gives the highest observed Docker CPU and memory readings, which can occur at different times. There were only 5–7 samples per run, including post-submission checks. Short spikes can be missed. CPU is expressed relative to a single logical processor. Docker memory and process RSS account for shared files and caches differently.

### How to reproduce

Use the [classroom commands](../../tests/README.md#classroom-capacity) on a disposable Docker host. These runs used an AMD Ryzen 7 7735HS, 16 logical processors, a 7.57 GiB Docker limit, CPU inference with two PyTorch threads, a queue limit of 16 and PostgreSQL 16 on temporary memory-backed storage. Each group used fresh containers and the production Core configuration with test admission credentials. The client sends synthetic 640 × 360 face-free frames and silent PCM chunks directly to Inference. It uploads pre-generated 320 × 180 MP4 test patterns for camera and screen, in two 15-second chunks per stream.

This exercises real analysis, recording review, API writes and teacher reads. It excludes Qt capture, simultaneous biometric admission, periodic face matching, speech transcription, the public proxy, campus networking and persistent database disk latency. The tables show one run per size. A repeat with ten participants processed 206 of 206 scheduled frames, verified all 300 answers and matched all 40 recordings. Short runs cannot predict full-exam capacity. Repeat with real students and the intended deployment before setting a class limit.

### Two cameras across consecutive groups

Two groups of two ran back to back without restarting Core, Inference or PostgreSQL. Each attempt had 30 questions, two minutes of live traffic, camera and screen recordings, and two 60-second desk clips. A simulated sheet showed strokes at different times for the two participants. The test checked the change intervals and the matching timeline inputs separately. Other contract checks ran during part of the first group, so these timings should not be used to compare group speeds. It did not read handwriting or exercise the Angular player.

| Group | Frames | Audio chunks | Saved values | Clips | Final upload to completed clip checks | AI process RSS after 5 s idle |
|---|---:|---:|---:|---:|---:|---:|
| First | 240 / 240 | 180 / 180 | 60 | 12 | 3.59 s | 1,435.5 MiB |
| Second | 240 / 240 | 180 / 180 | 60 | 12 | 5.19 s | 1,427.3 MiB |

The test withheld one desk clip per group until the attempt was marked partial. Both became delivered after the missing file arrived. The next group could not access the first group's evidence. The test downloaded all four attempts' previews, evidence images and 24 clips again and compared their hashes. No camera tick was skipped or deferred. Neither audio nor camera requests were refused. This short run checks continuity across groups. Sustained memory use over a full exam day remains unmeasured.

## Concurrent exams

What happens if one student's screen recording arrives late while the rest of the class submits their answers? In our ten-participant test, **nine attempts showed complete recordings immediately**. The remaining attempt stayed marked as incomplete until the missing clip arrived. All 40 camera and screen clips matched the originals byte for byte after download.

The same automated test checks each participant's saved answers, score, camera preview and AI observation. It also checks that one student cannot read another student's evidence or overwrite a recording with different content.

| Concurrent participants | Camera frames | Audio packets | Verified MP4 clips | Recording delivery after retry |
|---:|---:|---:|---:|---:|
| 2 | 60 | 45 | 8 | 2 of 2 complete |
| 5 | 300 | 240 | 20 | 5 of 5 complete |
| 10 | 600 | 450 | 40 | 10 of 10 complete |

**597 of 600 frame requests finished in under one second** in this ten-participant run. The 95th percentile was 829 ms. The highest sampled AI container memory usage was 1.37 GiB, up from 1.21 GiB in the previous run with the same thread settings.

These short tests ran against the real API, PostgreSQL and AI services using simulated HTTP clients, synthetic video patterns and silent audio. The two-participant run lasted 30 seconds and the larger runs lasted one minute each. Live identity checks, speech recognition accuracy, desktop capture and full-length classroom capacity still need field testing.

### Repeat the test

With Docker Desktop, PowerShell 7, Python, the local Inference image and cached model weights available, run this from the repository root.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 10 -ChunkSeconds 30
```

The runner creates a temporary database and recording storage. See the [test implementation](../../tests/test_two_students.py) for the assertions and the [resource sampler](../../scripts/sample_resources.py) for Docker memory and CPU measurements.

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

For 11–50 simulated participants, the runner staggers capture times across each second. Like the Qt client, it skips a camera tick when the previous frame is still in flight. It reports those skips separately from HTTP 429 responses and fails the coverage check on either. Runs with up to ten clients retain the original synchronized batches.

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

Run `pwsh -NoProfile -File tests/run-core-contracts.ps1` without load options to test recording recovery. The [Core tests](../../tests/test_core_contract.py) send four concurrent copies of a clip, simulate a missing MP4 and verify that only the original content can restore it while its metadata survives.

### Back-to-back exams and recovery

**When the connection drops**, the running desktop client continues recording camera and screen clips to disk. It sends queued clips in sequence when the connection returns. The [Qt queue test](../../Client/tests/upload_queue_test.cpp) takes the receiver offline, queues four clips and verifies that a receipt for a different session cannot clear the final delivery request.

**After a restart**, a student can explain the interruption and attach a photo in the desktop client. The examiner can authorize one continuation of the same attempt or close access to that exam, including unused attempts. The original deadline still applies. An interruption request that has not led to a resumed attempt by then closes access. The [Qt and Core integration test](../../tests/test_native_contract.py) verifies that edits from two client processes survive an approved restart.

**Recorded camera review** runs in the background in the Compose deployment. It samples roughly one frame per second and marks intervals with no face, multiple faces or unclear images. The examiner checks flagged clips alongside the screen recording. An approved interruption can cover a gap between the last server contact and the authorized restart. The examiner must explicitly check the recordings before accepting the result. Missing numbered clips still count as incomplete.

The [two-student integration test](../../tests/test_two_students.py) verified eight synthetic MP4 clips, including a delayed screen upload, and checked that the server required manual review of the flagged camera clips. This checks delivery and review behavior. Detection accuracy with real students and physical power failures still needs a supervised trial.

**Classroom load with recorded camera review enabled.** A 10-student run checked 40 MP4 files. In the first 15-student run, one return-to-camera event arrived one sample late and failed the test. The background worker now yields to live analysis between samples. A repeat with the same assertions processed **450 of 450 live frames, 345 audio requests and 60 MP4 files** across 15 students with 100 questions each. No live camera ticks were skipped. Over 30 seconds of traffic, p95 latency was 344 ms for frames, 62 ms for audio, 52 ms for answer saves and 165 ms for the first 59 uploads. One screen clip was deliberately delayed. These synthetic measurements describe one CPU host and do not guarantee sustained capacity.

**Crash and storage checks.** A Qt test feeds synthetic frames into the real MP4 recorder and exits the process abruptly during the second recording. The completed clip returned to the queue. The unfinished file was unreadable and remained on disk for review. The client rotates clips every 30 seconds and checks for at least 256 MiB of available space before opening each new file. A simulated low-space test verifies that the existing queue stays intact. A missing clip still prevents automatic confirmation of complete delivery.

**Two devices and expired deadlines.** The [Core tests](../../tests/test_core_contract.py) start two independent logins for one student concurrently. Only one gets control. An approved restart belongs to the login that requested it. The [native client tests](../../tests/test_native_contract.py) simulate a failed authorization refresh and a separate outage through an accelerated deadline. The client reconnects without opening a second attempt, and late edits cannot replace the answers saved before the deadline.

On resume, the client compares each local edit with the last known server answers and the current attempt. Independent changes are combined. If both copies changed the same answer differently, the server choice stays selected and the exam screen marks the local alternative for review. Older drafts lack a baseline, so differing choices also require review.

The desktop client keeps a local draft until Core confirms the attempt ID and the latest answers. Rapid edits are combined while a save is in progress. The five-second timer retries unconfirmed changes and skips unchanged answers after confirmation. Heartbeats continue independently.

The [Qt answer tests](../../Client/tests/answer_sync_test.cpp) interrupt a response mid-transfer, replay a draft after restarting the sync component and deliver an old acknowledgement during a new attempt. They also check that a damaged draft leaves the server answers intact. A local draft cannot extend an exam deadline. Core grades the answers it received in time.

**30 attempts across three groups of ten** ran on the same API, Inference and PostgreSQL containers. Each group took a one-minute synthetic exam with 100 questions and a 20-second pause after submission. Across the three groups, the test checked 3,000 answers, 1,800 frames and 1,350 audio packets. After the last group finished, it downloaded **all 120 MP4 files and 30 previews again** and verified their SHA-256 hashes.

| Group | Frame p95 | Audio p95 | Frames taking at least one second |
|---|---:|---:|---:|
| 1 | 835 ms | 330 ms | 2 of 600 |
| 2 | 864 ms | 322 ms | 4 of 600 |
| 3 | 820 ms | 297 ms | 1 of 600 |

The [restart test](../../tests/test_inference_restart.py) stops the disposable Inference container between captured frames. Core accepts an answer and an MP4 while AI is offline. After restart, the test sends the next frame twice and checks for a single observation with the correct evidence. This exercises a restart of the same container with its state intact.

```powershell
$env:INFERENCE_CPU_THREADS = '2'
pwsh -NoProfile -File tests/run-core-contracts.ps1 -Students 10 -Cohorts 3 -Questions 100 -ChunkSeconds 30 -CooldownSeconds 20
pwsh -NoProfile -File tests/run-core-contracts.ps1 -RestartInference
```

### Confirmed answers after a restart

The [Core recovery test](../../tests/test_core_restart.py) runs two attempts through Nginx with no AI container. It discards the HTTP receipt for a committed save and forcibly restarts Core, then PostgreSQL. The test reads both snapshots, checks the original journal timestamps, compares downloaded video bytes and submits both attempts twice. Delayed or conflicting revisions must return HTTP 409. It uses a temporary database volume and issued test admission tokens. This models process failures while storage remains intact.

In a separate [HTTPS run](../../tests/test_native_contract.py), **50 headless Qt processes** saved two answers each. The runner stopped Core, waited for all processes to report a failed edit and started it again. All 50 ended with their own revision 3 and expected grade. This exercises concurrent recovery of small answer maps. It excludes desktop rendering, camera capture and model inference. See the [reproduction instructions](../../tests/README.md#recovery-tests).

The [Qt upload queue tests](../../Client/tests/upload_queue_test.cpp) also switch accounts during an unacknowledged upload. They verify that the second student starts with a separate queue and the first student's file remains available for retry.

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

## Archive queries

The [archive endpoint](../../Core/Core/Controllers/Reports/ReportArchiveController.cs) was measured on a local Docker deployment with PostgreSQL 16. Synthetic data covered 5,000 students in ten groups and 90,000 finished attempts across six exams. Each student had three attempts per exam. The selected group had 500 students, half awaiting review.

The comparison below uses the same data before and after adding `IX_Sessions_Archive` on exam ID, student ID, start time descending and attempt ID descending. The index used about 5 MiB on this dataset. It adds storage and write work to the database.

| Local HTTP request | Before | With index |
|---|---:|---:|
| Second page, 50 students | 45.5 ms | 20.9 ms |
| Second page, pending decisions only | 78.7 ms | 44.8 ms |
| Four requests in parallel, median | 59.4 ms | 28.7 ms |
| Four requests in parallel, p95 | 75.8 ms | 49.9 ms |

Each single-request figure is the median of 11 calls after warming up the endpoint. The parallel run alternated the two queries over 24 calls with four workers. Checks covered the group totals, filtered count and 150 attempts on each page. Timings include local HTTP and JSON decoding. Browser rendering, simultaneous exam traffic and database writes were outside this test.

The [Core contract tests](../../tests/test_core_contract.py) check paging, search, access and response fields against a disposable database. They verify behaviour and do not recreate this benchmark.
