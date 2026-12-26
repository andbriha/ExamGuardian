"""Custom real-life operational proctoring metrics (beyond textbook frame Precision/Recall)."""
from __future__ import annotations

import math


# Contextual signals that do NOT block Acceptance or force full manual review unless confirmed
CONTEXTUAL_TYPES = frozenset({
    "camera_off_center",
    "looking_away_left",
    "looking_away_right",
    "looking_down",
    "looking_away",
    "app_switched",
    "environment_restored",
    "recording_resumed",
    "spoofed_process",
    "background_noise",
})


def _pct(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * fraction) - 1)], 2)


def is_blocking_alert(violation_type: str) -> bool:
    return violation_type not in CONTEXTUAL_TYPES


def compute_real_life_proctoring_metrics(student_outcomes: list[dict]) -> dict:
    """Compute 8 operational UX, teacher-workload, and blind-spot metrics from a cohort run."""
    honest_legit = [s for s in student_outcomes if s["role"] == "honest"]
    cheaters = [s for s in student_outcomes if s["role"] == "cheater"]
    spoofers = [s for s in student_outcomes if s["role"] == "spoofer"]
    non_spoofers = honest_legit + cheaters

    # 1. Gate Attempts-to-Admit (ATA) & False Gate Lockout Rate (FGLR)
    admitted_legit = [s for s in non_spoofers if s["gate"]["admitted"]]
    ata_values = [float(s["gate"]["attempts_used"]) for s in admitted_legit]
    false_lockouts = sum(1 for s in non_spoofers if not s["gate"]["admitted"])
    fglr = round(false_lockouts / len(non_spoofers), 4) if non_spoofers else 0.0

    spoof_blocked = sum(1 for s in spoofers if not s["gate"]["admitted"])
    spoof_block_rate = round(spoof_blocked / len(spoofers), 4) if spoofers else None

    # 2. Gate Guidance Actionability Rate (GGAR)
    g_matches = sum(int(s["gate"]["guidance_matches"]) for s in student_outcomes)
    g_total = sum(int(s["gate"]["guidance_total"]) for s in student_outcomes)
    ggar = round(g_matches / g_total, 4) if g_total > 0 else None

    # 3. Time-to-First-Question (TTFQ in seconds)
    ttfq_values = [float(s["gate"]["time_spent_sec"]) for s in admitted_legit]

    # 4. Honest Messy-Student Clean-Pass Rate (HMSCPR)
    admitted_honest = [s for s in honest_legit if s["gate"]["admitted"]]
    clean_honest = sum(1 for s in admitted_honest if s["blocking_alert_count"] == 0)
    hmscpr = round(clean_honest / len(admitted_honest), 4) if admitted_honest else None

    # 5. Teacher Review Burden (TRB — estimated post-exam minutes normalized to a 20-student class)
    # Operational cost model: 45s per blocking episode card (open clip, watch [-5s..+15s], write note),
    # 10s per contextual notice (glance at timeline).
    admitted_count = max(1, len(admitted_legit))
    total_blocking = sum(int(s["blocking_alert_count"]) for s in admitted_legit)
    total_contextual = sum(int(s["contextual_alert_count"]) for s in admitted_legit)
    raw_review_seconds = total_blocking * 45.0 + total_contextual * 10.0
    review_minutes_this_cohort = round(raw_review_seconds / 60.0, 2)
    review_minutes_per_20_students = round((raw_review_seconds / admitted_count) * 20.0 / 60.0, 2)

    # Honest-only wasted teacher minutes per 20 honest students
    honest_blocking = sum(int(s["blocking_alert_count"]) for s in admitted_honest)
    honest_contextual = sum(int(s["contextual_alert_count"]) for s in admitted_honest)
    wasted_honest_blocking_min_per_20 = (
        round(((honest_blocking * 45.0) / len(admitted_honest)) * 20.0 / 60.0, 2)
        if admitted_honest
        else 0.0
    )
    wasted_honest_min_per_20 = (
        round(((honest_blocking * 45.0 + honest_contextual * 10.0) / len(admitted_honest)) * 20.0 / 60.0, 2)
        if admitted_honest
        else 0.0
    )

    # 6. Incident Fragmentation Index (IFI) & 7. Evidence Seek Hit-Rate (ESHR)
    matched_true_incidents = 0
    matching_cards_total = 0
    seek_hits = 0
    total_true_incidents = 0

    for s in admitted_legit:
        cards = s["emitted_cards"]
        for truth in s["truth_intervals"]:
            total_true_incidents += 1
            t_start, t_end, t_kind = float(truth["start"]), float(truth["end"]), truth["type"]
            ov = [
                c for c in cards
                if c["type"] == t_kind and float(c["start"]) <= t_end and t_start <= float(c["end"])
            ]
            if ov:
                matched_true_incidents += 1
                matching_cards_total += len(ov)
                # Seek hit: card start timestamp lands within [-2s, +6s] of actual physical event onset
                earliest = min(float(c["start"]) for c in ov)
                if -2.0 <= (earliest - t_start) <= 6.0:
                    seek_hits += 1

    ifi = round(matching_cards_total / matched_true_incidents, 3) if matched_true_incidents > 0 else None
    eshr = round(seek_hits / matched_true_incidents, 4) if matched_true_incidents > 0 else None
    incident_recall = round(matched_true_incidents / total_true_incidents, 4) if total_true_incidents > 0 else None

    # 8. Unflagged Blindness Ratio (UBR) — % of dark/out-of-FOV seconds that slipped by without any coverage/missing alert
    blind_sec_total = 0.0
    unflagged_blind_sec = 0.0
    total_exam_sec = max(1.0, sum(float(s["exam_duration_sec"]) for s in admitted_legit))
    for s in admitted_legit:
        cards = s["emitted_cards"]
        for b_int in s.get("blind_intervals", []):
            b_start, b_end = float(b_int["start"]), float(b_int["end"])
            dur = max(0.0, b_end - b_start)
            if dur < 6.0:
                continue  # Sub-window transient (e.g. 3s pen pickup) is intentionally tolerated
            blind_sec_total += dur
            flagged = any(
                c["type"] in ("face_missing", "analysis_unavailable")
                and float(c["start"]) <= b_end
                and b_start <= float(c["end"])
                for c in cards
            )
            if not flagged:
                unflagged_blind_sec += dur

    ubr = round(unflagged_blind_sec / total_exam_sec, 4)

    return {
        "gate_ux": {
            "attempts_to_admit": {
                "p50": _pct(ata_values, 0.50),
                "p95": _pct(ata_values, 0.95),
                "max": round(max(ata_values), 0) if ata_values else None,
            },
            "false_gate_lockout_rate": fglr,
            "spoof_gate_block_rate": spoof_block_rate,
            "guidance_actionability_rate": ggar,
            "time_to_first_question_sec": {
                "p50": _pct(ttfq_values, 0.50),
                "p95": _pct(ttfq_values, 0.95),
                "max": round(max(ttfq_values), 2) if ttfq_values else None,
            },
        },
        "teacher_workload": {
            "honest_messy_clean_pass_rate": hmscpr,
            "review_minutes_this_cohort": review_minutes_this_cohort,
            "review_minutes_per_20_students": review_minutes_per_20_students,
            "wasted_honest_blocking_minutes_per_20_students": wasted_honest_blocking_min_per_20,
            "wasted_honest_minutes_per_20_students": wasted_honest_min_per_20,
        },
        "detection_and_timeline_quality": {
            "scripted_incident_recall": incident_recall,
            "incident_fragmentation_index": ifi,
            "evidence_seek_hit_rate": eshr,
            "unflagged_blindness_ratio": ubr,
            "sustained_blind_seconds": round(blind_sec_total, 2),
        },
    }


def render_cohort_markdown(report: dict) -> str:
    m = report["real_life_metrics"]
    g = m["gate_ux"]
    tw = m["teacher_workload"]
    dq = m["detection_and_timeline_quality"]

    lines = [
        f"# ExamScript Cohort Report: `{report['exam_title']}`",
        "",
        f"- **Playbook:** `{report['playbook']}`",
        f"- **Backend:** `{report['backend']}` · **Students:** `{report['students_total']}` · **Passed assertions:** `{report['students_passed']}/{report['students_total']}`",
        "",
        "## Real-Life Operational Proctoring Metrics",
        "",
        "Simulation only. Gate outcomes use controlled pose and identity responses even with real model weights. "
        "Review time is an estimate. Each student story runs sequentially.",
        "",
        "| Operational Dimension | Metric | Measured Value | Target / Interpretation |",
        "| --- | --- | --- | --- |",
        f"| **Gate Check-In Friction** | Attempts-to-Admit (`p50 / p95 / max`) | `{g['attempts_to_admit']['p50']} / {g['attempts_to_admit']['p95']} / {g['attempts_to_admit']['max']}` | Captures 1..10 retry struggles under bad lighting/angles |",
        f"| **Gate Fairness** | False Gate Lockout Rate (`FGLR`) | `{g['false_gate_lockout_rate']}` | `0.0` = no legitimate student permanently locked out |",
        f"| **Gate Security** | Spoof Gate Block Rate | `{g['spoof_gate_block_rate']}` | `1.0` = 100% photo/replay attackers stopped at check-in |",
        f"| **Gate UX Feedback** | Guidance Actionability (`GGAR`) | `{g['guidance_actionability_rate']}` | `%` of rejections naming the exact camera/lighting fix |",
        f"| **Gate Delay** | Time-to-First-Question (`p50 / p95`) | `{g['time_to_first_question_sec']['p50']} s / {g['time_to_first_question_sec']['p95']} s` | Check-in time lost before Question 1 |",
        f"| **Honest Student Fairness** | Honest Messy Clean-Pass Rate (`HMSCPR`) | `{tw['honest_messy_clean_pass_rate']}` | `%` of honest messy students finishing with `0` blocking alerts |",
        f"| **Professor Workload** | Teacher Review Burden (`per 20 students`) | `{tw['review_minutes_per_20_students']} min` (wasted on honest: `{tw['wasted_honest_minutes_per_20_students']} min`) | Estimated human review time (`45s` blocking + `10s` context) |",
        f"| **Anti-Spam Grouping** | Incident Fragmentation Index (`IFI`) | `{dq['incident_fragmentation_index']}` | `1.0` = 1 card per continuous real-world incident |",
        f"| **Video Sync Accuracy** | Evidence Seek Hit-Rate (`ESHR`) | `{dq['evidence_seek_hit_rate']}` | `%` of cards landing within `[-2s, +6s]` of action onset |",
        f"| **Cheating Recall** | Scripted Incident Recall | `{dq['scripted_incident_recall']}` | Fraction of sustained cheating actions caught |",
        f"| **Blind-Spot Safety** | Unflagged Blindness Ratio (`UBR`) | `{dq['unflagged_blindness_ratio']}` | `0.0` = sustained darkness/ducking always flagged for review |",
        "",
        "## Per-Student Story Breakdown",
        "",
        "| Student | Role | Origins | Camera Rig | Gate (`Admitted / Tries / Time`) | Blocking / Context Alerts | Status |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for s in report["students"]:
        rig = s["camera_rig"]
        rig_txt = f"FOV {rig['fov_deg']}°, pitch {rig['pitch_deg']:+}°, yaw {rig['yaw_deg']:+}°"
        gt = s["gate"]
        gate_txt = f"{'Yes' if gt['admitted'] else 'Blocked'} / {gt['attempts_used']} / {gt['time_spent_sec']}s"
        al_types = ", ".join(sorted({c["type"] for c in s["emitted_cards"]})) or "none"
        origins_txt = "+".join(s.get("origins_used") or ["procedural"])
        st = "PASS" if s["passed"] else f"FAIL ({'; '.join(s['failures'])})"
        lines.append(
            f"| `{s['name']}` | `{s['role']}` | `{origins_txt}` | {rig_txt} | {gate_txt} | "
            f"`{s['blocking_alert_count']}` / `{s['contextual_alert_count']}` (`{al_types}`) | **{st}** |"
        )
    lines.extend(["", "## Resolved input files", ""])
    for asset, data in sorted(report.get("resolved_media", {}).items()):
        lines.append(f"- `{asset}` ({data['source']}) — `{data['file']}` — SHA-256 `{data['sha256']}`")
    if report.get("object_overlays"):
        lines.append("Scripted object overlays (synthetic) — " + ", ".join(report["object_overlays"]))
    if report.get("by_asset_origin"):
        lines.extend([
            "",
            "## Stratified by Asset Origin (Scientific Separation)",
            "",
            "| Origin Combination | Exam Duration (s) | Incident Recall | Emitted Cards |",
            "| --- | --- | --- | --- |",
        ])
        for origin_key, block in report["by_asset_origin"].items():
            ov = block["overall"]
            lines.append(
                f"| `{origin_key}` | `{block['total_duration_seconds']}` | `{ov['episode_recall']}` | `{ov['emitted_cards']}` |"
            )
    return "\n".join(lines) + "\n"
