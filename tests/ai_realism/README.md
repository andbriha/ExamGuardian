# ExamGuardian AI Realism & ExamScript Benchmark (`tests/ai_realism`)

Tag-driven, multi-tier evaluation suite and **ExamScript (`.exam`) DSL** exercising ExamGuardian's full temporal AI lifecycle: pre-exam gate liveness/retry struggles (`visual.check_frame`), camera FOV/tilt optics (`camera_optics.py`), live continuous video & audio (`process_frame`, `process_audio`, `episodes`, `outbox`), post-exam clip review (`inspect_clip`, `PaperReview`), and **simulated operational metrics** (`metrics_real_life.py`).

## Quick start

### 1. Tier 0 — Fast CI Suite (runs `.exam` playbooks + 23 scenarios offline)
```bash
python -m unittest discover -s tests/ai_realism -t . -v
```

### 2. Run an ExamScript (`.exam`) Multi-Student Cohort Playbook
```bash
# Fast heuristic backend:
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/cohort_5_realistic.exam

# Real neural models (MediaPipe + YOLOv8n + Facenet512 + MiniFASNet + WebRTC VAD + PaperReview):
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/cohort_5_realistic.exam --backend real
```
Outputs `tests/ai_realism/results/cohort_report.json` and `tests/ai_realism/results/cohort_report.md`.

### 3. Run Structured / Adversarial / Random-Chaos Fuzzing Suites
```bash
Inference/venv/Scripts/python -m tests.ai_realism.runner --backend real --suite all --seed 2026
```

### 4. Download & Run the Mixed-media regression set and `.exam` playbooks (`--backend real`)
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.run_real_dataset_eval
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/cohort_5_realistic.exam --use-real-pack --backend real
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/camera_angles_and_blindspots.exam --use-real-pack --backend real
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/unusual_edge_cases.exam --use-real-pack --backend real
```
The mixed-media regression set fetches SHA-256-verified media into `.cache/ai_realism/real_mini_dataset/` (`0 MB` in Git), registers 23 real/composited face, glasses, side-camera, audio, and photorealistic A4 desk clips via `catalog_overlay.json` (zero procedural cartoon fallbacks), and writes `tests/ai_realism/results/real_mini_dataset/real_eval_report.md`. Read the `origin` and `source` columns and extra events before interpreting results. A pass confirms the scripted condition and does not measure classroom accuracy. Verify usage rights for each source before redistribution.

### 4b. Autonomous 3D Camera-Geometry Sweep & 6-Student Production Docker Trial (Checkpointed, Zero Webcam Volunteers)
```powershell
pwsh -NoProfile -File tests/run-autonomous-trial.ps1
# Resume from tests/ai_realism/results/autonomous_trial/checkpoint.json if interrupted:
pwsh -NoProfile -File tests/run-autonomous-trial.ps1 -Resume
```
Sweeps 9 pinhole 3D camera rigs (`H = K_rig * R * K_ref^-1`, `FOV 48°..84°`, `pitch -15°..+24°`, `yaw 0°..+23°`, `roll +7°`, eyeglass glare) and 14 smartphone scale/edge-clipping points (`25..210 px`), then runs 6 concurrent virtual students end-to-end over HTTP against disposable Production `Core + Inference + PostgreSQL` containers (`RECORDING_REVIEW=1`), writing `tests/ai_realism/results/autonomous_trial/autonomous_trial_report.md`.

Use `-SkipOpticsSweep` to rerun the cohort only. Choose an even `-ExamSeconds` between 44 and 120. The six-second simulated outage straddles the first clip boundary. The affected HTTP client queues three streams, an answer change and a journal row. Each student's revision 2 must be visible before submission. The report counts missing timed events as misses. A timestamp match does not test the browser player. Admission is fixture-issued after the reference challenge.

### 4c. Replay two synchronized recordings locally

Use two short MP4 clips that begin at the same instant. Keep them outside Git. Install the Inference dependencies and motion models first. Run from the repository root with the local YOLO weights in `Inference/`.

```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.check_paired_replay face.mp4 desk.mp4 --compare --no-phone
```

The two workers process up to the shorter clip's duration (1–180 seconds). The `pairedReplay` line contains the teacher player's two clip descriptors without frames. `--compare` repeats the review without motion and checks that the underlying intervals and paper results are identical. Use `--no-phone` only when the desk recording contains no phone.

Use `--expect-phone` for a positive control. For a stationary sheet, `--no-marks` requires at least one usable comparison and no change marker.

Review the visible page count, hand and head samples, and each interval against the source video. Zero page comparisons means the worker could not compare the paper. A pair of unrelated clips tests the pipeline only. To measure agreement, use simultaneous views of the same writer with manually timed actions. Include pauses, a hand covering a corner, a pen near the image edge and a phone both fully visible and briefly clipped.

### 5. Record Your Own Personal Physical Webcam Pack (~2 min, strictly local)
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.record_my_webcam --persona p01
Inference/venv/Scripts/python -m tests.ai_realism.scripts.evaluate_webcam --persona p01
```

The guided evaluator requires all six original files and checks their hashes before loading the models. It writes `review_p01.json` next to the recordings. ExamScript's `--use-real-pack` selects a different public dataset. Check `resolved_media` for actual file names and hashes, and `object_overlays` for synthetic props. Gate pose and identity are scripted even with real weights.

### 6. Register external Hugging Face Dataset or Google Drive clips
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.build_eval_pack ./my_clips \
    --hf-repo <owner>/examguardian-eval-assets --origin public_cc0 --output ./catalog_entries.json
```
Set `EXAMGUARDIAN_HF_REPO=<owner>/examguardian-eval-assets` (and `HF_TOKEN` for private volunteer repos) — clips are downloaded lazily into `.cache/ai_realism/` and verified by SHA-256.
