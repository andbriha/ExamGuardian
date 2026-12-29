"""Run from the repository root with python -m tests.ai_realism.scripts.check_audio."""
import argparse
import hashlib
import json
import tempfile
import time
import urllib.request
import wave
import zipfile
from pathlib import Path
from unittest.mock import patch

import numpy as np

from .prepare_real_mini_dataset import _read_resample_16k, ensure_raw_sources
from ..perturbations import mix_pcm16_snr
from ..runtime import REPO_ROOT, outbox
from core.audio.pipeline import process_audio
from core.config import settings
from core.syllable_challenges import PHRASES, score_transcript
from models.audio_analyzer import AudioAnalyzer
from models.speech_confirmation import load_confirmation


def cases():
    files = ensure_raw_sources(audio_only=True)
    def ten(name, gain=1):
        return np.resize(_read_resample_16k(files[name], gain), 160000).tobytes()

    speech = ten("jfk_speech.wav")
    typing = ten("esc50_keyboard_cc0.wav")
    cough = ten("esc50_cough_cc0.wav")
    yield "silence", bytes(320000), False
    yield "continuous typing", typing, False
    yield "repeated cough", cough, False
    yield "brief cough", cough[:32000] + bytes(288000), False
    yield "brief speech", speech[:64000] + bytes(256000), False
    yield "speech", speech, True
    yield "same speech at 20% gain", ten("jfk_speech.wav", .2), True
    yield "speech + typing (+6 dB)", mix_pcm16_snr(speech, typing, 6), True
    yield "speech + typing (0 dB)", mix_pcm16_snr(speech, typing, 0), True
    yield "speech allowed", speech, False


def run_window(analyzer, sid, pcm, allowed, timings):
    for start in range(0, 10, 2):
        chunk = pcm[start * 32000:(start + 2) * 32000]
        before = time.perf_counter()
        process_audio(sid, {"allowSpeech": allowed}, chunk, 16000, start, analyzer, None)
        timings.append(1000 * (time.perf_counter() - before))
    with outbox.connect() as db:
        events = [json.loads(payload) for payload, in db.execute("SELECT payload FROM outbox")]
    return sum(e["examSessionId"] == sid and e["violationType"] == "voice_activity" for e in events)


def check_voice():
    confirmation = load_confirmation()
    if confirmation is None:
        raise RuntimeError("Run python Inference/download_vad_model.py first")
    engines = [AudioAnalyzer(), AudioAnalyzer(confirmation=confirmation)]
    times = [[], []]
    errors = 0
    print("Expected | WebRTC | Dual | 10 s recording (five 2 s chunks)")
    with tempfile.TemporaryDirectory() as tmp, patch.object(outbox, "STATE_PATH", Path(tmp) / "test.db"), \
            patch.object(settings, "live_audio_transcription", False):
        for case, (label, pcm, expected) in enumerate(cases(), start=1):
            counts = [run_window(engine, case * 2 + i, pcm, label == "speech allowed", times[i])
                      for i, engine in enumerate(engines)]
            print(f"{int(expected):8} | {counts[0]:6} | {counts[1]:4} | {label}")
            errors += counts[1] != int(expected)
    for label, samples in zip(("WebRTC", "Dual"), times):
        print(f"{label} per chunk including local persistence, p50/p95 (ms):", np.round(np.percentile(samples, [50, 95]), 2))
    return errors


def check_speakers():
    """FSDD v1.0.10 (CC BY-SA 4.0). Assemble test digits in memory, one speaker per window."""
    archive = REPO_ROOT / ".cache/ai_realism/downloads/fsdd-v1.0.10.zip"
    digest = "c680098f5d2355ba7cc4bd8b0ca9e0a24c00ebe3b4c552208889a4d28d4fbc2b"
    if not archive.exists():
        url = "https://codeload.github.com/Jakobovski/free-spoken-digit-dataset/zip/refs/tags/v1.0.10"
        with urllib.request.urlopen(url, timeout=90) as remote:
            data = remote.read(32 * 1024 * 1024)
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError("Unexpected spoken digit archive")
        archive.parent.mkdir(parents=True, exist_ok=True)
        archive.write_bytes(data)
    if hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        raise ValueError("FSDD archive does not match the pinned release")
    typing = _read_resample_16k(ensure_raw_sources(audio_only=True)["esc50_keyboard_cc0.wav"])
    engines = [AudioAnalyzer(), AudioAnalyzer(confirmation=load_confirmation())]
    failures = 0
    with zipfile.ZipFile(archive) as dataset, tempfile.TemporaryDirectory() as tmp, \
            patch.object(outbox, "STATE_PATH", Path(tmp) / "test.db"), \
            patch.object(settings, "live_audio_transcription", False):
        for index, speaker in enumerate(("george", "jackson", "lucas", "nicolas", "theo", "yweweler")):
            samples = []
            for i in range(32):
                name = f"free-spoken-digit-dataset-1.0.10/recordings/{i % 10}_{speaker}_{i // 10}.wav"
                with dataset.open(name) as file, wave.open(file) as wav:
                    if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth()) != (8000, 1, 2):
                        raise ValueError(name)
                    samples.append(wav.readframes(wav.getnframes()) + bytes(1600))
            raw = np.frombuffer(b"".join(samples), dtype="<i2")[:80000]
            pcm = np.interp(np.arange(160000) / 2, np.arange(len(raw)), raw, right=0).astype("<i2").tobytes()
            results = []
            for mix, audio in enumerate((pcm, mix_pcm16_snr(pcm, typing.tobytes(), 6),
                                         mix_pcm16_snr(pcm, typing.tobytes(), 0))):
                counts = [run_window(engine, 100 + 10 * index + mix * 2 + i, audio, False, [])
                          for i, engine in enumerate(engines)]
                failures += counts[1] != 1
                results.append(counts)
            print(f"FSDD {speaker} [WebRTC, dual] clean, +6 dB, 0 dB: {results}")
    return failures


def check_phrases():
    from models.phoneme_analyzer import get_phoneme_analyzer

    recognizer = get_phoneme_analyzer()
    if not recognizer.available:
        raise RuntimeError("Install the phoneme model to run --phrases")
    folder = REPO_ROOT / "Client/assets/pronunciation"
    syllables = {name: _read_resample_16k(folder / (name + ".wav")) for name in ("MA", "MI", "MU")}
    matched = wrong = recovered = 0
    for phrase in PHRASES:
        # PronunciationPlayer waits 500 ms after each recording, including the last.
        pcm = b"".join(syllables[name].tobytes() + bytes(16000) for name in phrase.split())
        result = recognizer.transcribe(pcm)
        if score_transcript(result, phrase):
            matched += 1
        else:
            print("Unmatched reference:", phrase, result["transcript"])
            # A second diagnostic with trailing silence, as when another
            # microphone packet arrives. Keep the original miss in the report.
            retry = recognizer.transcribe(pcm + bytes(32000))
            recovered += score_transcript(retry, phrase)
            wrong += sum(score_transcript(retry, other) for other in PHRASES if other != phrase)
        wrong += sum(score_transcript(result, other) for other in PHRASES if other != phrase)
    print(f"Bundled prompts recognized: {matched}/{len(PHRASES)}. Recovered with 1s extra context: {recovered}. "
          f"Wrong sequences accepted: {wrong}.")
    print("These are playback controls. They do not measure live speakers or validate liveness.")
    return wrong + len(PHRASES) - matched - recovered


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phrases", action="store_true")
    parser.add_argument("--speakers", action="store_true", help="Report the separate six-speaker diagnostic")
    args = parser.parse_args()
    failures = check_voice()
    if args.speakers:
        failures += check_speakers()
    if args.phrases:
        failures += check_phrases()
    raise SystemExit(int(failures > 0))
