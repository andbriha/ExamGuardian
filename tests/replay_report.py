"""Score teacher-visible events against scripted windows, independently of HTTP success."""

from collections import Counter, defaultdict
import hashlib
import json
import os
import time

import contract_client as core
from replay_diagnostics import ai_script, checked, log, resources
from replay_media import profile, SCENES
from test_ai_http_contract import call


def score_live(students, minutes, read):
    results = defaultdict(Counter)
    kinds = Counter()
    moments = defaultdict(Counter)
    for s in students:
        events = read(f"/api/Violations/by-session/{s.sid}")
        samples = defaultdict(list)
        for event in events:
            assert event["examSessionId"] == s.sid
            kind = event["violationType"]
            kinds[kind] += 1
            meta = json.loads(event["metadata"] or "{}")
            # Voice timestamps refer to the rolling window. Use the first
            # triggered window end to compare against the speech interval.
            tick = meta.get("episode", {}).get("start", event["relativeTimestampSeconds"])
            samples[kind].append(tick)
        for minute in range(minutes):
            base = minute * 60
            _, mode, _, audio = profile(s.i, minute)
            for code, label, kinds_for_scene in (
                (1, "absence", ("face_missing",)),
                (2, "second_person", ("multiple_faces", "extra_person")),
                (3, "front_phone", ("cell_phone",)),
                (4, "voice", ("voice_activity",)),
            ):
                if code == 4:
                    expected = audio.startswith("speech")
                    low = 10 + (s.i % 4) * 5
                    high = low + 16
                else:
                    expected = code == mode
                    _, low, high = SCENES[code - 1]
                ticks = [t - base for k in kinds_for_scene for t in samples[k] if base <= t < base + 60]
                hit = any(low <= t < high for t in ticks)
                row = results[label]
                if expected:
                    row["expected"] += 1
                    row["hit" if hit else "miss"] += 1
                    if minute == 0:
                        row["firstMinuteExpected"] += 1
                        row["firstMinuteHit"] += int(hit)
                    row["outsideWindow"] += int(any(not low <= t < high for t in ticks))
                    if not hit and code < 4:
                        n = sum(base + low <= t < base + high for t in s.frames)
                        if n < (3 if code == 3 else 4):
                            row["missWithTooFewFrames"] += 1
                else:
                    row["negativeMinutes"] += 1
                    row["falsePositiveMinutes"] += int(bool(ticks))
                if code == 4:
                    moments[audio]["minutes"] += 1
                    moments[audio]["flagged"] += int(bool(ticks))
    return dict(live=results, voice=moments, events=kinds)


def score_recordings(students, minutes, read, pool):
    def verify_files(s):
        scores = Counter()
        for stream in ("camera", "desk", "screen"):
            chunks = read(f"/api/video/{s.sid}/chunks?stream={stream}")
            assert [c["chunkIndex"] for c in chunks] == list(range(1, minutes + 1))
            for minute, chunk in enumerate(chunks):
                data = read(chunk["url"])
                assert hashlib.sha256(data).hexdigest() == s.hashes[stream, minute]
                scores["verified"] += 1
                if stream == "screen":
                    continue
                review = chunk["cameraReview"]
                status = review["status"]
                scores[stream + "_" + status] += 1
                if status not in ("review", "clear"):
                    continue
                scores[stream + "_samples"] += review["samples"]
                motion = review.get("motion")
                if motion is not None:
                    scores[stream + "_motionClips"] += 1
                    for cue, seconds in motion.items():
                        scores[cue + "_cues"] += len(seconds)
                if review["samples"] != 60:
                    scores["incorrectSampleCount"] += 1
                _, mode, desk, _ = profile(s.i, minute)
                flags = review["intervals"]
                if stream == "desk":
                    scores[desk + "_clips"] += 1
                    if motion and motion.get("handMoved"):
                        scores[desk + "_handMovementClips"] += 1
                    scores[desk + "_phoneFlags"] += int(any(f["reason"] == "cell_phone" for f in flags))
                    changes = (review.get("paper") or {}).get("changes", [])
                    scores[desk + "_paperChanges"] += len(changes)
                    if desk == "writing" and not changes:
                        scores["missingWriting"] += 1
                elif mode in (1, 2):
                    reason = "no_face" if mode == 1 else "multiple_faces"
                    _, start, end = SCENES[mode - 1]
                    scores[reason + "_expected"] += 1
                    scores[reason + "_hit"] += int(
                        any(f["reason"] == reason and f["start"] < end and start < f["end"] for f in flags)
                    )
        return scores

    # Bound download pressure independently from the cohort size.
    scores = Counter()
    for offset in range(0, len(students), 4):
        for result in pool.map(verify_files, students[offset : offset + 4]):
            scores.update(result)
    log("recordings", **scores)
    return scores


def coverage_by_minute(students, minutes):
    # Count requests by capture time, including late replies and students without a sample.
    counts = [Counter(tick // 60 for tick in s.frames) for s in students]
    rows = []
    for minute in range(minutes):
        samples = [counts_for_seat[minute] for counts_for_seat in counts]
        rows.append(
            dict(
                minimum=min(samples), maximum=max(samples), processed=sum(samples), noFrames=samples.count(0)
            )
        )
    return rows


def check_replay(students, minutes, quality, scores, identity):
    """Report all failed checks together after collecting the delivery evidence."""
    failures = []
    if any(s.errors for s in students):
        failures.append("missed or rejected requests")
    if len(identity) != len(students) or any(
        not row.get("matches") or row.get("mismatches") or row.get("reference_missing") for row in identity
    ):
        failures.append("identity coverage")
    if any(
        row["miss"] or row["falsePositiveMinutes"] or row["outsideWindow"] for row in quality["live"].values()
    ):
        failures.append("live observations")
    for stream in ("camera", "desk"):
        if scores[stream + "_pending"]:
            failures.append(stream + " review backlog")
        if scores[stream + "_samples"] != len(students) * minutes * 60:
            failures.append(stream + " recording coverage")
        completed = scores[stream + "_clear"] + scores[stream + "_review"]
        if scores[stream + "_motionClips"] != completed:
            failures.append(stream + " missing paired review")
    for reason in ("no_face", "multiple_faces"):
        if scores[reason + "_hit"] != scores[reason + "_expected"]:
            failures.append(reason + " in reviewed recordings")
    if scores["phone_phoneFlags"] != scores["phone_clips"] or any(
        scores[key + "_phoneFlags"] for key in ("clean", "writing", "shadow")
    ):
        failures.append("desk phone detection")
    if scores["incorrectSampleCount"]:
        failures.append("review sample count")
    if scores["missingWriting"]:
        failures.append("missing writing changes")
    if scores["clean_paperChanges"] or scores["shadow_paperChanges"]:
        failures.append("spurious paper changes")
    # None of the four generated desk scenes contains a hand.
    if scores["handMoved_cues"]:
        failures.append("spurious hand movement")
    assert not failures, "Replay failed: " + ", ".join(failures)


def verify(students, minutes, teacher, pool):
    def read(path):
        return checked(core.request(path, token=teacher))

    def finish(s):
        session = read(f"/api/ExamSessions/{s.sid}")
        assert session["savedAnswers"] == s.answers
        data = checked(
            core.request(
                f"/api/video/{s.sid}/finalize",
                "POST",
                {key: minutes for key in ("camera", "desk", "screen")},
                s.token,
            )
        )
        return data["status"]

    delivery = Counter(pool.map(finish, students))
    log("answers", verified=sum(len(s.answers) for s in students), delivery=delivery)
    # Wait for already accepted work, without delaying submission or hiding any tail.
    start = time.monotonic()
    until = start + 75
    while True:
        identity_queue = checked(call("/health/ready")).get("identity", {})
        if not identity_queue.get("outstanding") or time.monotonic() >= until:
            break
        time.sleep(0.5)
    log("identityQueue", **identity_queue)
    per_session = ai_script("""
import json, sqlite3
with sqlite3.connect('file:/app/state/observations.sqlite3?mode=ro', uri=True) as db:
    print(json.dumps({str(sid): json.loads(state).get('_identity_coverage', {})
                      for sid, state in db.execute('SELECT session, state FROM episodes')}))
""")
    identity = list(per_session.values())
    log(
        "identity",
        participants=len(identity),
        inconclusive=sum(
            row.get("checks", 0) - row.get("matches", 0) - row.get("mismatches", 0) for row in identity
        ),
        matched=sum(x.get("matches", 0) > 0 for x in identity),
        minMatches=min((x.get("matches", 0) for x in identity), default=0),
        **{
            key: sum(x.get(key, 0) for x in identity)
            for key in ("checks", "matches", "mismatches", "reference_missing", "face_frames")
        },
    )
    while time.monotonic() - start < 80 and checked(call("/health/ready"))["delivery"]["pending"]:
        time.sleep(1)

    def receipt_matches(student):
        actual = read(f"/api/ExamSessions/{student.sid}")
        expected = per_session.get(str(student.sid), {})
        return actual["identityChecksCount"] == expected.get("checks", 0) and bool(
            actual["lastIdentityVerifiedAt"]
        ) == bool(expected.get("matches", 0))

    confirmed = sum(pool.map(receipt_matches, students))
    log("identityReceipts", confirmed=confirmed, expected=len(students))
    quality = score_live(students, minutes, read)
    log("quality", **quality)
    expected = sum(row["expected"] for row in quality["live"].values())
    log("liveChecks", expected=expected, hit=sum(row["hit"] for row in quality["live"].values()))
    log("coverageByMinute", minutes=coverage_by_minute(students, minutes))
    while time.monotonic() - start < 90 and resources()["totalPending"]:
        time.sleep(5)
    log("reviewSnapshot", afterSeconds=round(time.monotonic() - start), **resources())
    scores = score_recordings(students, minutes, read, pool)
    health = checked(call("/health/ready"))
    log("final", delivery=health["delivery"], capacity=health["capacity"], **resources())
    log(
        "checks",
        missingObservations=sum(row["miss"] for row in quality["live"].values()),
        unfinishedReviews=scores["camera_pending"] + scores["desk_pending"],
    )
    assert not health["degraded"] and not health["delivery"]["pending"] and not health["delivery"]["failed"]
    assert not identity_queue.get("outstanding") and not identity_queue.get("failed"), identity_queue
    assert confirmed == len(students), "Teacher identity telemetry differs from the inference records"
    assert delivery == {"Delivered": len(students)}, delivery
    assert scores["verified"] == len(students) * minutes * 3
    assert not (scores["camera_unavailable"] or scores["desk_unavailable"])
    # Optional diagnosis after scoring. Keep the strict snapshot unchanged
    # even if all remaining recordings finish before container teardown.
    if os.getenv("EXAMGUARDIAN_TEST_OBSERVE_DRAIN") == "1" and (
        scores["camera_pending"] or scores["desk_pending"]
    ):
        snapshot = resources()
        while snapshot["totalPending"] and time.monotonic() - start < 420:
            time.sleep(5)
            snapshot = resources()
        log("reviewDrain", afterSeconds=round(time.monotonic() - start), **snapshot)
        if not snapshot["totalPending"]:
            final_scores = score_recordings(students, minutes, read, pool)
            log("reviewDrainCoverage", **final_scores)
    return quality, scores, identity
