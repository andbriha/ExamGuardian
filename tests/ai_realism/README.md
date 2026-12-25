# ExamGuardian AI Realism & ExamScript Benchmark (`tests/ai_realism`)

Tag-driven, multi-tier evaluation suite and **ExamScript (`.exam`) DSL** exercising ExamGuardian's full temporal AI lifecycle: pre-exam gate liveness/retry struggles (`visual.check_frame`), camera FOV/tilt optics (`camera_optics.py`), live continuous video & audio (`process_frame`, `process_audio`, `episodes`, `outbox`), post-exam clip review (`inspect_clip`, `PaperReview`), and **8 real-life operational proctoring metrics** (`metrics_real_life.py`).

## Quick start ($0 cost)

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

### 4. Download & Run the Real Open-Licensed Mini-Dataset (`--backend real`, ~35 s)
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.run_real_dataset_eval
Inference/venv/Scripts/python -m tests.ai_realism.examscript tests/ai_realism/playbooks/cohort_5_realistic.exam --use-real-pack --backend real
```
Fetches SHA-256-verified real human webcam videos (`CC-BY-4.0`), real human speech (`Public Domain`), real `CC0` keyboard/cough audio (`ESC-50`), and real phone/laptop photos into `.cache/ai_realism/real_mini_dataset/` (`0 MB` in Git), registers them via `catalog_overlay.json` (preserving true `origin:public_cc0` / `origin:composited` attribution without duplicate alias files), and writes `tests/ai_realism/results/real_mini_dataset/real_eval_report.md`.

### 5. Record Your Own Personal Physical Webcam Pack (~2 min, strictly local)
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.record_my_webcam --persona p01
```

### 6. Register external Hugging Face Dataset or Google Drive clips
```bash
Inference/venv/Scripts/python -m tests.ai_realism.scripts.build_eval_pack ./my_clips \
    --hf-repo <owner>/examguardian-eval-assets --origin public_cc0 --output ./catalog_entries.json
```
Set `EXAMGUARDIAN_HF_REPO=<owner>/examguardian-eval-assets` (and `HF_TOKEN` for private volunteer repos) — clips are downloaded lazily into `.cache/ai_realism/` and verified by SHA-256.
