"""Pass criteria for the pinned media fixtures. No model or Docker dependencies."""


def ravdess_passed(actors, matrices, rolls, tilted):
    expected = {"development": 4, "holdout": 8}
    for split, size in expected.items():
        rows = [a for a in actors if a["split"] == split]
        if len(rows) != size or any(
            a["match"] != a["samples"] or a["samples"] < 3
            or a["inconclusive"] or a["mismatch"] for a in rows
        ):
            return False
    if len({a["actor"] for a in actors}) != 12 or sum(a["samples"] for a in actors) != 38:
        return False
    for scope, pairs in (("holdout_only", 56), ("all_12_actors", 132)):
        row = matrices[scope]
        if row["pairs"] != pairs or row["rejected"] != pairs or row["inconclusive"] or row["false_accept"]:
            return False
    for degrees in ("0", "28", "40", "58"):
        row = rolls[degrees]["with_roll_alignment"]
        if row["mismatch"] or row["match"] != (0 if degrees == "58" else 8):
            return False
    return rolls["58"]["deferred_before_compare"] == 8 and all(
        tilted[direction][degrees]["match"] == 8
        for direction in ("reference", "current") for degrees in ("28", "40")
    )


def reviews_complete(sessions, expected_clips):
    if len(sessions) != 2 or expected_clips <= 0:
        return False
    for session in sessions:
        for name in ("camera", "desk", "screen"):
            stream = session["streams"][name]
            if stream["chunks"] != expected_clips:
                return False
            if name != "screen" and (
                len(stream["statuses"]) != expected_clips
                or any(status not in ("review", "clear") for status in stream["statuses"])
            ):
                return False
    return True


def qt_media_passed(sessions, expected_clips, pending):
    if pending != 0 or not reviews_complete(sessions, expected_clips):
        return False
    honest, other = sessions
    return (
        all(s["identity_checks"] > 0 and s["evidence_status"] == "Delivered"
            and s["score"] == s["expected_score"]
            and s["decoded_first_frame_rgb_bytes"] == 640 * 360 * 3 for s in sessions)
        and bool(honest["last_identity_verified_at"])
        and not honest["live_violation_types"]
        and honest["streams"]["desk"]["phone_flagged_clips"] == 0
        and honest["streams"]["desk"]["paper_changes"] > 0
        and other["last_identity_verified_at"] is None
        and {"identity_uncertain", "voice_activity"}.issubset(other["live_violation_types"])
        and other["streams"]["desk"]["phone_flagged_clips"] > 0
    )
