# ExamGuardian AI Realism Benchmark (`tests/ai_realism`)

Tag-driven, multi-tier evaluation suite exercising ExamGuardian's real temporal AI pipelines (`process_frame`, `process_audio`, `episodes.observe`, `outbox.should_emit`, `recording_review.inspect_clip`, and `PaperReview`) without storing media binaries in Git.

## Quick start ($0 cost)

### 1. Tier 0 — Fast CI Suite (offline, < 10 s, no heavy ML weights required)
```bash
python -m unittest tests/ai_realism/test_tier0_realism.py -v
```

### 2. Tier 1 — Real Neural Models (15–30× faster than real-time via virtual clock)
Uses `MediaPipe FaceLandmarker`, `YOLOv8n`, `DeepFace (Facenet512 + Fasnet)`, `WebRTC VAD`, and `PaperReview`:
```bash
Inference/venv/Scripts/python -m tests.ai_realism.runner --backend real --suite all --seed 2026
```
Reports are written to `tests/ai_realism/results/latest_report.json` and `tests/ai_realism/results/latest_report.md` (gitignored).

### 3. Connecting an external Hugging Face Dataset or Google Drive pack
1. Prepare local `.mp4` (15 fps), `.wav` (mono 16 kHz PCM16), and `.jpg` reference clips.
2. Generate verified `catalog.json` entries with SHA-256 digests:
   ```bash
   python -m tests.ai_realism.scripts.build_eval_pack ./my_clips \
       --hf-repo <owner>/examguardian-eval-assets --origin public_cc0 --output ./catalog_entries.json
   ```
3. Upload `./my_clips` to your public or private Hugging Face Dataset repo, set `EXAMGUARDIAN_HF_REPO=<owner>/examguardian-eval-assets` (and `HF_TOKEN` for private volunteer pilot clips), and run `tests.ai_realism.runner`. Assets are cached lazily in `.cache/ai_realism/`.
