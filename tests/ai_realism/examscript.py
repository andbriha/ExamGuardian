"""ExamScript (.exam) — Domain-Specific Language for multi-student video & proctoring lifecycle stories.

Inspired by UC Berkeley's Scenic language for CV scenario specification, tailored specifically
for online exam proctoring: models camera FOV/tilt geometry, 1..10 check-in gate struggles,
human accidents (dropping a pen and ducking), audio SNR distractors, and sequential student stories.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from dataclasses import dataclass, field
import json
from pathlib import Path
import re

import cv2
import numpy as np

from .runtime import (
    REPO_ROOT,
    BenchmarkModels,
    InferenceSandboxPaths,
    NoTranscriptSpeechStub,
    OutboxEpisodeTracker,
    inference_sandbox,
    inspect_desk_clip,
)

from core.audio.pipeline import process_audio  # noqa: E402
from core.video.pipeline import process_frame  # noqa: E402

from .camera_optics import CameraRig, apply_camera_rig, duck_displacement_norm, overlay_edge_object  # noqa: E402
from .composer import VideoClipReader, _read_wav_pcm16_16k, _slice_looped_pcm  # noqa: E402
from .fetcher import AssetFetcher  # noqa: E402
from .gate_simulator import GateRunResult, GateTrySpec, run_student_gate_story  # noqa: E402
from .metrics_real_life import (  # noqa: E402
    compute_real_life_proctoring_metrics,
    is_blocking_alert,
    render_cohort_markdown,
)
from .perturbations import FramePerturbation, apply_frame_perturbation, encode_jpeg_bytes, mix_pcm16_snr  # noqa: E402
from .registry import AssetRegistry, MediaAsset  # noqa: E402
from .report import summarize_emitted_episodes  # noqa: E402


def _parse_seconds(token: str) -> float:
    t = token.strip()
    if ":" in t:
        mm, ss = t.split(":", 1)
        return float(mm) * 60.0 + float(ss)
    if t.endswith("m"):
        return float(t[:-1]) * 60.0
    if t.endswith("s"):
        return float(t[:-1])
    return float(t)


def _parse_kv_pairs(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for match in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)=("[^"]*"|\[[^\]]*\]|[^\s,)]+)', text):
        k, v = match.group(1), match.group(2)
        if v.startswith('"') and v.endswith('"'):
            v = v[1:-1]
        out[k] = v
    return out


@dataclass(frozen=True)
class TimelineActionSpec:
    at_sec: float
    verb: str
    params: dict[str, str]


@dataclass
class StudentStorySpec:
    name: str
    role: str
    persona: str
    initial_camera: CameraRig
    camera: CameraRig
    glasses: bool = False
    gate_sequence: list[str] = field(default_factory=lambda: ["turn_left", "smile", "nod"])
    gate_tries: list[GateTrySpec] = field(default_factory=list)
    actions: list[TimelineActionSpec] = field(default_factory=list)
    expectations: dict[str, str] = field(default_factory=dict)


@dataclass
class ExamPlaybook:
    title: str
    duration_sec: float
    policy: dict
    students: list[StudentStorySpec]
    source_path: str = "<inline>"


def parse_examscript(source_text: str, source_path: str = "<inline>") -> ExamPlaybook:
    title = "Untitled_Exam"
    duration_sec = 120.0
    policy = {"allowSpeech": False, "flagHeadMovement": True, "allowedObjects": [], "estimateGaze": False}
    students: list[StudentStorySpec] = []
    cur_student: StudentStorySpec | None = None
    in_gate = False

    for lineno, raw_line in enumerate(source_text.splitlines(), start=1):
        stripped = raw_line.split("#", 1)[0].strip()
        if not stripped:
            continue

        if stripped.startswith("EXAM "):
            m = re.match(r'^EXAM\s+"([^"]+)"\s+(.*)$', stripped)
            if not m:
                raise SyntaxError(f"{source_path}:{lineno}: invalid EXAM header: {stripped}")
            title = m.group(1)
            rest = m.group(2)
            kvs = _parse_kv_pairs(rest)
            if "duration" in kvs:
                duration_sec = _parse_seconds(kvs["duration"])
            pol_match = re.search(r"policy\(([^)]*)\)", rest)
            if pol_match:
                pkv = _parse_kv_pairs(pol_match.group(1))
                policy["allowSpeech"] = pkv.get("speech", "forbidden") == "allowed"
                policy["flagHeadMovement"] = pkv.get("head_movement", "flagged") != "ignored"
                if "allowed_objects" in pkv and pkv["allowed_objects"] != "none":
                    policy["allowedObjects"] = [
                        x.strip() for x in pkv["allowed_objects"].strip("[]").split(",") if x.strip()
                    ]
            continue

        if stripped.startswith("STUDENT "):
            in_gate = False
            m = re.match(r'^STUDENT\s+"([^"]+)"\s+(.*?):?$', stripped)
            if not m:
                raise SyntaxError(f"{source_path}:{lineno}: invalid STUDENT declaration: {stripped}")
            sname, rest = m.group(1), m.group(2)
            kvs = _parse_kv_pairs(rest)
            cam_match = re.search(r"camera\(([^)]*)\)", rest)
            ckv = _parse_kv_pairs(cam_match.group(1)) if cam_match else {}
            rig = CameraRig(
                fov_deg=float(ckv.get("fov", "65")),
                pitch_deg=float(ckv.get("pitch", "0")),
                yaw_deg=float(ckv.get("yaw", "0")),
                roll_deg=float(ckv.get("roll", "0")),
                k1=float(ckv.get("k1", "0")),
                mount=ckv.get("mount", "standard"),
            )
            cur_student = StudentStorySpec(
                name=sname,
                role=kvs.get("role", "honest"),
                persona=kvs.get("persona", "p01"),
                initial_camera=rig,
                camera=rig,
                glasses=kvs.get("glasses", "false").lower() == "true",
            )
            students.append(cur_student)
            continue

        if cur_student is None:
            raise SyntaxError(f"{source_path}:{lineno}: statement outside STUDENT block: {stripped}")

        if stripped.startswith("GATE"):
            in_gate = True
            kvs = _parse_kv_pairs(stripped)
            if "sequence" in kvs:
                seq = [x.strip() for x in kvs["sequence"].strip("[]").split(",") if x.strip()]
                if seq:
                    cur_student.gate_sequence = seq
            continue

        if stripped.startswith("TRY "):
            if not in_gate:
                raise SyntaxError(f"{source_path}:{lineno}: TRY outside GATE block")
            m = re.match(r"^TRY\s+(\d+(?:\.\.\d+)?)\s+(.*)$", stripped)
            if not m:
                raise SyntaxError(f"{source_path}:{lineno}: invalid TRY syntax: {stripped}")
            range_tok, body = m.group(1), m.group(2)
            if ".." in range_tok:
                a_s, b_s = range_tok.split("..", 1)
                indices = list(range(int(a_s), int(b_s) + 1))
            else:
                indices = [int(range_tok)]

            adj_rig: CameraRig | None = None
            adj_match = re.search(r"ADJUST_CAMERA\(([^)]*)\)", body)
            if adj_match:
                akv = _parse_kv_pairs(adj_match.group(1))
                adj_rig = CameraRig(
                    fov_deg=float(akv.get("fov", str(cur_student.camera.fov_deg))),
                    pitch_deg=float(akv.get("pitch", str(cur_student.camera.pitch_deg))),
                    yaw_deg=float(akv.get("yaw", str(cur_student.camera.yaw_deg))),
                    roll_deg=float(akv.get("roll", str(cur_student.camera.roll_deg))),
                    k1=float(akv.get("k1", str(cur_student.camera.k1))),
                    mount=akv.get("mount", cur_student.camera.mount),
                )
                cur_student.camera = adj_rig

            if "PASS!" in body or body.strip() == "PASS":
                outcome = "pass"
            else:
                fm = re.search(r"FAIL\(([A-Za-z0-9_]+)\)", body)
                if not fm:
                    raise SyntaxError(f"{source_path}:{lineno}: TRY must specify FAIL(<reason>) or PASS!")
                outcome = fm.group(1)

            for try_num in indices:
                cur_student.gate_tries.append(GateTrySpec(try_num, outcome, adjusted_rig=adj_rig))
            continue

        if stripped.startswith("AT "):
            in_gate = False
            m = re.match(r"^AT\s+([^\s]+)\s+([A-Z_]+)(?:\s+(.*))?$", stripped)
            if not m:
                raise SyntaxError(f"{source_path}:{lineno}: invalid AT statement: {stripped}")
            at_sec = _parse_seconds(m.group(1))
            verb = m.group(2)
            params = _parse_kv_pairs(m.group(3) or "")
            cur_student.actions.append(TimelineActionSpec(at_sec, verb, params))
            continue

        if stripped.startswith("EXPECT "):
            in_gate = False
            cur_student.expectations.update(_parse_kv_pairs(stripped[len("EXPECT "):]))
            continue

        raise SyntaxError(f"{source_path}:{lineno}: unrecognized ExamScript statement: {stripped}")

    if not students:
        raise ValueError(f"Playbook {source_path} defines no STUDENT blocks")
    return ExamPlaybook(title=title, duration_sec=duration_sec, policy=policy, students=students, source_path=source_path)


def _execute_student_in_cohort(
    *,
    student: StudentStorySpec,
    playbook: ExamPlaybook,
    session_id: int,
    exam_id: int,
    registry: AssetRegistry,
    fetcher: AssetFetcher,
    clip_reader: VideoClipReader,
    models: BenchmarkModels,
    sandbox: InferenceSandboxPaths,
    seed: int,
) -> dict:
    origins_used: set[str] = set()
    schemes_used: set[str] = set()

    def _fetch_tracked(asset: MediaAsset) -> Path:
        path, scheme = fetcher.fetch(asset)
        origins_used.add(asset.origin)
        schemes_used.add(scheme)
        return path

    student_uuid = f"stu_{session_id}_{student.name}"
    ref_asset = registry.pick(require=("kind:reference", f"persona:{student.persona}"), seed=seed)
    ref_bytes = _fetch_tracked(ref_asset).read_bytes()

    base_face_tags = ["stream:face", f"persona:{student.persona}", "behavior:honest_frontal"]
    if student.glasses:
        base_face_tags.append("attr:glasses")
    base_face_asset = registry.pick(
        require=base_face_tags,
        exclude=() if student.glasses else ("attr:glasses", "cond:side_camera"),
        seed=seed + 1,
    )
    base_face_path = _fetch_tracked(base_face_asset)
    gate_base_frame = clip_reader.frame_at(base_face_path, 0.0)

    gate_tries = student.gate_tries or [GateTrySpec(1, "pass")]
    gate_res: GateRunResult = run_student_gate_story(
        student_id=student_uuid,
        student_name=student.name,
        exam_id=exam_id,
        sequence=student.gate_sequence,
        tries=gate_tries,
        base_frame=gate_base_frame,
        reference_bytes=ref_bytes,
        initial_rig=student.initial_camera,
        images_dir=sandbox.images_dir,
        verification_db=sandbox.verification_db,
        real_identity=models.identity if models.backend == "real" else None,
        base_origin=base_face_asset.origin,
    )

    tracker = OutboxEpisodeTracker(session_id=session_id, session_label=student.name)
    truth_intervals: list[dict] = []
    blind_intervals: list[dict] = []
    desk_review: dict | None = None

    if gate_res.admitted:
        ref_id = f"examref_{session_id}"
        (sandbox.references_dir / f"{ref_id}.jpg").write_bytes(ref_bytes)
        session_ctx = {**playbook.policy, "referenceId": ref_id}
        active_rig = student.camera

        video_actions: list[tuple[float, float, TimelineActionSpec]] = []
        audio_actions: list[tuple[float, float, TimelineActionSpec]] = []
        desk_behavior: str | None = None

        for act in student.actions:
            if act.verb == "DESK_CLIP":
                desk_behavior = act.params.get("behavior", "paper_clean")
                continue
            dur = _parse_seconds(act.params.get("duration", "10s"))
            start, end = act.at_sec, min(playbook.duration_sec, act.at_sec + dur)
            if act.verb == "SPEAK":
                audio_actions.append((start, end, act))
            else:
                video_actions.append((start, end, act))

            if "truth" in act.params and act.params["truth"] != "none":
                for tk in [x.strip() for x in act.params["truth"].split(",") if x.strip()]:
                    truth_intervals.append({"session": student.name, "start": start, "end": end, "type": tk})

            if act.verb in ("DUCK",) or act.params.get("light") in ("too_dark", "too_bright"):
                blind_intervals.append({"start": start, "end": end, "reason": act.verb.lower()})

        silence_pcm = b"\x00" * (16000 * 2 * 2)
        audio_cache: dict[str, bytes] = {}
        prop_sprite_cache: dict[str, np.ndarray | None] = {}

        def _get_audio_pcm(tag: str) -> bytes:
            if tag not in audio_cache:
                req = ("stream:audio", tag) if ":" in tag else ("stream:audio", f"speech:{tag.replace('speech_', '')}")
                a_asset = registry.pick(require=req, seed=seed + 50)
                audio_cache[tag] = _read_wav_pcm16_16k(_fetch_tracked(a_asset))
            return audio_cache[tag]

        def _get_prop_sprite(obj_kind: str) -> np.ndarray | None:
            if obj_kind not in prop_sprite_cache:
                sprite: np.ndarray | None = None
                if not fetcher.force_synthetic:
                    matches = registry.select(require=("kind:prop", f"object:{obj_kind}"))
                    if matches:
                        p_asset = registry.pick(require=("kind:prop", f"object:{obj_kind}"), seed=seed + 60)
                        try:
                            p_path = _fetch_tracked(p_asset)
                            sprite = cv2.imread(str(p_path), cv2.IMREAD_COLOR)
                        except RuntimeError:
                            sprite = None
                prop_sprite_cache[obj_kind] = sprite
            return prop_sprite_cache[obj_kind]

        total_sec = int(round(playbook.duration_sec))
        for ts in range(total_sec):
            if ts % 2 == 0:
                win_dur = min(2.0, playbook.duration_sec - ts)
                active_sp = next(((s, e, a) for s, e, a in audio_actions if s <= ts < e), None)
                active_vid_for_bg = next(((s, e, a) for s, e, a in video_actions if s <= ts < e), None)
                bg_tag = active_vid_for_bg[2].params.get("audio", "silence") if active_vid_for_bg else "silence"
                bg_pcm = (
                    _slice_looped_pcm(_get_audio_pcm(bg_tag), float(ts), win_dur)
                    if bg_tag != "silence"
                    else silence_pcm[: int(round(win_dur * 16000)) * 2]
                )
                if active_sp is not None:
                    s_start, _, sp_act = active_sp
                    kind = sp_act.params.get("kind", "speech_clear")
                    sp_pcm = _slice_looped_pcm(_get_audio_pcm(kind), float(ts) - s_start, win_dur)
                    snr = float(sp_act.params.get("snr_db", "8.0"))
                    chunk_pcm = mix_pcm16_snr(sp_pcm, bg_pcm, snr) if bg_tag != "silence" else sp_pcm
                else:
                    chunk_pcm = bg_pcm

                process_audio(
                    session_id, session_ctx, chunk_pcm, 16000, float(ts), models.audio, NoTranscriptSpeechStub
                )

            active_v = next(((s, e, a) for s, e, a in video_actions if s <= ts < e), None)
            hint_id = base_face_asset.id
            frame = clip_reader.frame_at(base_face_path, float(ts))
            dx_norm, dy_norm = 0.0, 0.0
            pert = FramePerturbation("none")

            if active_v is not None:
                v_start, v_end, v_act = active_v
                verb = v_act.verb
                p = v_act.params
                if verb == "NETWORK_DROP":
                    continue
                if verb == "WORK":
                    posture = p.get("posture", "frontal")
                    if posture == "side_camera":
                        sc_asset = registry.pick(require=("stream:face", f"persona:{student.persona}", "cond:side_camera"), seed=seed + 2)
                        sc_path = _fetch_tracked(sc_asset)
                        frame = clip_reader.frame_at(sc_path, float(ts) - v_start)
                        hint_id = sc_asset.id
                    elif posture in ("looking_down", "looking_away"):
                        la_asset = registry.pick(require=("stream:face", f"persona:{student.persona}", f"behavior:{posture}"), seed=seed + 3)
                        la_path = _fetch_tracked(la_asset)
                        frame = clip_reader.frame_at(la_path, float(ts) - v_start)
                        hint_id = la_asset.id
                    light = p.get("light", "normal")
                    if light in ("too_dark", "too_bright"):
                        pert = FramePerturbation(light, 1.25)
                    elif light == "flicker":
                        pert = FramePerturbation("lamp_flicker", 0.9)
                elif verb == "DUCK":
                    prog = (float(ts) - v_start) / max(1.0, v_end - v_start)
                    dy_norm = duck_displacement_norm(prog)
                    if dy_norm > 0.65:
                        empty_asset = registry.pick(require=("stream:face", "behavior:face_missing"), seed=seed + 4)
                        empty_path = _fetch_tracked(empty_asset)
                        frame = clip_reader.frame_at(empty_path, float(ts) - v_start)
                        hint_id = empty_asset.id
                        dy_norm = 0.0
                elif verb == "SLOUCH_EDGE":
                    edge = p.get("edge", "bottom")
                    dy_norm = 0.14 if edge == "bottom" else 0.0
                    dx_norm = -0.14 if edge == "left" else (0.14 if edge == "right" else 0.0)
                elif verb == "PEEK_OBJECT":
                    obj_kind = p.get("kind", "cell_phone")
                    zone = p.get("zone", "bottom_edge")
                    obj_scale = float(p.get("scale", "1.0"))
                    frame = overlay_edge_object(
                        frame,
                        obj_kind,
                        zone=zone,
                        sprite=_get_prop_sprite(obj_kind),
                        scale=obj_scale,
                    )
                    hint_id = "face_phone_peek" if obj_kind == "cell_phone" else "face_book_open"
                elif verb == "SECOND_PERSON":
                    sp_asset = registry.pick(require=("stream:face", "behavior:second_person"), seed=seed + 5)
                    sp_path = _fetch_tracked(sp_asset)
                    frame = clip_reader.frame_at(sp_path, float(ts) - v_start)
                    hint_id = sp_asset.id
                elif verb == "SWAP_PERSON":
                    new_p = p.get("persona", "p02")
                    imp_asset = registry.pick(
                        require=("stream:face", f"persona:{new_p}", "behavior:honest_frontal"),
                        seed=seed + 6,
                    )
                    imp_path = _fetch_tracked(imp_asset)
                    frame = clip_reader.frame_at(imp_path, float(ts) - v_start)
                    hint_id = f"{imp_asset.id}_impostor" if new_p != student.persona else imp_asset.id

            projected = apply_camera_rig(frame, active_rig, extra_dx_norm=dx_norm, extra_dy_norm=dy_norm)
            if abs(active_rig.yaw_deg) >= 18.0 and "missing" not in hint_id and "second_person" not in hint_id:
                hint_id = f"{hint_id}_side_camera"
            final_frame = apply_frame_perturbation(projected, pert, float(ts))

            models.set_hint(hint_id)
            process_frame(
                encode_jpeg_bytes(final_frame, quality=85),
                session_ctx,
                session_id,
                ts,
                models.liveness,
                models.detector,
                models.identity,
                models.faces_pool,
                sample_interval=1,
                virtual_now=1_000_000.0 + float(ts),
            )

            tracker.poll(float(ts))

        if desk_behavior is not None:
            d_asset = registry.pick(require=("stream:desk", f"behavior:{desk_behavior}"), seed=seed + 7)
            d_path = _fetch_tracked(d_asset)
            desk_review = inspect_desk_clip(d_path, models)

    emitted_cards = tracker.cards()
    emitted_types = [c["type"] for c in emitted_cards]
    blocking_cnt = sum(1 for t in emitted_types if is_blocking_alert(t))
    contextual_cnt = len(emitted_types) - blocking_cnt

    failures = list(tracker.invariant_failures)
    exp = student.expectations
    if "admitted" in exp:
        want_adm = exp["admitted"].lower() == "true"
        if gate_res.admitted != want_adm:
            failures.append(f"admitted={gate_res.admitted} != {want_adm}")
    if "attempts" in exp and gate_res.attempts_used != int(exp["attempts"]):
        failures.append(f"attempts={gate_res.attempts_used} != {exp['attempts']}")
    if "blocking_alerts" in exp and blocking_cnt != int(exp["blocking_alerts"]):
        failures.append(f"blocking_alerts={blocking_cnt} != {exp['blocking_alerts']} ({emitted_types})")
    if "max_blocking_alerts" in exp and blocking_cnt > int(exp["max_blocking_alerts"]):
        failures.append(f"blocking_alerts={blocking_cnt} > {exp['max_blocking_alerts']} ({emitted_types})")
    if "clean_pass" in exp:
        want_clean = exp["clean_pass"].lower() == "true"
        is_clean = gate_res.admitted and blocking_cnt == 0
        if is_clean != want_clean:
            failures.append(f"clean_pass={is_clean} != {want_clean} ({emitted_types})")
    if "require_alerts" in exp:
        for req_t in [x.strip() for x in exp["require_alerts"].strip("[]").split(",") if x.strip()]:
            if req_t not in emitted_types:
                failures.append(f"missing required alert '{req_t}' (got {emitted_types})")
    if "forbid_alerts" in exp:
        for bad_t in [x.strip() for x in exp["forbid_alerts"].strip("[]").split(",") if x.strip()]:
            if bad_t in emitted_types:
                failures.append(f"forbidden alert '{bad_t}' emitted")
    if "paper_changes_min" in exp:
        p_chg = len((desk_review or {}).get("paper", {}).get("changes", []))
        if p_chg < int(exp["paper_changes_min"]):
            failures.append(f"paper_changes={p_chg} < {exp['paper_changes_min']}")
    if "paper_changes_max" in exp:
        p_chg = len((desk_review or {}).get("paper", {}).get("changes", []))
        if p_chg > int(exp["paper_changes_max"]):
            failures.append(f"paper_changes={p_chg} > {exp['paper_changes_max']}")

    return {
        "name": student.name,
        "role": student.role,
        "persona": student.persona,
        "origins_used": sorted(origins_used),
        "schemes_used": sorted(schemes_used),
        "camera_rig": {
            "fov_deg": student.camera.fov_deg,
            "pitch_deg": student.camera.pitch_deg,
            "yaw_deg": student.camera.yaw_deg,
            "mount": student.camera.mount,
        },
        "exam_duration_sec": playbook.duration_sec if gate_res.admitted else 0.0,
        "gate": {
            "admitted": gate_res.admitted,
            "attempts_used": gate_res.attempts_used,
            "time_spent_sec": gate_res.time_spent_sec,
            "has_admission_token": gate_res.admission_token is not None,
            "rejection_reasons": gate_res.rejection_reasons,
            "guidance_matches": gate_res.guidance_matches,
            "guidance_total": gate_res.guidance_total,
        },
        "emitted_cards": emitted_cards,
        "blocking_alert_count": blocking_cnt,
        "contextual_alert_count": contextual_cnt,
        "truth_intervals": truth_intervals,
        "blind_intervals": blind_intervals,
        "desk_review": desk_review,
        "passed": len(failures) == 0,
        "failures": failures,
    }


def _summarize_cohort_by_origin(student_outcomes: list[dict]) -> dict:
    by_origin_cards: dict[str, list[dict]] = defaultdict(list)
    by_origin_truths: dict[str, list[dict]] = defaultdict(list)
    by_origin_dur: dict[str, float] = defaultdict(float)

    for stu in student_outcomes:
        key = "+".join(sorted(stu.get("origins_used") or ["unknown"]))
        by_origin_dur[key] += float(stu.get("exam_duration_sec", 0.0))
        by_origin_cards[key].extend(stu.get("emitted_cards", []))
        by_origin_truths[key].extend(stu.get("truth_intervals", []))

    return {
        key: summarize_emitted_episodes(by_origin_cards[key], by_origin_truths[key], by_origin_dur[key])
        for key in sorted(by_origin_dur)
    }


def run_playbook(
    playbook: ExamPlaybook,
    *,
    backend: str = "heuristic",
    offline_only: bool = True,
    force_synthetic: bool = False,
    local_override_dir: Path | None = None,
    overlay_paths: list[Path] | None = None,
    seed: int = 2026,
    output_json: Path | None = None,
    output_md: Path | None = None,
) -> dict:
    registry = AssetRegistry.from_file(
        overlay_paths=overlay_paths or (),
        local_override_dir=local_override_dir,
        force_synthetic=force_synthetic,
    )
    fetcher = AssetFetcher(
        offline_only=offline_only,
        force_synthetic=force_synthetic,
        local_override_dir=local_override_dir,
    )
    clip_reader = VideoClipReader()

    with BenchmarkModels(backend=backend) as models, inference_sandbox() as sandbox:
        student_outcomes = [
            _execute_student_in_cohort(
                student=stu,
                playbook=playbook,
                session_id=5000 + idx,
                exam_id=701,
                registry=registry,
                fetcher=fetcher,
                clip_reader=clip_reader,
                models=models,
                sandbox=sandbox,
                seed=seed + idx * 17,
            )
            for idx, stu in enumerate(playbook.students, start=1)
        ]

    real_metrics = compute_real_life_proctoring_metrics(student_outcomes)
    by_origin = _summarize_cohort_by_origin(student_outcomes)
    passed_cnt = sum(1 for s in student_outcomes if s["passed"])
    report = {
        "schema_version": "2026-12-examscript-report-v1",
        "exam_title": playbook.title,
        "playbook": playbook.source_path,
        "backend": backend,
        "gate_mode": "scripted_pose_and_identity",
        "resolved_media": fetcher.resolved_media,
        "object_overlays": [a.params.get("kind", "cell_phone") for s in playbook.students
                            for a in s.actions if a.verb == "PEEK_OBJECT"],
        "catalog_sha256": registry.catalog_sha256,
        "students_total": len(student_outcomes),
        "students_passed": passed_cnt,
        "students_failed": len(student_outcomes) - passed_cnt,
        "real_life_metrics": real_metrics,
        "by_asset_origin": by_origin,
        "students": student_outcomes,
    }
    if output_json is not None:
        output_json.parent.mkdir(parents=True, exist_ok=True)
        output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if output_md is not None:
        output_md.parent.mkdir(parents=True, exist_ok=True)
        output_md.write_text(render_cohort_markdown(report), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("playbook", type=Path, help="Path to an ExamScript (.exam) playbook file")
    parser.add_argument("--backend", choices=("heuristic", "real"), default="heuristic")
    parser.add_argument("--offline-only", action="store_true")
    parser.add_argument("--force-synthetic", action="store_true")
    parser.add_argument(
        "--use-real-pack",
        action="store_true",
        help="Auto-prepare and resolve clips from the SHA-256-verified Real Open-Licensed Mini-Dataset.",
    )
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument(
        "--output-json",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "cohort_report.json",
    )
    parser.add_argument(
        "--output-md",
        type=Path,
        default=REPO_ROOT / "tests" / "ai_realism" / "results" / "cohort_report.md",
    )
    args = parser.parse_args()
    local_dir: Path | None = None
    if args.use_real_pack and args.force_synthetic:
        parser.error("--use-real-pack conflicts with --force-synthetic")
    if args.use_real_pack:
        from .scripts.prepare_real_mini_dataset import DEFAULT_PACK_DIR, build_real_mini_dataset

        build_real_mini_dataset()
        local_dir = DEFAULT_PACK_DIR

    pb = parse_examscript(args.playbook.read_text(encoding="utf-8-sig"), source_path=args.playbook.name)
    rep = run_playbook(
        pb,
        backend=args.backend,
        offline_only=args.offline_only,
        force_synthetic=args.force_synthetic,
        local_override_dir=local_dir,
        seed=args.seed,
        output_json=args.output_json,
        output_md=args.output_md,
    )
    m = rep["real_life_metrics"]
    print(
        f"[ExamScript] {rep['exam_title']}: students_passed={rep['students_passed']}/{rep['students_total']} "
        f"ATA_max={m['gate_ux']['attempts_to_admit']['max']} "
        f"HMSCPR={m['teacher_workload']['honest_messy_clean_pass_rate']} "
        f"review_min_per_20={m['teacher_workload']['review_minutes_per_20_students']} -> {args.output_md}"
    )


if __name__ == "__main__":
    main()
