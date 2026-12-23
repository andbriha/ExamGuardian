"""Multi-track exam scenario composer with automatic ground-truth interval generation."""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from pathlib import Path
import wave

import cv2
import numpy as np

from .fetcher import AssetFetcher
from .perturbations import FramePerturbation, apply_frame_perturbation, encode_jpeg_bytes, mix_pcm16_snr
from .registry import AssetRegistry, MediaAsset


@dataclass(frozen=True)
class VideoSegmentSpec:
    duration_sec: float
    require_tags: tuple[str, ...]
    exclude_tags: tuple[str, ...] = ()
    truth_types: tuple[str, ...] = ()
    perturbation: FramePerturbation = FramePerturbation("none")
    freeze_frame: bool = False
    drop_network: bool = False


@dataclass(frozen=True)
class AudioSegmentSpec:
    start_sec: float
    duration_sec: float
    require_tags: tuple[str, ...]
    truth_types: tuple[str, ...] = ()
    snr_db: float | None = None
    drop_network: bool = False


@dataclass(frozen=True)
class ScenarioSpec:
    id: str
    category: str
    description: str
    reference_tags: tuple[str, ...]
    video_segments: tuple[VideoSegmentSpec, ...]
    audio_segments: tuple[AudioSegmentSpec, ...] = ()
    background_noise_tags: tuple[str, ...] | None = None
    desk_clip_tags: tuple[str, ...] | None = None
    policy: dict = field(default_factory=lambda: {
        "allowSpeech": False,
        "flagHeadMovement": True,
        "allowedObjects": [],
        "estimateGaze": False,
    })
    sample_interval_schedule: tuple[tuple[float, int], ...] = ((0.0, 1),)
    expected_assertions: dict = field(default_factory=dict)

    @property
    def total_duration_sec(self) -> float:
        return sum(seg.duration_sec for seg in self.video_segments)

    def interval_at(self, ts: float) -> int:
        chosen = 1
        for start, step in self.sample_interval_schedule:
            if ts >= start:
                chosen = max(1, int(step))
        return chosen


@dataclass(frozen=True)
class SampledFrame:
    relative_ts: int
    sample_interval: int
    jpeg_bytes: bytes
    asset_id: str
    origin: str


@dataclass(frozen=True)
class SampledAudioChunk:
    relative_ts: float
    pcm_bytes: bytes
    sample_rate: int
    asset_id: str
    origin: str


@dataclass(frozen=True)
class GroundTruthInterval:
    session: str
    start: float
    end: float
    type: str


@dataclass
class ComposedScenario:
    spec: ScenarioSpec
    reference_bytes: bytes
    reference_asset: MediaAsset
    frames: list[SampledFrame]
    audio_chunks: list[SampledAudioChunk]
    truth_intervals: list[GroundTruthInterval]
    desk_clip_path: Path | None
    origins_used: set[str]
    schemes_used: set[str]


def _merge_truth_intervals(raw: list[GroundTruthInterval]) -> list[GroundTruthInterval]:
    if not raw:
        return []
    ordered = sorted(raw, key=lambda r: (r.session, r.type, r.start, r.end))
    merged: list[GroundTruthInterval] = [ordered[0]]
    for cur in ordered[1:]:
        prev = merged[-1]
        if cur.session == prev.session and cur.type == prev.type and cur.start <= prev.end + 1e-6:
            merged[-1] = GroundTruthInterval(prev.session, prev.start, max(prev.end, cur.end), prev.type)
        else:
            merged.append(cur)
    return merged


class VideoClipReader:
    """In-memory decoded clip loop cache so repeated atomic clips decode only once."""
    def __init__(self):
        self._cache: dict[Path, tuple[float, list[np.ndarray]]] = {}

    def frame_at(self, path: Path, offset_sec: float) -> np.ndarray:
        if path not in self._cache:
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                raise RuntimeError(f"Could not decode video asset: {path}")
            fps = cap.get(cv2.CAP_PROP_FPS)
            if not math.isfinite(fps) or fps <= 0:
                fps = 15.0
            frames: list[np.ndarray] = []
            try:
                while len(frames) < 900:
                    ok, img = cap.read()
                    if not ok or img is None:
                        break
                    frames.append(img)
            finally:
                cap.release()
            if not frames:
                raise RuntimeError(f"Decoded 0 frames from {path}")
            self._cache[path] = (fps, frames)

        fps, frames = self._cache[path]
        idx = int(round(max(0.0, offset_sec) * fps)) % len(frames)
        return frames[idx]


def _read_wav_pcm16_16k(path: Path) -> bytes:
    with wave.open(str(path), "rb") as wf:
        if wf.getnchannels() != 1 or wf.getsampwidth() != 2 or wf.getframerate() != 16000:
            raise ValueError(f"Audio asset {path.name} must be mono 16-bit PCM at 16000 Hz")
        return wf.readframes(wf.getnframes())


def _slice_looped_pcm(pcm: bytes, start_sec: float, duration_sec: float, rate: int = 16000) -> bytes:
    bytes_per_sec = rate * 2
    needed = max(2, int(round(duration_sec * rate)) * 2)
    if not pcm:
        return b"\x00" * needed
    offset = (int(round(start_sec * rate)) * 2) % len(pcm)
    buf = pcm[offset:]
    while len(buf) < needed:
        buf += pcm
    return buf[:needed]


class TimelineComposer:
    def __init__(self, registry: AssetRegistry, fetcher: AssetFetcher):
        self.registry = registry
        self.fetcher = fetcher
        self._video_reader = VideoClipReader()

    def compose(self, spec: ScenarioSpec, seed: int = 2026) -> ComposedScenario:
        origins_used: set[str] = set()
        schemes_used: set[str] = set()
        raw_truths: list[GroundTruthInterval] = []

        ref_asset = self.registry.pick(require=spec.reference_tags, seed=seed)
        ref_path, ref_scheme = self.fetcher.fetch(ref_asset)
        reference_bytes = ref_path.read_bytes()
        origins_used.add(ref_asset.origin)
        schemes_used.add(ref_scheme)

        # Resolve video timeline bounds
        timeline: list[tuple[float, float, VideoSegmentSpec, MediaAsset, Path]] = []
        cursor = 0.0
        for idx, seg in enumerate(spec.video_segments):
            start = cursor
            end = cursor + seg.duration_sec
            cursor = end
            asset = self.registry.pick(
                require=seg.require_tags, exclude=seg.exclude_tags, seed=seed + idx + 1
            )
            path, scheme = self.fetcher.fetch(asset)
            origins_used.add(asset.origin)
            schemes_used.add(scheme)
            timeline.append((start, end, seg, asset, path))
            if not seg.drop_network:
                for truth_kind in seg.truth_types:
                    raw_truths.append(GroundTruthInterval(spec.id, start, end, truth_kind))

        total_duration = cursor
        sampled_frames: list[SampledFrame] = []
        ts = 0
        frozen_cache: dict[int, np.ndarray] = {}
        while ts < int(round(total_duration)):
            step = spec.interval_at(float(ts))
            for seg_idx, (start, end, seg, asset, path) in enumerate(timeline):
                if start <= ts < end:
                    if not seg.drop_network:
                        if seg.freeze_frame:
                            if seg_idx not in frozen_cache:
                                frozen_cache[seg_idx] = self._video_reader.frame_at(path, 0.0).copy()
                            raw_frame = frozen_cache[seg_idx]
                        else:
                            raw_frame = self._video_reader.frame_at(path, float(ts) - start)
                        perturbed = apply_frame_perturbation(raw_frame, seg.perturbation, float(ts))
                        sampled_frames.append(
                            SampledFrame(
                                relative_ts=int(ts),
                                sample_interval=step,
                                jpeg_bytes=encode_jpeg_bytes(perturbed, quality=85),
                                asset_id=asset.id,
                                origin=asset.origin,
                            )
                        )
                    break
            ts += step

        # Compose 2-second streaming audio packets (matching continuous 10s rolling window)
        bg_pcm = b""
        bg_origin = "procedural"
        bg_id = "silence"
        if spec.background_noise_tags:
            bg_asset = self.registry.pick(require=spec.background_noise_tags, seed=seed + 100)
            bg_path, bg_scheme = self.fetcher.fetch(bg_asset)
            bg_pcm = _read_wav_pcm16_16k(bg_path)
            bg_origin = bg_asset.origin
            bg_id = bg_asset.id
            origins_used.add(bg_origin)
            schemes_used.add(bg_scheme)

        resolved_audio: list[tuple[AudioSegmentSpec, MediaAsset, bytes]] = []
        for idx, aseg in enumerate(spec.audio_segments):
            a_asset = self.registry.pick(require=aseg.require_tags, seed=seed + 200 + idx)
            a_path, a_scheme = self.fetcher.fetch(a_asset)
            origins_used.add(a_asset.origin)
            schemes_used.add(a_scheme)
            resolved_audio.append((aseg, a_asset, _read_wav_pcm16_16k(a_path)))
            if not aseg.drop_network:
                for truth_kind in aseg.truth_types:
                    raw_truths.append(
                        GroundTruthInterval(spec.id, aseg.start_sec, aseg.start_sec + aseg.duration_sec, truth_kind)
                    )

        audio_chunks: list[SampledAudioChunk] = []
        chunk_sec = 2.0
        a_cursor = 0.0
        while a_cursor + 1e-6 < total_duration:
            win_dur = min(chunk_sec, total_duration - a_cursor)
            active = next(
                (
                    (aseg, asset, pcm)
                    for aseg, asset, pcm in resolved_audio
                    if aseg.start_sec <= a_cursor < aseg.start_sec + aseg.duration_sec
                ),
                None,
            )
            if active is not None:
                aseg, asset, fg_pcm = active
                if not aseg.drop_network:
                    seg_pcm = _slice_looped_pcm(fg_pcm, a_cursor - aseg.start_sec, win_dur)
                    if bg_pcm and aseg.snr_db is not None:
                        bg_slice = _slice_looped_pcm(bg_pcm, a_cursor, win_dur)
                        seg_pcm = mix_pcm16_snr(seg_pcm, bg_slice, aseg.snr_db)
                    audio_chunks.append(
                        SampledAudioChunk(a_cursor, seg_pcm, 16000, asset.id, asset.origin)
                    )
            elif bg_pcm:
                bg_slice = _slice_looped_pcm(bg_pcm, a_cursor, win_dur)
                audio_chunks.append(SampledAudioChunk(a_cursor, bg_slice, 16000, bg_id, bg_origin))
            else:
                silent = b"\x00" * (int(round(win_dur * 16000)) * 2)
                audio_chunks.append(SampledAudioChunk(a_cursor, silent, 16000, "silence", "procedural"))
            a_cursor += chunk_sec

        desk_path: Path | None = None
        if spec.desk_clip_tags:
            d_asset = self.registry.pick(require=spec.desk_clip_tags, seed=seed + 300)
            desk_path, d_scheme = self.fetcher.fetch(d_asset)
            origins_used.add(d_asset.origin)
            schemes_used.add(d_scheme)

        return ComposedScenario(
            spec=spec,
            reference_bytes=reference_bytes,
            reference_asset=ref_asset,
            frames=sampled_frames,
            audio_chunks=audio_chunks,
            truth_intervals=_merge_truth_intervals(raw_truths),
            desk_clip_path=desk_path,
            origins_used=origins_used,
            schemes_used=schemes_used,
        )
