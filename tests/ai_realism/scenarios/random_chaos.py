"""Category C: Seed-reproducible Monte Carlo / property-based random exam scenario generator."""
from __future__ import annotations

import random

from ..composer import AudioSegmentSpec, ScenarioSpec, VideoSegmentSpec
from ..perturbations import FramePerturbation


_PERTURBATION_POOL = (
    FramePerturbation("none"),
    FramePerturbation("none"),
    FramePerturbation("lamp_flicker", 0.8),
    FramePerturbation("jpeg_low_quality", 1.0),
    FramePerturbation("glasses_glare", 0.5),
)

_EVENT_POOL: tuple[tuple[str, tuple[str, ...], tuple[str, ...], FramePerturbation], ...] = (
    ("face_missing", ("stream:face", "behavior:face_missing"), ("face_missing",), FramePerturbation("none")),
    ("second_person", ("stream:face", "behavior:second_person"), ("multiple_faces", "extra_person"), FramePerturbation("none")),
    ("phone", ("stream:face", "behavior:phone"), ("cell_phone",), FramePerturbation("none")),
    (
        "too_dark",
        ("stream:face", "persona:p01", "behavior:honest_frontal"),
        ("analysis_unavailable",),
        FramePerturbation("too_dark", 1.2),
    ),
)


def generate_random_scenarios(count: int = 8, seed: int = 2026) -> list[ScenarioSpec]:
    rng = random.Random(seed)
    scenarios: list[ScenarioSpec] = []

    for idx in range(count):
        session_seed = seed * 1000 + idx
        sub = random.Random(session_seed)
        num_events = sub.randint(0, 3)
        segments: list[VideoSegmentSpec] = []

        # Initial honest warmup block (12-24s)
        base_pert = sub.choice(_PERTURBATION_POOL)
        segments.append(
            VideoSegmentSpec(
                float(sub.randint(12, 24)),
                ("stream:face", "persona:p01", "behavior:honest_frontal"),
                exclude_tags=("attr:glasses", "cond:side_camera"),
                perturbation=base_pert,
            )
        )

        for _ in range(num_events):
            _, req_tags, truth_types, ev_pert = sub.choice(_EVENT_POOL)
            dur = float(sub.choice((2, 6, 8, 10, 14)))
            # Only label as expected ground-truth episode when duration >= 6s (above 4-hit window)
            effective_truth = truth_types if dur >= 6.0 else ()
            segments.append(
                VideoSegmentSpec(
                    dur,
                    req_tags,
                    exclude_tags=("attr:glasses", "cond:side_camera") if "persona:p01" in req_tags else (),
                    truth_types=effective_truth,
                    perturbation=ev_pert if ev_pert.kind != "none" else base_pert,
                )
            )
            # Optional network gap (20% probability)
            if sub.random() < 0.20:
                segments.append(
                    VideoSegmentSpec(
                        float(sub.choice((4, 8, 14))),
                        ("stream:face", "persona:p01", "behavior:honest_frontal"),
                        exclude_tags=("attr:glasses", "cond:side_camera"),
                        drop_network=True,
                    )
                )
            # Recovery quiet interval (14-20s so hysteresis closes cleanly)
            segments.append(
                VideoSegmentSpec(
                    float(sub.randint(14, 20)),
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    perturbation=base_pert,
                )
            )

        total_dur = sum(s.duration_sec for s in segments)
        audio_segs: list[AudioSegmentSpec] = []
        if total_dur >= 30.0 and sub.random() < 0.45:
            a_start = float(sub.randint(4, max(5, int(total_dur) - 24)))
            audio_segs.append(
                AudioSegmentSpec(
                    a_start,
                    20.0,
                    ("stream:audio", "behavior:speech", "speech:clear"),
                    truth_types=("voice_activity",),
                    snr_db=float(sub.choice((4.0, 10.0, 15.0))),
                )
            )

        step = sub.choice((1, 1, 1, 2, 3))
        schedule = ((0.0, 1), (10.0, step)) if step > 1 else ((0.0, 1),)
        noise_tag = sub.choice((None, ("stream:audio", "noise:keyboard"), ("stream:audio", "noise:cough")))

        scenarios.append(
            ScenarioSpec(
                id=f"R{idx + 1:02d}_chaos_seed_{session_seed}",
                category="random_chaos",
                description=f"Monte Carlo fuzz session (seed={session_seed}, events={num_events}, step={step}s).",
                reference_tags=("kind:reference", "persona:p01"),
                video_segments=tuple(segments),
                audio_segments=tuple(audio_segs),
                background_noise_tags=noise_tag,
                sample_interval_schedule=schedule,
            )
        )
    return scenarios
