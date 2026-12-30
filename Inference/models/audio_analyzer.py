"""Fast per-window speech screening and optional independent confirmation."""
import webrtcvad


class AudioAnalyzer:
    def __init__(self, aggressiveness: int = 2, threshold_seconds: float = 3.0, confirmation=None):
        self.aggressiveness = aggressiveness
        self.threshold_seconds = threshold_seconds
        self.confirmation = confirmation

    def analyze(self, pcm_bytes: bytes, sample_rate: int = 16000) -> dict:
        # WebRTC is stateful. Never carry one student's history into another window.
        vad = webrtcvad.Vad(self.aggressiveness)
        frame_size = sample_rate * 30 // 1000 * 2
        voiced = sum(
            vad.is_speech(pcm_bytes[i:i + frame_size], sample_rate)
            for i in range(0, len(pcm_bytes) - frame_size + 1, frame_size)
        )
        seconds = voiced * 0.03
        candidate = seconds > self.threshold_seconds
        detector = "webrtc"
        if candidate and self.confirmation is not None:
            detector = "webrtc+silero"
            candidate = self.confirmation.confirms(pcm_bytes, sample_rate, self.threshold_seconds)

        return {
            "speech_detected": voiced > 0,
            "speech_seconds": round(seconds, 2),
            "detector": detector,
            "violation": candidate,
            "type": "voice_activity" if candidate else None,
        }
