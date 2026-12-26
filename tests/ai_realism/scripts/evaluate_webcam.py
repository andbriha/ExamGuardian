"""Evaluate one guided recording locally, with no substitute clips or external media downloads."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import threading
from unittest.mock import patch

from .record_my_webcam import DEFAULT_OUT, SHOT_LIST


def verified_shots(folder: Path, persona: str) -> list[dict]:
    if not re.fullmatch(r"p[0-9]+", persona):
        raise ValueError("Use an anonymous persona such as p01.")
    manifest = json.loads((folder / "catalog_patch.json").read_text(encoding="utf-8"))
    hashes = {entry["id"]: entry["sha256"] for entry in manifest["assets"]}
    shots = []
    for template, duration, _ in SHOT_LIST:
        path = folder / template.format(persona=persona)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if not path.stat().st_size or hashes.get(path.stem) != digest:
            raise ValueError(f"Empty, changed or unlisted capture: {path.name}")
        shots.append(dict(file=path.name, sha256=digest, seconds=duration))
    return shots


def evaluate(folder: Path, persona: str) -> dict:
    shots = verified_shots(folder, persona)
    # Import the model runtime only after validating all six recordings.
    from .run_real_dataset_eval import _sample_video_1hz, _emitted_types_for_session
    from ..runner import BenchmarkModels
    from ..perturbations import encode_jpeg_bytes
    from core import outbox
    from core.recording_review import inspect_clip
    from core.video.pipeline import process_frame

    with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, INFERENCE_IMAGES_PATH=tmp), \
            patch.object(outbox, "STATE_PATH", Path(tmp) / "observations.sqlite3"):
        refs = Path(tmp) / "references"
        refs.mkdir()
        (refs / "webcam_reference.jpg").write_bytes((folder / shots[0]["file"]).read_bytes())
        models = BenchmarkModels(backend="real")
        try:
            # Maintain one continuous timeline so short actions retain the neutral baseline.
            context = dict(referenceId="webcam_reference", flagHeadMovement=True, allowedObjects=[])
            ts = 0
            for shot in shots[1:-1]:
                frames = _sample_video_1hz(folder / shot["file"])
                if len(frames) != int(shot["seconds"]):
                    raise ValueError(f"Unexpected duration for {shot['file']}")
                shot["start"] = ts
                for frame in frames:
                    process_frame(encode_jpeg_bytes(frame, quality=88), context, 9101, ts,
                                  models.liveness, models.detector, models.identity, models.faces_pool,
                                  sample_interval=1, virtual_now=9_000_000.0 + ts)
                    ts += 1
            desk = shots[-1]
            review = inspect_clip(folder / desk["file"], desk["seconds"], models.liveness,
                                  threading.Event(), desk_detector=models.detector)
            return dict(source="guided_webcam", shots=shots, face_events=_emitted_types_for_session(9101),
                        desk_review=review, sampling_hz=1)
        finally:
            models.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pack-dir", type=Path, default=DEFAULT_OUT)
    parser.add_argument("--persona", default="p01")
    args = parser.parse_args()
    report = evaluate(args.pack_dir, args.persona)
    output = args.pack_dir / f"review_{args.persona}.json"
    output.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(f"Saved guided recording review to {output}")


if __name__ == "__main__":
    main()
