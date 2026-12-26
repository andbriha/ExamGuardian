"""Tier-0 CI tests for the ExamGuardian AI Realism Framework (runs in < 10s, $0, offline)."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.ai_realism.examscript import parse_examscript, run_playbook  # noqa: E402
from tests.ai_realism.fetcher import AssetFetcher, resolve_gdrive_url, resolve_hf_url  # noqa: E402
from tests.ai_realism.perturbations import FramePerturbation, apply_frame_perturbation, mix_pcm16_snr  # noqa: E402
from tests.ai_realism.registry import AssetRegistry, MediaAsset  # noqa: E402
from tests.ai_realism.runner import run_suite  # noqa: E402
from tests.ai_realism.scripts.build_eval_pack import inspect_media_file  # noqa: E402


class Tier0AiRealismTests(unittest.TestCase):
    def test_uri_resolvers_and_sha256_integrity_guard(self):
        self.assertEqual(
            resolve_hf_url("hf://datasets/org/exam-pack/face/clip01.mp4@v1.0"),
            "https://huggingface.co/datasets/org/exam-pack/resolve/v1.0/face/clip01.mp4",
        )
        self.assertIn(
            "id=1AbCdEfGhIjKlMnOpQrSt",
            resolve_gdrive_url("gdrive://1AbCdEfGhIjKlMnOpQrSt"),
        )

        with tempfile.TemporaryDirectory() as tmp:
            bad_file = Path(tmp) / "clip.jpg"
            bad_file.write_bytes(b"\xff\xd8\xff\xd9")
            asset = MediaAsset(
                id="tampered",
                kind="image",
                duration_sec=0.0,
                tags=frozenset({"kind:reference"}),
                sources=(f"file://{bad_file}",),
                sha256="0" * 64,
            )
            fetcher = AssetFetcher(cache_dir=Path(tmp) / "cache", offline_only=True)
            with self.assertRaises(RuntimeError):
                fetcher.fetch(asset)

    def test_tag_registry_filters_origins_and_consented_pii(self):
        reg = AssetRegistry.from_file()
        honest = reg.select(require=["stream:face", "behavior:honest_frontal"])
        self.assertGreaterEqual(len(honest), 2)
        no_glasses = reg.select(
            require=["stream:face", "behavior:honest_frontal"],
            exclude=["attr:glasses", "cond:side_camera"],
        )
        for item in no_glasses:
            self.assertNotIn("attr:glasses", item.tags)

        # Verify PII guard blocks consented_volunteer when allow_consented_pii=False
        volunteer = MediaAsset(
            id="vol_01",
            kind="video",
            duration_sec=5.0,
            tags=frozenset({"stream:face", "origin:private_pilot"}),
            sources=("proc://face_clip?persona=p01",),
            pii="consented_volunteer",
        )
        filtered = AssetRegistry([volunteer], catalog_sha256="abc", allow_consented_pii=False)
        self.assertEqual(filtered.select(require=["stream:face"]), [])

    def test_perturbations_hit_exact_quality_thresholds_and_audio_snr(self):
        import numpy as np
        from models.frame_quality import quality_reason

        clean = np.full((240, 320, 3), 130, dtype=np.uint8)
        clean[::8, :] = 180  # sharp edges
        self.assertIsNone(quality_reason(clean))
        self.assertEqual(quality_reason(apply_frame_perturbation(clean, FramePerturbation("too_dark"))), "too_dark")
        self.assertEqual(quality_reason(apply_frame_perturbation(clean, FramePerturbation("too_bright"))), "too_bright")

        sig = (np.sin(np.linspace(0, 200, 3200)) * 12000).astype(np.int16).tobytes()
        noise = (np.cos(np.linspace(0, 500, 1600)) * 4000).astype(np.int16).tobytes()
        mixed = mix_pcm16_snr(sig, noise, snr_db=6.0)
        self.assertEqual(len(mixed), len(sig))

    def test_full_tier0_suite_structured_adversarial_chaos_and_pack_builder(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_json = Path(tmp) / "report.json"
            out_md = Path(tmp) / "report.md"
            report = run_suite(
                backend="heuristic",
                suite="all",
                random_sessions=5,
                seed=2026,
                offline_only=True,
                force_synthetic=True,
                include_load=True,
                load_students=3,
                output_json=out_json,
                output_md=out_md,
            )
            self.assertEqual(report["scenarios_failed"], 0, json.dumps(report["scenarios"], indent=2))
            self.assertEqual(report["scenarios_total"], 10 + 8 + 5)
            self.assertIsNotNone(report["episode_metrics"]["overall"]["episode_recall"])
            self.assertGreaterEqual(report["episode_metrics"]["overall"]["episode_recall"], 0.90)
            self.assertEqual(report["biometric_load"]["errors"], 0)
            self.assertGreater(report["biometric_load"]["identity_checks_executed"], 0)
            self.assertTrue(out_json.is_file())
            self.assertIn("Stratified by Asset Origin", out_md.read_text(encoding="utf-8"))

            # Verify build_eval_pack inspector on a generated procedural clip
            fetcher = AssetFetcher(cache_dir=Path(tmp) / "pack_cache", offline_only=True, force_synthetic=True)
            sample_asset = AssetRegistry.from_file().get("desk_paper_writing_01")
            clip_path, _ = fetcher.fetch(sample_asset)
            entry = inspect_media_file(
                clip_path,
                clip_path.parent,
                hf_repo="demo/examguardian-eval",
                revision="v1",
                origin="public_cc0",
                license_id="CC0-1.0",
                pii="none",
            )
            self.assertEqual(entry["kind"], "video")
            self.assertEqual(len(entry["sha256"]), 64)
            self.assertTrue(entry["sources"][0].startswith("hf://datasets/demo/examguardian-eval/"))

    def test_examscript_dsl_playbooks_and_real_life_proctoring_metrics(self):
        playbooks_dir = REPO_ROOT / "tests" / "ai_realism" / "playbooks"
        with tempfile.TemporaryDirectory() as tmp:
            for pb_name in (
                "cohort_5_realistic.exam",
                "camera_angles_and_blindspots.exam",
                "unusual_edge_cases.exam",
            ):
                pb_path = playbooks_dir / pb_name
                pb = parse_examscript(pb_path.read_text(encoding="utf-8"), source_path=pb_name)
                out_json = Path(tmp) / f"{pb_name}.json"
                out_md = Path(tmp) / f"{pb_name}.md"
                rep = run_playbook(
                    pb,
                    backend="heuristic",
                    offline_only=True,
                    force_synthetic=True,
                    output_json=out_json,
                    output_md=out_md,
                )
                self.assertEqual(rep["students_failed"], 0, json.dumps(rep["students"], indent=2))
                self.assertEqual(rep["gate_mode"], "scripted_pose_and_identity")
                self.assertTrue(rep["resolved_media"])
                for media in rep["resolved_media"].values():
                    self.assertEqual(media["source"], "procedural")
                    self.assertEqual(len(media["sha256"]), 64)
                metrics = rep["real_life_metrics"]
                self.assertEqual(metrics["gate_ux"]["false_gate_lockout_rate"], 0.0)
                self.assertEqual(metrics["teacher_workload"]["honest_messy_clean_pass_rate"], 1.0)
                self.assertEqual(metrics["teacher_workload"]["wasted_honest_blocking_minutes_per_20_students"], 0.0)
                self.assertLessEqual(metrics["teacher_workload"]["wasted_honest_minutes_per_20_students"], 3.5)
                self.assertEqual(metrics["detection_and_timeline_quality"]["unflagged_blindness_ratio"], 0.0)
                if pb_name == "cohort_5_realistic.exam":
                    self.assertEqual(metrics["gate_ux"]["attempts_to_admit"]["max"], 10.0)
                    self.assertEqual(metrics["gate_ux"]["spoof_gate_block_rate"], 1.0)
                    self.assertEqual(metrics["gate_ux"]["guidance_actionability_rate"], 1.0)
                md_text = out_md.read_text(encoding="utf-8")
                self.assertIn("Real-Life Operational Proctoring Metrics", md_text)
                self.assertIn("Stratified by Asset Origin", md_text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
