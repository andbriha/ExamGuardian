"""Pinned lightweight detectors used only by the paired recording workers."""
import hashlib
from pathlib import Path
import urllib.request

ROOT = Path(__file__).parent / "models" / "motion"
MODELS = {
    "pose.task": (
        "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
        "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a"),
    "palm.onnx": (
        "https://huggingface.co/opencv/palm_detection_mediapipe/resolve/main/palm_detection_mediapipe_2023feb.onnx",
        "78ff51c38496b7fc8b8ebdb6cc8c1abb02fa6c38427c6848254cdaba57fcce7c"),
}


def verified(name, data):
    if hashlib.sha256(data).hexdigest() != MODELS[name][1]:
        raise ValueError(f"Unexpected motion model: {name}")
    return data


if __name__ == "__main__":
    ROOT.mkdir(parents=True, exist_ok=True)
    for name, (url, _) in MODELS.items():
        path = ROOT / name
        if path.exists():
            verified(name, path.read_bytes())
            continue
        with urllib.request.urlopen(url, timeout=60) as response:
            data = verified(name, response.read(12 * 1024 * 1024))
        path.write_bytes(data)
