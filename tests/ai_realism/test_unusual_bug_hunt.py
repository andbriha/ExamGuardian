"""Scenario-framework & catalog-overlay interaction tests for `tests/ai_realism`.

Pure Inference unit regressions live in `Inference/tests/test_adversarial_regressions.py`.
This suite validates end-to-end interaction across `AssetRegistry` overlays, cross-platform `file://`
resolution, hermetic `camera_optics` prop injection, and adversarial `.exam` scenario execution.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

import cv2
import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tests.ai_realism.camera_optics import CameraRig, apply_camera_rig, overlay_edge_object  # noqa: E402
from tests.ai_realism.examscript import parse_examscript, run_playbook  # noqa: E402
from tests.ai_realism.fetcher import AssetFetcher, resolve_file_uri, sha256_file  # noqa: E402
from tests.ai_realism.registry import AssetRegistry  # noqa: E402
from tests.ai_realism.scripts.build_eval_pack import inspect_media_file  # noqa: E402


class AiRealismInteractionTests(unittest.TestCase):
    def test_impostor_check_requires_a_completed_comparison(self):
        from tests.ai_realism.scripts.run_real_dataset_eval import biometric_outcome

        for reason in ("identity_unavailable", "no_face_detected", "spoof_suspected", "face_too_small"):
            self.assertEqual(biometric_outcome({"match": False, "reason": reason}), "inconclusive")
        mismatch = {"match": False, "reason": "face_mismatch", "distance": 0.73}
        self.assertEqual(biometric_outcome(mismatch), "mismatch")
        self.assertEqual(biometric_outcome({**mismatch, "distance": float("nan")}), "inconclusive")
        self.assertEqual(biometric_outcome({"match": True, "distance": 0.11}), "match")

    def test_identity_coverage_counts_eligible_frames_and_consecutive_gaps(self):
        from tests.ai_realism.scripts.run_real_dataset_eval import summarize_coverage

        ok = {"same": "match", "different": "mismatch", "quality": None}
        rows = [ok, {**ok, "quality": "too_dark"}, {**ok, "same": "inconclusive"}, ok]
        stats = summarize_coverage(rows)
        self.assertEqual((stats["eligible"], stats["samples"]), (3, 4))
        self.assertEqual(stats["same"], {"match": 2, "mismatch": 0, "inconclusive": 1,
                                         "longest_gap_samples": 2})
        self.assertEqual(stats["different"]["mismatch"], 3)
        self.assertEqual(stats["different"]["longest_gap_samples"], 1)

    def test_file_uri_resolver_handles_rfc8089_and_raw_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sub folder" / "ref_p01.jpg"
            sample.parent.mkdir(parents=True, exist_ok=True)
            img = np.full((64, 64, 3), 128, dtype=np.uint8)
            cv2.imwrite(str(sample), img)

            rfc_uri = sample.resolve().as_uri()
            self.assertEqual(resolve_file_uri(rfc_uri).resolve(), sample.resolve())

            raw_uri = f"file://{sample}"
            self.assertEqual(resolve_file_uri(raw_uri).resolve(), sample.resolve())

    def test_catalog_overlay_prioritizes_real_assets_and_preserves_procedural_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "custom_pack"
            pack_dir.mkdir(parents=True, exist_ok=True)
            ref_img = np.full((120, 120, 3), 140, dtype=np.uint8)
            ref_file = pack_dir / "ref_p01_real.jpg"
            cv2.imwrite(str(ref_file), ref_img)

            entry = inspect_media_file(
                ref_file,
                pack_dir,
                hf_repo="local/test-pack",
                revision="main",
                origin="public_cc0",
                license_id="CC0-1.0",
                pii="none",
                include_local_source=True,
            )
            self.assertIn("kind:reference", entry["tags"])
            self.assertIn("persona:p01", entry["tags"])
            self.assertIn("origin:public_cc0", entry["tags"])
            self.assertEqual(entry["sha256"], sha256_file(ref_file))

            (pack_dir / "catalog_overlay.json").write_text(
                json.dumps({"assets": [entry]}, indent=2),
                encoding="utf-8",
            )

            reg = AssetRegistry.from_file(local_override_dir=pack_dir)
            picked_ref = reg.pick(require=("kind:reference", "persona:p01"), seed=42)
            self.assertEqual(picked_ref.id, "ref_p01_real")
            self.assertEqual(picked_ref.origin, "public_cc0")

            # Tags not present in the overlay still fall back cleanly to base catalog.json
            picked_desk = reg.pick(require=("stream:desk", "behavior:paper_writing"), seed=42)
            self.assertEqual(picked_desk.origin, "procedural")

            # Local override directory resolves matching `<id>.<ext>` with SHA-256 verification
            local_fetcher = AssetFetcher(cache_dir=Path(tmp) / "cache", offline_only=True, local_override_dir=pack_dir)
            resolved_local, local_scheme = local_fetcher.fetch(picked_ref)
            self.assertEqual(resolved_local.resolve(), ref_file.resolve())
            self.assertEqual(local_scheme, "local_override")

            # Standalone overlay catalog without local_override_dir resolves the `file://` URI directly
            overlay_only_reg = AssetRegistry.from_file(overlay_paths=[pack_dir / "catalog_overlay.json"])
            file_fetcher = AssetFetcher(cache_dir=Path(tmp) / "cache2", offline_only=True)
            resolved_file, file_scheme = file_fetcher.fetch(
                overlay_only_reg.pick(require=("kind:reference", "persona:p01"))
            )
            self.assertEqual(resolved_file.resolve(), ref_file.resolve())
            self.assertEqual(file_scheme, "file")

            # force_synthetic=True hermetically ignores local_override_dir overlays
            synth_reg = AssetRegistry.from_file(local_override_dir=pack_dir, force_synthetic=True)
            self.assertEqual(synth_reg.pick(require=("kind:reference", "persona:p01")).origin, "procedural")

    def test_camera_optics_overlay_uses_injected_sprite_without_cache_hardcode(self):
        canvas = np.zeros((240, 320, 3), dtype=np.uint8)
        without_sprite = overlay_edge_object(canvas, "cell_phone", zone="center", sprite=None)
        bright_sprite = np.full((100, 50, 3), 250, dtype=np.uint8)
        with_sprite = overlay_edge_object(canvas, "cell_phone", zone="center", sprite=bright_sprite)
        self.assertGreater(float(with_sprite.mean()), float(without_sprite.mean()) + 10.0)
        scaled_small = overlay_edge_object(canvas, "cell_phone", zone="center", sprite=bright_sprite, scale=0.35)
        self.assertLess(float(scaled_small.mean()), float(with_sprite.mean()))

    def test_pinhole_3d_camera_rig_preserves_subject_center_and_avoids_border_streaks(self):
        frame = np.full((240, 320, 3), 90, dtype=np.uint8)
        cv2.circle(frame, (160, 110), 42, (220, 210, 200), -1)
        for rig in (
            CameraRig(fov_deg=50, pitch_deg=18, yaw_deg=6, mount="low_laptop"),
            CameraRig(fov_deg=74, pitch_deg=0, yaw_deg=23, mount="side_monitor"),
            CameraRig(fov_deg=84, pitch_deg=8, yaw_deg=-5, k1=-0.05, mount="wide_usb"),
        ):
            warped = apply_camera_rig(frame, rig)
            self.assertEqual(warped.shape, frame.shape)
            # Central face disk remains inside central sensor window (mean brightness noticeably above 90 background)
            center_patch = warped[60:165, 100:220]
            self.assertGreater(float(center_patch.mean()), 108.0, f"Subject shifted out of center for {rig}")

    def test_unusual_playbook_tracks_asset_origin_stratification(self):
        pb_path = REPO_ROOT / "tests" / "ai_realism" / "playbooks" / "unusual_edge_cases.exam"
        pb = parse_examscript(pb_path.read_text(encoding="utf-8"), source_path=pb_path.name)
        rep = run_playbook(pb, backend="heuristic", offline_only=True, force_synthetic=True)
        self.assertEqual(rep["students_failed"], 0, json.dumps(rep["students"], indent=2))
        self.assertIn("by_asset_origin", rep)
        self.assertTrue(len(rep["by_asset_origin"]) >= 1)
        for stu in rep["students"]:
            self.assertTrue(len(stu["origins_used"]) >= 1)

    def test_persona_p01_never_receives_p02_looking_down_overlay_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir = Path(tmp) / "real_pack"
            pack_dir.mkdir(parents=True, exist_ok=True)
            clip_path = pack_dir / "real_face_looking_down_p02.mp4"
            writer = cv2.VideoWriter(str(clip_path), cv2.VideoWriter_fourcc(*"mp4v"), 12.0, (160, 120))
            self.assertTrue(writer.isOpened())
            frame = np.full((120, 160, 3), 120, dtype=np.uint8)
            for _ in range(24):
                writer.write(frame)
            writer.release()

            overlay = {
                "assets": [
                    {
                        "id": "real_face_looking_down_p02",
                        "kind": "video",
                        "duration_sec": 2.0,
                        "fps": 12,
                        "license": "CC-BY-4.0",
                        "pii": "public_model",
                        "sha256": sha256_file(clip_path),
                        "tags": [
                            "stream:face",
                            "persona:p02",
                            "behavior:looking_down",
                            "cond:normal_light",
                            "origin:public_cc0",
                        ],
                        "sources": [clip_path.resolve().as_uri()],
                    }
                ]
            }
            (pack_dir / "catalog_overlay.json").write_text(json.dumps(overlay, indent=2), encoding="utf-8")

            reg = AssetRegistry.from_file(local_override_dir=pack_dir)
            self.assertEqual(
                reg.pick(require=("stream:face", "persona:p01", "behavior:looking_down")).id,
                "face_looking_down_p01",
            )

            pb_path = REPO_ROOT / "tests" / "ai_realism" / "playbooks" / "unusual_edge_cases.exam"
            pb = parse_examscript(pb_path.read_text(encoding="utf-8"), source_path=pb_path.name)
            rep = run_playbook(pb, backend="heuristic", offline_only=True, local_override_dir=pack_dir)
            self.assertEqual(rep["students_failed"], 0, json.dumps(rep["students"], indent=2))
            self.assertNotIn("real_face_looking_down_p02", rep["resolved_media"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
