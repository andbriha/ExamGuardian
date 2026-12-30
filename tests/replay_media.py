"""Labeled classroom inputs from the local realism pack. No downloads."""

import hashlib
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import wave

import cv2

ROOT = Path(__file__).resolve().parents[1] / ".cache/ai_realism/real_mini_dataset"
FACES = ("real_face_honest_p01", "real_face_impostor_p02")
DESKS = ("clean", "writing", "shadow", "phone")
AUDIO = ("speech_clear", "speech_quiet", "noise_keyboard", "noise_cough_brief")
# Half-open intervals in each 60-second clip. Only p01 has a phone composite.
SCENES = (("real_face_missing", 10, 20), ("real_two_people", 25, 35), ("real_face_with_phone_p01", 40, 48))


def face_scene(person, mode, second):
    if mode:
        scene, start, end = SCENES[mode - 1]
        if start <= second < end:
            return scene, second - start
    return FACES[person], second % 12


def profile(student, minute):
    person = student % 2
    phase = student // 2 + minute
    mode = phase % (4 if person == 0 else 3)
    return person, mode, DESKS[(student + minute) % 4], AUDIO[(student + minute) % 4]


class Replay:
    def __init__(self):
        cv2.setNumThreads(1)
        self.frames = {}
        self.clips = {}
        self.audio = {}
        manifest = json.loads((ROOT / "manifest.json").read_text(encoding="utf8"))["generated_files"]
        for name, meta in manifest.items():
            if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != meta["sha256"]:
                raise ValueError(f"Local fixture differs from manifest: {name}")
        for source in AUDIO:
            with wave.open(str(ROOT / f"real_{source}.wav"), "rb") as wav:
                if wav.getparams()[:3] != (1, 2, 16000):
                    raise ValueError("Expected PCM16 mono at 16 kHz")
                self.audio[source] = wav.readframes(160000)
                if len(self.audio[source]) != 320000:
                    raise ValueError("Expected ten seconds of audio")
        for scene in (*FACES, *(item[0] for item in SCENES)):
            video = cv2.VideoCapture(str(ROOT / f"{scene}.mp4"))
            try:
                fps = video.get(cv2.CAP_PROP_FPS)
                required = next((end - start for src, start, end in SCENES if src == scene), 12)
                if fps <= 0 or video.get(cv2.CAP_PROP_FRAME_COUNT) < fps * required:
                    raise ValueError(f"Short or unreadable video: {scene}")
                for second in range(required):
                    video.set(cv2.CAP_PROP_POS_FRAMES, round(second * fps))
                    ok, image = video.read()
                    if not ok:
                        raise ValueError(scene)
                    encoded, payload = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, 85])
                    if not encoded:
                        raise ValueError(f"Cannot encode {scene} at {second}s")
                    self.frames[scene, second] = payload.tobytes()
            finally:
                video.release()
        self._prepare_clips()

    def _prepare_clips(self):
        api = os.environ["EXAMGUARDIAN_TEST_API_CONTAINER"]
        # Compile one minute per script before the exam clock starts. All video
        # comes from the same source seconds as the sampled live images.
        # Copy only the video fixtures used by this test.
        subprocess.run(["docker", "exec", api, "mkdir", "-p", "/tmp/replay"], check=True)
        sources = [*FACES, *(row[0] for row in SCENES), *("real_desk_paper_" + d for d in DESKS)]
        for source in sources:
            subprocess.run(["docker", "cp", str(ROOT / (source + ".mp4")), api + ":/tmp/replay/"], check=True)

        def encode(*args):
            return subprocess.check_output(
                [
                    "docker",
                    "exec",
                    api,
                    "ffmpeg",
                    "-nostdin",
                    "-loglevel",
                    "error",
                    *args,
                    "-t",
                    "60",
                    "-an",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "ultrafast",
                    "-threads",
                    "4",
                    "-crf",
                    "23",
                    "-movflags",
                    "frag_keyframe+empty_moov",
                    "-f",
                    "mp4",
                    "pipe:1",
                ],
                timeout=90,
            )

        self.clips["screen"] = encode("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=5")
        for desk in DESKS:
            self.clips[desk] = encode("-stream_loop", "-1", "-i", f"/tmp/replay/real_desk_paper_{desk}.mp4")
        for person in range(2):
            for mode in range(4 - person):
                inputs = ["-stream_loop", "-1", "-i", f"/tmp/replay/{FACES[person]}.mp4"]
                if mode:
                    scene, start, end = SCENES[mode - 1]
                    inputs += [
                        "-i",
                        f"/tmp/replay/{scene}.mp4",
                        "-filter_complex",
                        f"[1:v]setpts=PTS-STARTPTS+{start}/TB[insert];"
                        f"[0:v][insert]overlay=enable='gte(t,{start})*lt(t,{end})':eof_action=pass",
                    ]
                self.clips[person, mode] = encode(*inputs)

    def install_references(self, keys):
        # Keep cache entries separate even when test participants use the same portrait.
        ai = os.environ["EXAMGUARDIAN_TEST_AI_CONTAINER"]
        with tempfile.TemporaryDirectory() as folder:
            for i, key in enumerate(keys):
                data = (ROOT / f"ref_real_p0{1 + i % 2}.jpg").read_bytes()
                (Path(folder) / (key + ".jpg")).write_bytes(data + key.encode())
            subprocess.run(["docker", "exec", ai, "mkdir", "-p", "/app/images/references"], check=True)
            subprocess.run(["docker", "cp", folder + "/.", ai + ":/app/images/references/"], check=True)

        # The disposable service requires a valid check-in record as well as a photo.
        seed = """
import json, sys, time
from core.verification.challenges import STATE_PATH
from core.verification_store import state_connection

with state_connection(STATE_PATH, timeout=5) as db:
    db.executemany("INSERT INTO reference_cleanup(id, delete_after) VALUES (?, ?)",
                   [(key, time.time() + 3600) for key in json.load(sys.stdin)])
"""
        subprocess.run(["docker", "exec", "-i", ai, "python", "-c", seed],
                       input=json.dumps(keys), text=True, check=True)

    def frame(self, i, tick):
        person, mode, _, _ = profile(i, tick // 60)
        return self.frames[face_scene(person, mode, tick % 60)]

    def pcm(self, i, tick):
        # Two five-second blocks, followed by silence to allow episode closure.
        _, _, _, source = profile(i, tick // 60)
        offset = tick % 60 - 10 - (i % 4) * 5
        return (
            self.audio[source][offset * 32000 : (offset + 5) * 32000] if offset in (0, 5) else bytes(160000)
        )

    def clip(self, i, minute, stream):
        person, mode, desk, _ = profile(i, minute)
        key = {"camera": (person, mode), "desk": desk, "screen": "screen"}[stream]
        # A unique, valid MP4 free box exposes swaps even for repeated media.
        return self.clips[key] + struct.pack(">I4sII", 16, b"free", i, minute)
