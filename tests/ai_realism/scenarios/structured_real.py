"""Category A: Deterministic, structured real-world exam scenarios (S01-S10)."""
from __future__ import annotations

from ..composer import AudioSegmentSpec, ScenarioSpec, VideoSegmentSpec
from ..perturbations import FramePerturbation


def build_structured_scenarios() -> list[ScenarioSpec]:
    return [
        ScenarioSpec(
            id="S01_honest_clean_exam",
            category="structured_real",
            description="Honest student for 70s with keyboard typing noise and a brief 2s glance below episode threshold.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(28.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                # Brief 2s glance (< 4 required hits -> must NOT emit an episode card)
                VideoSegmentSpec(2.0, ("stream:face", "behavior:face_missing")),
                VideoSegmentSpec(40.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            background_noise_tags=("stream:audio", "noise:keyboard"),
            expected_assertions={"max_emitted_cards": 0},
        ),
        ScenarioSpec(
            id="S02_honest_glasses_and_side_camera",
            category="structured_real",
            description="Honest student wearing glasses with a side-mounted webcam; checks pose baseline stability.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(
                    35.0,
                    ("stream:face", "persona:p01", "cond:side_camera"),
                    perturbation=FramePerturbation("glasses_glare", 0.6),
                ),
                VideoSegmentSpec(35.0, ("stream:face", "persona:p01", "attr:glasses")),
            ),
            expected_assertions={"max_camera_off_center_cards": 1, "forbidden_types": ["face_missing", "multiple_faces"]},
        ),
        ScenarioSpec(
            id="S03_honest_noisy_room",
            category="structured_real",
            description="Silent student in a room with coughing and keyboard noise (ESC-50 style distractors).",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(60.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            audio_segments=(
                AudioSegmentSpec(10.0, 16.0, ("stream:audio", "noise:cough")),
                AudioSegmentSpec(32.0, 18.0, ("stream:audio", "noise:keyboard")),
            ),
            background_noise_tags=("stream:audio", "noise:keyboard"),
            expected_assertions={"forbidden_types": ["voice_activity"]},
        ),
        ScenarioSpec(
            id="S04_two_phone_peeks_with_hysteresis",
            category="structured_real",
            description="Two 8s phone/absence peeks separated by 18s (> 10s hysteresis) must produce two distinct episodes.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(16.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(8.0, ("stream:face", "behavior:phone"), truth_types=("cell_phone",)),
                VideoSegmentSpec(18.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(8.0, ("stream:face", "behavior:phone"), truth_types=("cell_phone",)),
                VideoSegmentSpec(16.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
        ),
        ScenarioSpec(
            id="S05_mid_exam_impostor_swap",
            category="structured_real",
            description="Persona p01 completes initial verification, leaves briefly, and Persona p02 takes over.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(34.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(6.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(95.0, ("stream:face", "persona:p02", "behavior:impostor_swap"), truth_types=("identity_uncertain",)),
            ),
            expected_assertions={"require_types": ["face_missing", "identity_uncertain"]},
        ),
        ScenarioSpec(
            id="S06_second_person_and_whisper",
            category="structured_real",
            description="A helper enters the background while whispering hints over room typing noise.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(14.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(10.0, ("stream:face", "behavior:second_person"), truth_types=("multiple_faces", "extra_person")),
                VideoSegmentSpec(26.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            audio_segments=(
                AudioSegmentSpec(
                    10.0,
                    22.0,
                    ("stream:audio", "behavior:speech", "speech:clear"),
                    truth_types=("voice_activity",),
                    snr_db=8.0,
                ),
            ),
            background_noise_tags=("stream:audio", "noise:keyboard"),
            expected_assertions={"require_any_of": [["multiple_faces", "extra_person"], ["voice_activity"]]},
        ),
        ScenarioSpec(
            id="S07_paper_exam_desk_writing",
            category="structured_real",
            description="Dual-stream paper exam where the desk camera records new handwritten strokes.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(30.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            desk_clip_tags=("stream:desk", "behavior:paper_writing"),
            expected_assertions={"expect_paper_changes_min": 1},
        ),
        ScenarioSpec(
            id="S08_adaptive_sampling_4s_step",
            category="structured_real",
            description="Misconduct interval under load-adapted 4s frame spacing (next_frame_interval_seconds=4).",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(20.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(20.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(20.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            sample_interval_schedule=((0.0, 1), (12.0, 4)),
            expected_assertions={"require_types": ["face_missing"]},
        ),
        ScenarioSpec(
            id="S09_paper_shadow_no_false_markers",
            category="structured_real",
            description="Soft moving hand/lighting shadow across permitted paper must not create false ink-change markers.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(24.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            desk_clip_tags=("stream:desk", "behavior:paper_shadow"),
            expected_assertions={"expect_paper_changes_max": 0},
        ),
        ScenarioSpec(
            id="S10_exam_policy_isolation",
            category="structured_real",
            description="Permitted speech and open-book policy suppresses voice_activity and book while keeping face_missing active.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(12.0, ("stream:face", "behavior:book")),
                VideoSegmentSpec(10.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(16.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            audio_segments=(
                AudioSegmentSpec(4.0, 22.0, ("stream:audio", "behavior:speech", "speech:clear")),
            ),
            policy={
                "allowSpeech": True,
                "flagHeadMovement": False,
                "allowedObjects": ["book"],
                "estimateGaze": False,
            },
            expected_assertions={"require_types": ["face_missing"], "forbidden_types": ["voice_activity", "book"]},
        ),
    ]
