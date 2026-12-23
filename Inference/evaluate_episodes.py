"""Episode-level evaluation CLI over frame predictions JSONL and ground-truth CSV.

Predictions JSONL rows:
  {"session": "s1", "relative_ts": 0, "predicted": ["cell_phone"], "quality_reason": null, "sample_interval": 1}

Ground-truth CSV columns:
  session,start,end,type
"""
import argparse
from collections import defaultdict
import csv
import json
import math
from pathlib import Path

from core.episodes import VIDEO_TYPES, advance

QUALITY_UNKNOWN = frozenset({
    "face_missing", "multiple_faces", "looking_down", "looking_away_left",
    "looking_away_right", "camera_off_center", "identity_uncertain",
})


def percentile(values, fraction):
    if not values:
        return None
    return round(sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)], 3)


def _overlaps(a_start, a_end, b_start, b_end):
    return a_start <= b_end and b_start <= a_end


def evaluate_episodes(predictions, truth_rows, identity_interval=60):
    by_session = defaultdict(list)
    for row in predictions:
        by_session[str(row["session"])].append(row)

    emitted = {}
    duration_seconds = 0.0
    for session, rows in by_session.items():
        rows.sort(key=lambda r: float(r["relative_ts"]))
        if len(rows) >= 2:
            duration_seconds += max(0.0, float(rows[-1]["relative_ts"]) - float(rows[0]["relative_ts"]))
        elif rows:
            duration_seconds += float(rows[0].get("sample_interval", 1))
        state = {}
        for row in rows:
            ts = float(row["relative_ts"])
            interval = int(row.get("sample_interval", 1) or 1)
            quality = row.get("quality_reason")
            predicted = list(row.get("predicted") or [])
            candidates = {}
            for kind in predicted:
                candidates[kind] = {"type": kind, "confidence": 0.0, "metadata": {}}
            evaluated = set(VIDEO_TYPES) | set(candidates)
            unknown = set()
            if quality and quality not in ("no_face", "multiple_faces"):
                unknown = set(QUALITY_UNKNOWN)
                evaluated -= unknown
                candidates = {k: v for k, v in candidates.items() if k not in unknown}
            updates = advance(
                state, candidates, evaluated, ts, unknown=unknown,
                sample_interval=interval, identity_interval=identity_interval,
            )
            for upd in updates:
                ep = upd["metadata"]["episode"]
                eid = upd["event_id"]
                emitted[eid] = {
                    "session": session,
                    "type": upd["type"],
                    "start": float(ep["start"]),
                    "end": float(ep["last_observed"]),
                    "first_emitted_ts": emitted[eid]["first_emitted_ts"] if eid in emitted else ts,
                }

    total_hours = max(duration_seconds / 3600.0, 0.0)
    truth_by_type = defaultdict(list)
    for row in truth_rows:
        truth_by_type[row["type"]].append({
            "session": str(row["session"]),
            "start": float(row["start"]),
            "end": float(row["end"]),
            "type": row["type"],
        })

    cards_by_type = defaultdict(list)
    for card in emitted.values():
        cards_by_type[card["type"]].append(card)

    all_types = sorted(set(truth_by_type) | set(cards_by_type))

    def summarize(cards, truths):
        matched_cards = set()
        delays = []
        matched_truths = 0
        cards_per_truth = []
        for idx_t, truth in enumerate(truths):
            overlapping = [
                (cid, card) for cid, card in enumerate(cards)
                if card["session"] == truth["session"]
                and _overlaps(card["start"], card["end"], truth["start"], truth["end"])
            ]
            if overlapping:
                matched_truths += 1
                cards_per_truth.append(len(overlapping))
                first_ts = min(card["first_emitted_ts"] for _, card in overlapping)
                delays.append(max(0.0, first_ts - truth["start"]))
                for cid, _ in overlapping:
                    matched_cards.add(cid)
        false_cards = len(cards) - len(matched_cards)
        return {
            "total_hours": round(total_hours, 4),
            "false_cards": false_cards,
            "false_cards_per_hour": round(false_cards / total_hours, 3) if total_hours > 0 else None,
            "true_intervals": len(truths),
            "matched_intervals": matched_truths,
            "episode_recall": round(matched_truths / len(truths), 4) if truths else None,
            "cards_per_true_interval": round(sum(cards_per_truth) / len(cards_per_truth), 3) if cards_per_truth else None,
            "detection_delay_seconds": {
                "count": len(delays),
                "p50": percentile(delays, 0.50),
                "p95": percentile(delays, 0.95),
                "max": round(max(delays), 3) if delays else None,
            },
        }

    per_type = {kind: summarize(cards_by_type[kind], truth_by_type[kind]) for kind in all_types}
    all_cards = [c for kind in all_types for c in cards_by_type[kind]]
    all_truths = [t for kind in all_types for t in truth_by_type[kind]]

    # Overall match must require matching type as well as session and overlap.
    overall_false = sum(item["false_cards"] for item in per_type.values())
    overall_matched = sum(item["matched_intervals"] for item in per_type.values())
    overall_delays = []
    overall_card_counts = []
    for kind in all_types:
        cards = cards_by_type[kind]
        for truth in truth_by_type[kind]:
            overlapping = [
                card for card in cards
                if card["session"] == truth["session"]
                and _overlaps(card["start"], card["end"], truth["start"], truth["end"])
            ]
            if overlapping:
                overall_card_counts.append(len(overlapping))
                overall_delays.append(max(0.0, min(c["first_emitted_ts"] for c in overlapping) - truth["start"]))

    return {
        "total_hours": round(total_hours, 4),
        "overall": {
            "total_hours": round(total_hours, 4),
            "false_cards": overall_false,
            "false_cards_per_hour": round(overall_false / total_hours, 3) if total_hours > 0 else None,
            "true_intervals": len(all_truths),
            "matched_intervals": overall_matched,
            "episode_recall": round(overall_matched / len(all_truths), 4) if all_truths else None,
            "cards_per_true_interval": round(sum(overall_card_counts) / len(overall_card_counts), 3) if overall_card_counts else None,
            "detection_delay_seconds": {
                "count": len(overall_delays),
                "p50": percentile(overall_delays, 0.50),
                "p95": percentile(overall_delays, 0.95),
                "max": round(max(overall_delays), 3) if overall_delays else None,
            },
            "emitted_cards": len(all_cards),
        },
        "per_type": per_type,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path, help="Path to frame predictions JSONL")
    parser.add_argument("truth", type=Path, help="Path to ground-truth intervals CSV")
    parser.add_argument("--output", type=Path, required=True, help="Output JSON report path")
    parser.add_argument("--identity-interval", type=int, default=60)
    args = parser.parse_args()

    predictions = [
        json.loads(line)
        for line in args.predictions.read_text(encoding="utf-8-sig").splitlines()
        if line.strip()
    ]
    with args.truth.open("r", encoding="utf-8-sig", newline="") as handle:
        truth_rows = list(csv.DictReader(handle))

    report = evaluate_episodes(predictions, truth_rows, identity_interval=args.identity_interval)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
