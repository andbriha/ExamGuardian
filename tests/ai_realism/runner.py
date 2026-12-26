"""Fast-forward offline AI benchmark runner executing production Inference pipelines."""
from __future__ import annotations

import argparse
from pathlib import Path
import time

from .runtime import (
    REPO_ROOT,
    BenchmarkModels,
    NoTranscriptSpeechStub,
    OutboxEpisodeTracker,
    inference_sandbox,
    inspect_desk_clip,
    read_outbox_episodes,
)

from core.audio.pipeline import process_audio  # noqa: E402
from core.video.pipeline import InvalidFrame, process_frame  # noqa: E402

from .composer import ComposedScenario, ScenarioSpec, TimelineComposer  # noqa: E402
from .fetcher import AssetFetcher  # noqa: E402
from .registry import AssetRegistry  # noqa: E402
from .report import build_benchmark_report, write_reports  # noqa: E402
from .scenarios import (  # noqa: E402
    build_adversarial_scenarios,
    build_structured_scenarios,
    generate_random_scenarios,
)
from .scenarios.realistic_load import run_biometric_load_benchmark  # noqa: E402

# Re-export legacy internal names for backwards compatibility
_SpeechStub = NoTranscriptSpeechStub
_read_outbox_episodes = read_outbox_episodes


def evaluate_scenario(
    composed: ComposedScenario,
    models: BenchmarkModels,
    session_id: int,
    images_dir: Path,
) -> dict:
    spec = composed.spec
    ref_id = f"ref_{session_id}_{spec.id}"
    ref_path = images_dir / "references" / f"{ref_id}.jpg"
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    ref_path.write_bytes(composed.reference_bytes)

    session_ctx = {
        **spec.policy,
        "referenceId": ref_id,
    }

    tracker = OutboxEpisodeTracker(session_id=session_id, session_label=spec.id)
    latencies_ms: list[float] = []
    identity_checks = 0

    # Merge video & audio events chronologically so virtual clock advances monotonically.
    events: list[tuple[float, str, object]] = []
    for f in composed.frames:
        events.append((float(f.relative_ts), "video", f))
    for a in composed.audio_chunks:
        events.append((float(a.relative_ts), "audio", a))
    events.sort(key=lambda item: (item[0], 0 if item[1] == "video" else 1))

    for ts, kind, payload in events:
        if kind == "video":
            frame_item = payload
            models.set_hint(frame_item.asset_id)
            t0 = time.perf_counter()
            res = process_frame(
                frame_item.jpeg_bytes,
                session_ctx,
                session_id,
                frame_item.relative_ts,
                models.liveness,
                models.detector,
                models.identity,
                models.faces_pool,
                sample_interval=frame_item.sample_interval,
                virtual_now=1_000_000.0 + float(frame_item.relative_ts),
            )
            latencies_ms.append((time.perf_counter() - t0) * 1000.0)
            if res.get("identity_checked"):
                identity_checks += 1
        else:
            audio_item = payload
            process_audio(
                session_id,
                session_ctx,
                audio_item.pcm_bytes,
                audio_item.sample_rate,
                audio_item.relative_ts,
                models.audio,
                NoTranscriptSpeechStub,
            )

        tracker.poll(ts)

    desk_review = inspect_desk_clip(composed.desk_clip_path, models) if composed.desk_clip_path is not None else None

    failures = list(tracker.invariant_failures)
    emitted_cards = tracker.cards()
    emitted_types = [c["type"] for c in emitted_cards]
    assertions = spec.expected_assertions

    if "max_emitted_cards" in assertions and len(emitted_cards) > int(assertions["max_emitted_cards"]):
        failures.append(
            f"Expected <= {assertions['max_emitted_cards']} cards, got {len(emitted_cards)} ({emitted_types})"
        )
    if "max_camera_off_center_cards" in assertions:
        coc = sum(1 for t in emitted_types if t == "camera_off_center")
        if coc > int(assertions["max_camera_off_center_cards"]):
            failures.append(f"Expected <= {assertions['max_camera_off_center_cards']} camera_off_center, got {coc}")
    for req_type in assertions.get("require_types", []):
        if req_type not in emitted_types:
            failures.append(f"Missing required observation type '{req_type}' (emitted={emitted_types})")
    for group in assertions.get("require_any_of", []):
        if not any(t in emitted_types for t in group):
            failures.append(f"Missing any of {group} (emitted={emitted_types})")
    for bad_type in assertions.get("forbidden_types", []):
        if bad_type in emitted_types:
            failures.append(f"Forbidden observation type '{bad_type}' was emitted")
    for kind_key, max_cnt in assertions.get("max_cards_for_type", {}).items():
        actual_cnt = sum(1 for t in emitted_types if t == kind_key)
        if actual_cnt > int(max_cnt):
            failures.append(f"Expected <= {max_cnt} card(s) of '{kind_key}', got {actual_cnt}")
    if "max_total_person_cards" in assertions:
        p_cnt = sum(1 for t in emitted_types if t in ("multiple_faces", "extra_person"))
        if p_cnt > int(assertions["max_total_person_cards"]):
            failures.append(f"Expected <= {assertions['max_total_person_cards']} person cards, got {p_cnt}")
    if "expect_paper_changes_min" in assertions:
        changes = len((desk_review or {}).get("paper", {}).get("changes", []))
        if changes < int(assertions["expect_paper_changes_min"]):
            failures.append(f"Expected >= {assertions['expect_paper_changes_min']} paper change(s), got {changes}")
    if "expect_paper_changes_max" in assertions:
        changes = len((desk_review or {}).get("paper", {}).get("changes", []))
        if changes > int(assertions["expect_paper_changes_max"]):
            failures.append(f"Expected <= {assertions['expect_paper_changes_max']} paper change(s), got {changes}")

    return {
        "id": spec.id,
        "category": spec.category,
        "description": spec.description,
        "duration_sec": spec.total_duration_sec,
        "frames_processed": len(composed.frames),
        "audio_chunks_processed": len(composed.audio_chunks),
        "identity_checks": identity_checks,
        "origins_used": sorted(composed.origins_used),
        "schemes_used": sorted(composed.schemes_used),
        "emitted_cards": emitted_cards,
        "truth_intervals": [
            {"session": t.session, "start": t.start, "end": t.end, "type": t.type}
            for t in composed.truth_intervals
        ],
        "desk_review": desk_review,
        "passed": len(failures) == 0,
        "failures": failures,
        "frame_latencies_ms": latencies_ms,
    }


def run_corrupt_input_checks(models: BenchmarkModels) -> None:
    """Verify malformed inputs raise InvalidFrame cleanly without wedging workers or SQLite."""
    session_ctx = {"allowSpeech": False, "flagHeadMovement": True, "allowedObjects": [], "referenceId": "none"}
    for bad_bytes in (b"", b"not-a-jpeg", b"\xff\xd8\xff\x00corrupt"):
        try:
            process_frame(
                bad_bytes,
                session_ctx,
                88888,
                0,
                models.liveness,
                models.detector,
                models.identity,
                models.faces_pool,
            )
        except InvalidFrame:
            continue
        raise AssertionError("Corrupt image bytes must raise InvalidFrame")


def run_suite(
    *,
    backend: str = "heuristic",
    suite: str = "all",
    random_sessions: int = 6,
    seed: int = 2026,
    offline_only: bool = False,
    force_synthetic: bool = False,
    local_override_dir: Path | None = None,
    overlay_paths: list[Path] | None = None,
    include_load: bool = True,
    load_students: int = 4,
    allowed_origins: list[str] | None = None,
    allow_consented_pii: bool = True,
    output_json: Path | None = None,
    output_md: Path | None = None,
) -> dict:
    registry = AssetRegistry.from_file(
        allowed_origins=allowed_origins,
        allow_consented_pii=allow_consented_pii,
        overlay_paths=overlay_paths or (),
        local_override_dir=local_override_dir,
        force_synthetic=force_synthetic,
    )
    fetcher = AssetFetcher(
        offline_only=offline_only,
        force_synthetic=force_synthetic,
        local_override_dir=local_override_dir,
    )
    composer = TimelineComposer(registry, fetcher)

    specs: list[ScenarioSpec] = []
    if suite in ("all", "structured"):
        specs.extend(build_structured_scenarios())
    if suite in ("all", "adversarial"):
        specs.extend(build_adversarial_scenarios())
    if suite in ("all", "chaos"):
        specs.extend(generate_random_scenarios(count=random_sessions, seed=seed))

    with BenchmarkModels(backend=backend) as models, inference_sandbox() as sandbox:
        run_corrupt_input_checks(models)
        results: list[dict] = []
        for idx, spec in enumerate(specs, start=1):
            composed = composer.compose(spec, seed=seed + idx)
            results.append(evaluate_scenario(composed, models, 10000 + idx, sandbox.images_dir))

        load_res = None
        if include_load:
            base_ref = composer.compose(build_structured_scenarios()[0], seed=seed).reference_bytes
            for i in range(load_students):
                rp = sandbox.references_dir / f"bench_ref_{90000 + i}.jpg"
                rp.write_bytes(base_ref)

            def _run_one(sid: int, ctx: dict, jpg: bytes, ts: int, step: int, vnow: float) -> dict:
                return process_frame(
                    jpg, ctx, sid, ts,
                    models.liveness, models.detector, models.identity, models.faces_pool,
                    sample_interval=step, virtual_now=vnow,
                )

            load_res = run_biometric_load_benchmark(
                composer, _run_one, students=load_students, duration_sec=15, seed=seed
            )

    report = build_benchmark_report(
        backend=backend,
        catalog_sha256=registry.catalog_sha256,
        seed=seed,
        scenario_results=results,
        load_benchmark=load_res,
    )
    if output_json is not None:
        write_reports(report, output_json, output_md)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend", choices=("heuristic", "real"), default="heuristic")
    parser.add_argument("--suite", choices=("all", "structured", "adversarial", "chaos"), default="all")
    parser.add_argument("--random-sessions", type=int, default=6)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--offline-only", action="store_true")
    parser.add_argument("--force-synthetic", action="store_true")
    parser.add_argument(
        "--use-real-pack",
        action="store_true",
        help="Auto-prepare and resolve clips from the SHA-256-verified Real Open-Licensed Mini-Dataset.",
    )
    parser.add_argument("--no-load", action="store_true")
    parser.add_argument("--load-students", type=int, default=4)
    parser.add_argument("--only-origin", type=str, default="")
    parser.add_argument("--exclude-consented-pii", action="store_true")
    parser.add_argument(
        "--output-json",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "latest_report.json",
    )
    parser.add_argument(
        "--output-md",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "latest_report.md",
    )
    args = parser.parse_args()
    origins = [o.strip() for o in args.only_origin.split(",") if o.strip()] or None
    local_dir: Path | None = None
    if args.use_real_pack:
        from .scripts.prepare_real_mini_dataset import DEFAULT_PACK_DIR, build_real_mini_dataset

        build_real_mini_dataset()
        local_dir = DEFAULT_PACK_DIR

    report = run_suite(
        backend=args.backend,
        suite=args.suite,
        random_sessions=args.random_sessions,
        seed=args.seed,
        offline_only=args.offline_only,
        force_synthetic=args.force_synthetic,
        local_override_dir=local_dir,
        include_load=not args.no_load,
        load_students=args.load_students,
        allowed_origins=origins,
        allow_consented_pii=not args.exclude_consented_pii,
        output_json=args.output_json,
        output_md=args.output_md,
    )
    print(
        f"[ai_realism] backend={report['backend']} passed={report['scenarios_passed']}/{report['scenarios_total']} "
        f"recall={report['episode_metrics']['overall']['episode_recall']} "
        f"false_cards={report['episode_metrics']['overall']['false_cards']} -> {args.output_md}"
    )


if __name__ == "__main__":
    main()
