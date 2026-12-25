"""Validate local curated/AI-generated media clips and emit catalog.json entries for Hugging Face / Google Drive.

Usage example:
  python -m tests.ai_realism.scripts.build_eval_pack ./my_raw_clips \
      --hf-repo andbriha/examguardian-eval-assets --origin public_cc0 --output ./my_catalog_patch.json
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import wave

import cv2

from ..fetcher import sha256_file


def _infer_tags(rel_path: Path, origin: str) -> list[str]:
    lower = "/".join(rel_path.parts).lower()
    is_image = rel_path.suffix.lower() in (".jpg", ".jpeg", ".png")
    tags = [f"origin:{origin}"]

    if is_image and "prop" in lower:
        tags.append("kind:prop")
    elif is_image or "ref" in lower:
        tags.extend(["kind:reference", "stream:face"])
    elif "desk" in lower:
        tags.append("stream:desk")
    elif rel_path.suffix.lower() == ".wav":
        tags.append("stream:audio")
    else:
        tags.append("stream:face")

    for token, mapped_tags in (
        ("p01", ("persona:p01",)),
        ("p02", ("persona:p02",)),
        ("honest", ("behavior:honest_frontal",)),
        ("glasses", ("attr:glasses",)),
        ("side", ("cond:side_camera",)),
        ("looking_away", ("behavior:looking_away",)),
        ("head_turn", ("behavior:looking_away",)),
        ("looking_down", ("behavior:looking_down",)),
        ("missing", ("behavior:face_missing",)),
        ("pen_drop", ("behavior:face_missing",)),
        ("phone", ("object:cell_phone",) if "kind:prop" in tags else ("behavior:phone",)),
        ("book", ("object:book",) if "kind:prop" in tags else ("behavior:book",)),
        ("laptop", ("behavior:laptop",)),
        ("second_person", ("behavior:second_person",)),
        ("two_people", ("behavior:second_person",)),
        ("impostor", ("behavior:impostor_swap", "behavior:honest_frontal")),
        ("photo_spoof", ("behavior:photo_spoof",)),
        ("screen_replay", ("behavior:screen_replay",)),
        ("speech_clear", ("behavior:speech", "speech:clear")),
        ("whisper", ("behavior:speech", "speech:whisper")),
        ("speech_quiet", ("behavior:speech", "speech:whisper")),
        ("speech", ("behavior:speech",)),
        ("keyboard", ("behavior:non_speech_noise", "noise:keyboard")),
        ("cough", ("behavior:non_speech_noise", "noise:cough")),
        ("noise", ("behavior:non_speech_noise",)),
        ("paper_writing", ("behavior:paper_writing",)),
        ("paper_shadow", ("behavior:paper_shadow",)),
        ("paper_clean", ("behavior:paper_clean",)),
    ):
        if token in lower:
            for tag in mapped_tags:
                if tag not in tags:
                    tags.append(tag)
    if "paper" in lower and not any(t.startswith("behavior:paper_") for t in tags):
        tags.append("behavior:paper_clean")
    return sorted(set(tags))


def inspect_media_file(
    path: Path,
    root: Path,
    hf_repo: str,
    revision: str,
    origin: str,
    license_id: str,
    pii: str,
    *,
    include_local_source: bool = False,
) -> dict:
    ext = path.suffix.lower()
    rel = path.relative_to(root)
    rel_posix = rel.as_posix()
    asset_id = rel.with_suffix("").as_posix().replace("/", "_")
    digest = sha256_file(path)
    sources = [f"hf://datasets/{hf_repo}/{rel_posix}@{revision}"]
    if include_local_source:
        sources.append(path.resolve().as_uri())

    if ext == ".mp4":
        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise ValueError(f"Unreadable MP4 file: {path}")
        fps = cap.get(cv2.CAP_PROP_FPS)
        frames = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        cap.release()
        if not math.isfinite(fps) or fps <= 0 or frames <= 0:
            raise ValueError(f"Invalid FPS/frame count in {path}")
        return {
            "id": asset_id,
            "kind": "video",
            "duration_sec": round(frames / fps, 2),
            "fps": round(fps),
            "license": license_id,
            "pii": pii,
            "sha256": digest,
            "tags": _infer_tags(rel, origin),
            "sources": sources,
        }

    if ext == ".wav":
        with wave.open(str(path), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
                raise ValueError(f"{path} must be mono 16-bit PCM WAV at 16000 Hz (ffmpeg -ac 1 -ar 16000)")
            dur = wf.getnframes() / 16000.0
        return {
            "id": asset_id,
            "kind": "audio",
            "duration_sec": round(dur, 2),
            "sample_rate": 16000,
            "license": license_id,
            "pii": pii,
            "sha256": digest,
            "tags": _infer_tags(rel, origin),
            "sources": sources,
        }

    if ext in (".jpg", ".jpeg", ".png"):
        img = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"Unreadable image: {path}")
        return {
            "id": asset_id,
            "kind": "image",
            "duration_sec": 0.0,
            "license": license_id,
            "pii": pii,
            "sha256": digest,
            "tags": _infer_tags(rel, origin),
            "sources": sources,
        }

    raise ValueError(f"Unsupported extension: {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input_dir", type=Path, help="Directory of curated .mp4 / .wav / .jpg clips")
    parser.add_argument("--hf-repo", required=True, help="Target Hugging Face dataset repo (<owner>/<repo>)")
    parser.add_argument("--revision", default="main", help="Git revision or tag on Hugging Face")
    parser.add_argument("--origin", default="public_cc0", choices=("public_cc0", "synthetic_ai", "composited", "private_pilot"))
    parser.add_argument("--license", default="CC0-1.0")
    parser.add_argument("--pii", default="none", choices=("none", "public_model", "consented_volunteer"))
    parser.add_argument(
        "--include-local-source",
        action="store_true",
        help="Include local `file://` URI fallback so clips resolve immediately before uploading to Hugging Face.",
    )
    parser.add_argument("--output", type=Path, required=True, help="Output JSON path with generated asset entries")
    args = parser.parse_args()

    root = args.input_dir.resolve()
    entries = []
    for file_path in sorted(root.rglob("*")):
        if file_path.is_file() and file_path.suffix.lower() in (".mp4", ".wav", ".jpg", ".jpeg", ".png"):
            entries.append(
                inspect_media_file(
                    file_path,
                    root,
                    args.hf_repo,
                    args.revision,
                    args.origin,
                    args.license,
                    args.pii,
                    include_local_source=args.include_local_source,
                )
            )
    if not entries:
        raise SystemExit(f"No media files (.mp4/.wav/.jpg/.png) found in {root}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"assets": entries}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Validated {len(entries)} media asset(s) -> {args.output}")


if __name__ == "__main__":
    main()
