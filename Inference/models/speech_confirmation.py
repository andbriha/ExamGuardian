"""Second opinion on sustained WebRTC candidates. No voiceprint or transcript."""
import hashlib
import logging
from pathlib import Path

import numpy as np

MODEL = Path(__file__).parent / "silero" / "silero_vad.onnx"
DIGEST = "1a153a22f4509e292a94e67d6f9b85e8deb25b4988682b7e174c65279d8788e3"


class SpeechConfirmation:
    def __init__(self):
        import onnxruntime as ort

        graph = MODEL.read_bytes()
        if hashlib.sha256(graph).hexdigest() != DIGEST:
            raise ValueError("Unexpected Silero VAD graph")
        options = ort.SessionOptions()
        options.inter_op_num_threads = options.intra_op_num_threads = 1
        self.session = ort.InferenceSession(graph, options, providers=["CPUExecutionProvider"])

    def confirms(self, pcm, rate, threshold):
        signal = np.frombuffer(pcm, dtype="<i2").astype(np.float32) / 32768
        # Quiet microphones can pass WebRTC but starve the second detector.
        # Only lift its private copy. Bound gain and avoid clipping peaks.
        rms = float(np.sqrt(np.mean(signal * signal)))
        if 0 < rms < .08:
            gain = min(8., .08 / rms, 1. / float(np.max(np.abs(signal))))
            signal *= gain
        if rate > 16000:
            factor = rate // 16000
            signal = signal[:len(signal) // factor * factor].reshape(-1, factor).mean(axis=1)
            rate = 16000
        # The graph consumes 32 ms plus 4 ms of left context. Recurrent state
        # belongs to this window only, even when sessions run concurrently.
        step, context = rate * 32 // 1000, rate * 4 // 1000
        samples = np.pad(signal, (context, 0))
        state = np.zeros((2, 1, 128), dtype=np.float32)
        sr = np.array(rate, dtype=np.int64)
        voiced = 0
        for end in range(step, len(signal) + 1, step):
            frame = samples[None, end - step:end + context]
            score, state = self.session.run(None, {"input": frame, "state": state, "sr": sr})
            if score.item() >= 0.5:
                voiced += step
                if voiced > threshold * rate:
                    return True
            if voiced + len(signal) - end <= threshold * rate:
                break
        return False


def load_confirmation():
    if not MODEL.exists():
        logging.warning("WebRTC only. Run download_vad_model.py to enable speech confirmation.")
        return None
    return SpeechConfirmation()
