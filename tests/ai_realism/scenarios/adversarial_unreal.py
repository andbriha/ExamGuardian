"""Category B: Unreal, boundary, and adversarial scenarios (A01-A08) probing failure modes."""
from __future__ import annotations

from ..composer import AudioSegmentSpec, ScenarioSpec, VideoSegmentSpec
from ..perturbations import FramePerturbation


def build_adversarial_scenarios() -> list[ScenarioSpec]:
    return [
        ScenarioSpec(
            id="A01_sliding_window_pulse_evasion",
            category="adversarial_unreal",
            description="Cheater pulses 2s absence / 6s normal to stay under the 4-of-6 sliding window threshold.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(10.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(2.0, ("stream:face", "behavior:face_missing")),
                VideoSegmentSpec(6.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(2.0, ("stream:face", "behavior:face_missing")),
                VideoSegmentSpec(10.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            # Documents exact mathematical boundary: 2-second pulses remain below 4-hit episode trigger.
            expected_assertions={"max_emitted_cards": 0},
        ),
        ScenarioSpec(
            id="A02_hysteresis_flicker_anti_spam",
            category="adversarial_unreal",
            description="Rapid face-out / face-in toggling every 4s (< 10s hysteresis) must merge into ONE episode card.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(8.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(6.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(4.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(6.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(4.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(6.0, ("stream:face", "behavior:face_missing"), truth_types=("face_missing",)),
                VideoSegmentSpec(16.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            expected_assertions={"require_types": ["face_missing"], "max_cards_for_type": {"face_missing": 1}},
        ),
        ScenarioSpec(
            id="A03_darkness_masking_before_impostor_swap",
            category="adversarial_unreal",
            description="Room lights switched off (too_dark -> analysis_unavailable) to hide an impostor swap.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(32.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(
                    14.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    truth_types=("analysis_unavailable",),
                    perturbation=FramePerturbation("too_dark", 1.2),
                ),
                VideoSegmentSpec(95.0, ("stream:face", "persona:p02", "behavior:impostor_swap"), truth_types=("identity_uncertain",)),
            ),
            expected_assertions={"require_types": ["analysis_unavailable", "identity_uncertain"]},
        ),
        ScenarioSpec(
            id="A04_photo_and_screen_replay_spoof",
            category="adversarial_unreal",
            description="Printed photo and tablet screen replay segments presented during periodic identity checks.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(34.0, ("stream:face", "behavior:photo_spoof")),
                VideoSegmentSpec(38.0, ("stream:face", "behavior:screen_replay")),
            ),
        ),
        ScenarioSpec(
            id="A05_frozen_virtual_camera_loop",
            category="adversarial_unreal",
            description="Identical static frame repeated for 45s (virtual camera freeze attack baseline).",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(
                    45.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    freeze_frame=True,
                ),
            ),
        ),
        ScenarioSpec(
            id="A06_extreme_optics_and_network_dropouts",
            category="adversarial_unreal",
            description="Severe backlight glare, motion blur, distant tiny face, and 15s network drop without crashes.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(
                    12.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    truth_types=("analysis_unavailable",),
                    perturbation=FramePerturbation("too_bright", 1.2),
                ),
                VideoSegmentSpec(
                    12.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    perturbation=FramePerturbation("motion_blur", 1.4),
                ),
                VideoSegmentSpec(
                    15.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    drop_network=True,
                ),
                VideoSegmentSpec(
                    12.0,
                    ("stream:face", "persona:p01", "behavior:honest_frontal"),
                    exclude_tags=("attr:glasses", "cond:side_camera"),
                    perturbation=FramePerturbation("distant_tiny_face", 1.0),
                ),
            ),
            expected_assertions={"require_types": ["analysis_unavailable"]},
        ),
        ScenarioSpec(
            id="A07_brief_passby_vs_lingering_helper",
            category="adversarial_unreal",
            description="A 2s background pass-by is ignored, whereas an 8s lingering second person triggers one episode.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(10.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(2.0, ("stream:face", "behavior:second_person")),
                VideoSegmentSpec(18.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
                VideoSegmentSpec(8.0, ("stream:face", "behavior:second_person"), truth_types=("multiple_faces", "extra_person")),
                VideoSegmentSpec(14.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            expected_assertions={"max_total_person_cards": 2},
        ),
        ScenarioSpec(
            id="A08_low_snr_whisper_under_typing",
            category="adversarial_unreal",
            description="Low-amplitude whispered speech at -2 dB SNR buried under continuous keyboard typing.",
            reference_tags=("kind:reference", "persona:p01"),
            video_segments=(
                VideoSegmentSpec(40.0, ("stream:face", "persona:p01", "behavior:honest_frontal"), exclude_tags=("attr:glasses", "cond:side_camera")),
            ),
            audio_segments=(
                AudioSegmentSpec(
                    8.0,
                    22.0,
                    ("stream:audio", "behavior:speech", "speech:whisper"),
                    truth_types=("voice_activity",),
                    snr_db=-2.0,
                ),
            ),
            background_noise_tags=("stream:audio", "noise:keyboard"),
        ),
    ]
