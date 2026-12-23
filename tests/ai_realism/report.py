"""Episode-level scientific report generator (JSON + Markdown) stratified by asset origin."""
from __future__ import annotations

from collections import defaultdict
import datetime
import json
import math
from pathlib import Path
import platform


def _overlaps(a_start: float, a_end: float, b_start: float, b_end: float) -> bool:
    return a_start <= b_end and b_start <= a_end


def _pct(values: list[float], fraction: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return round(ordered[max(0, math.ceil(len(ordered) * fraction) - 1)], 3)


def summarize_emitted_episodes(
    emitted_cards: list[dict],
    truth_rows: list[dict],
    total_duration_seconds: float,
) -> dict:
    total_hours = max(total_duration_seconds / 3600.0, 0.0)
    truth_by_type: dict[str, list[dict]] = defaultdict(list)
    for row in truth_rows:
        truth_by_type[str(row["type"])].append({
            "session": str(row["session"]),
            "start": float(row["start"]),
            "end": float(row["end"]),
            "type": str(row["type"]),
        })

    cards_by_type: dict[str, list[dict]] = defaultdict(list)
    for card in emitted_cards:
        cards_by_type[str(card["type"])].append(card)

    all_types = sorted(set(truth_by_type) | set(cards_by_type))

    def summarize_one(cards: list[dict], truths: list[dict]) -> dict:
        matched_card_ids: set[int] = set()
        delays: list[float] = []
        matched_truths = 0
        cards_per_truth: list[int] = []
        for truth in truths:
            overlapping = [
                (cid, card)
                for cid, card in enumerate(cards)
                if str(card["session"]) == truth["session"]
                and _overlaps(float(card["start"]), float(card["end"]), truth["start"], truth["end"])
            ]
            if overlapping:
                matched_truths += 1
                cards_per_truth.append(len(overlapping))
                first_ts = min(float(card["first_emitted_ts"]) for _, card in overlapping)
                delays.append(max(0.0, first_ts - truth["start"]))
                for cid, _ in overlapping:
                    matched_card_ids.add(cid)
        false_cards = len(cards) - len(matched_card_ids)
        return {
            "emitted_cards": len(cards),
            "false_cards": false_cards,
            "false_cards_per_hour": round(false_cards / total_hours, 3) if total_hours > 0 else None,
            "true_intervals": len(truths),
            "matched_intervals": matched_truths,
            "episode_recall": round(matched_truths / len(truths), 4) if truths else None,
            "cards_per_true_interval": round(sum(cards_per_truth) / len(cards_per_truth), 3)
            if cards_per_truth
            else None,
            "detection_delay_seconds": {
                "count": len(delays),
                "p50": _pct(delays, 0.50),
                "p95": _pct(delays, 0.95),
                "max": round(max(delays), 3) if delays else None,
            },
        }

    per_type = {kind: summarize_one(cards_by_type[kind], truth_by_type[kind]) for kind in all_types}
    overall_false = sum(v["false_cards"] for v in per_type.values())
    overall_matched = sum(v["matched_intervals"] for v in per_type.values())
    overall_true = sum(v["true_intervals"] for v in per_type.values())
    overall_delays: list[float] = []
    overall_cpt: list[int] = []
    for kind in all_types:
        cards = cards_by_type[kind]
        for truth in truth_by_type[kind]:
            ov = [
                c
                for c in cards
                if str(c["session"]) == truth["session"]
                and _overlaps(float(c["start"]), float(c["end"]), truth["start"], truth["end"])
            ]
            if ov:
                overall_cpt.append(len(ov))
                overall_delays.append(max(0.0, min(float(c["first_emitted_ts"]) for c in ov) - truth["start"]))

    return {
        "total_duration_seconds": round(total_duration_seconds, 2),
        "total_hours": round(total_hours, 4),
        "overall": {
            "emitted_cards": len(emitted_cards),
            "false_cards": overall_false,
            "false_cards_per_hour": round(overall_false / total_hours, 3) if total_hours > 0 else None,
            "true_intervals": overall_true,
            "matched_intervals": overall_matched,
            "episode_recall": round(overall_matched / overall_true, 4) if overall_true else None,
            "cards_per_true_interval": round(sum(overall_cpt) / len(overall_cpt), 3) if overall_cpt else None,
            "detection_delay_seconds": {
                "count": len(overall_delays),
                "p50": _pct(overall_delays, 0.50),
                "p95": _pct(overall_delays, 0.95),
                "max": round(max(overall_delays), 3) if overall_delays else None,
            },
        },
        "per_type": per_type,
    }


def build_benchmark_report(
    *,
    backend: str,
    catalog_sha256: str,
    seed: int,
    scenario_results: list[dict],
    load_benchmark: dict | None = None,
) -> dict:
    all_cards: list[dict] = []
    all_truths: list[dict] = []
    total_dur = 0.0
    frame_latencies: list[float] = []
    by_origin_cards: dict[str, list[dict]] = defaultdict(list)
    by_origin_truths: dict[str, list[dict]] = defaultdict(list)
    by_origin_dur: dict[str, float] = defaultdict(float)

    for item in scenario_results:
        dur = float(item["duration_sec"])
        total_dur += dur
        all_cards.extend(item["emitted_cards"])
        all_truths.extend(item["truth_intervals"])
        frame_latencies.extend(item.get("frame_latencies_ms", []))
        origin_key = "+".join(sorted(item.get("origins_used") or ["unknown"]))
        by_origin_dur[origin_key] += dur
        by_origin_cards[origin_key].extend(item["emitted_cards"])
        by_origin_truths[origin_key].extend(item["truth_intervals"])

    summary = summarize_emitted_episodes(all_cards, all_truths, total_dur)
    by_origin = {
        origin_key: summarize_emitted_episodes(
            by_origin_cards[origin_key],
            by_origin_truths[origin_key],
            by_origin_dur[origin_key],
        )
        for origin_key in sorted(by_origin_dur)
    }

    passed = sum(1 for r in scenario_results if r["passed"])
    return {
        "schema_version": "2026-12-ai-realism-report-v1",
        "generated_at_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "backend": backend,
        "seed": seed,
        "catalog_sha256": catalog_sha256,
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
        },
        "scenarios_total": len(scenario_results),
        "scenarios_passed": passed,
        "scenarios_failed": len(scenario_results) - passed,
        "frame_latency_ms": {
            "count": len(frame_latencies),
            "p50": _pct(frame_latencies, 0.50),
            "p95": _pct(frame_latencies, 0.95),
            "max": round(max(frame_latencies), 3) if frame_latencies else None,
        },
        "episode_metrics": summary,
        "by_asset_origin": by_origin,
        "biometric_load": load_benchmark,
        "scenarios": [
            {k: v for k, v in item.items() if k != "frame_latencies_ms"}
            for item in scenario_results
        ],
    }


def render_markdown_report(report: dict) -> str:
    ov = report["episode_metrics"]["overall"]
    lat = report["frame_latency_ms"]
    lines = [
        "# ExamGuardian AI Realism Evaluation Report",
        "",
        f"- **Backend:** `{report['backend']}`",
        f"- **Seed:** `{report['seed']}`",
        f"- **Catalog SHA-256:** `{report['catalog_sha256'][:16]}...`",
        f"- **Scenarios passed:** `{report['scenarios_passed']} / {report['scenarios_total']}`",
        f"- **Simulated exam duration:** `{report['episode_metrics']['total_duration_seconds']} s` (`{report['episode_metrics']['total_hours']} h`)",
        f"- **Frame latency:** p50 `{lat['p50']} ms`, p95 `{lat['p95']} ms`, max `{lat['max']} ms`",
        "",
        "## Overall Episode Metrics",
        "",
        "| Metric | Value |",
        "| --- | --- |",
        f"| Episode Recall | `{ov['episode_recall']}` (`{ov['matched_intervals']} / {ov['true_intervals']}`) |",
        f"| Emitted Cards | `{ov['emitted_cards']}` |",
        f"| False Cards | `{ov['false_cards']}` (`{ov['false_cards_per_hour']}` FP/h) |",
        f"| Cards per True Interval | `{ov['cards_per_true_interval']}` |",
        f"| Detection Delay (p50 / p95 / max) | `{ov['detection_delay_seconds']['p50']} s` / `{ov['detection_delay_seconds']['p95']} s` / `{ov['detection_delay_seconds']['max']} s` |",
        "",
        "## Per-Signal Breakdown",
        "",
        "| Signal Type | Recall | Matched / True | False Cards | Cards / Interval | Delay p95 (s) |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for kind, row in report["episode_metrics"]["per_type"].items():
        lines.append(
            f"| `{kind}` | `{row['episode_recall']}` | `{row['matched_intervals']}/{row['true_intervals']}` "
            f"| `{row['false_cards']}` | `{row['cards_per_true_interval']}` | `{row['detection_delay_seconds']['p95']}` |"
        )

    lines.extend([
        "",
        "## Stratified by Asset Origin (Scientific Separation)",
        "",
        "| Origin Combination | Duration (s) | Recall | False Cards | FP/h |",
        "| --- | --- | --- | --- | --- |",
    ])
    for origin_key, block in report["by_asset_origin"].items():
        b_ov = block["overall"]
        lines.append(
            f"| `{origin_key}` | `{block['total_duration_seconds']}` | `{b_ov['episode_recall']}` "
            f"| `{b_ov['false_cards']}` | `{b_ov['false_cards_per_hour']}` |"
        )

    lines.extend([
        "",
        "## Scenario Results",
        "",
        "| Scenario | Category | Status | Emitted Types | Assertions / Notes |",
        "| --- | --- | --- | --- | --- |",
    ])
    for sc in report["scenarios"]:
        status = "PASS" if sc["passed"] else "FAIL"
        emitted_types = ", ".join(sorted({c["type"] for c in sc["emitted_cards"]})) or "none"
        notes = "; ".join(sc["failures"]) if sc["failures"] else "ok"
        lines.append(f"| `{sc['id']}` | `{sc['category']}` | **{status}** | `{emitted_types}` | {notes} |")

    if report.get("biometric_load"):
        bl = report["biometric_load"]
        lines.extend([
            "",
            "## Multi-Student Biometric Concurrency",
            "",
            f"- **Concurrent students:** `{bl['students']}` (`{bl['processed_frames']}/{bl['scheduled_frames']}` frames, `{bl['errors']}` errors)",
            f"- **Identity checks executed:** `{bl['identity_checks_executed']}`",
            f"- **Throughput:** `{bl['effective_fps_throughput']} frames/s` (p50 `{bl['frame_latency_ms']['p50']} ms`, p95 `{bl['frame_latency_ms']['p95']} ms`)",
        ])

    return "\n".join(lines) + "\n"


def write_reports(report: dict, output_json: Path, output_md: Path | None = None) -> None:
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    if output_md is not None:
        output_md.parent.mkdir(parents=True, exist_ok=True)
        output_md.write_text(render_markdown_report(report), encoding="utf-8")
