"""Periodic identity checks. Only the live runtime queues work, offline replays run inline."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import logging
from threading import Lock
import time

from core.face_alignment import compare_frame
from core.episodes import observe, read_session_meta
from core.video.storage import FrameStorage

log = logging.getLogger(__name__)
INCONCLUSIVE = {"no_face_detected", "no_face_in_frame", "face_too_small", "identity_unavailable", "reference_missing"}


def compare(identity, reference, image, alignment=None):
    # Anti-spoofing runs at admission. Recompressed periodic frames are used for matching only.
    if reference is None:
        return {"match": False, "reason": "reference_missing"}
    return compare_frame(identity, reference, image, False, alignment)


def apply_match(coverage, match, tick):
    if match.get("reason") == "reference_missing":
        coverage["reference_missing"] = coverage.get("reference_missing", 0) + 1
        return []
    coverage["checks"] = coverage.get("checks", 0) + 1
    if match.get("match"):
        coverage["matches"] = coverage.get("matches", 0) + 1
        coverage["last_verified_ts"] = tick
        return []
    reason = match.get("reason")
    if reason in INCONCLUSIVE:
        coverage["skipped_non_frontal"] = coverage.get("skipped_non_frontal", 0) + 1
        return []
    coverage["mismatches"] = coverage.get("mismatches", 0) + 1
    return [
        {
            "type": "identity_uncertain",
            "confidence": 0.0,
            "metadata": {"distance": match.get("distance"), "reason": reason, "score_kind": "uncalibrated"},
        }
    ]


@dataclass(frozen=True)
class IdentitySample:
    session_id: int
    tick: int
    interval: int
    student_id: str
    reference_id: str | None
    observed_at: str
    jpeg: bytes
    alignment: tuple[float, float, float] | None = None


class IdentityQueue:
    """FIFO with one reservation per attempt. The worker never owns a live frame slot."""

    def __init__(self, limit=64, max_bytes=32 * 1024 * 1024):
        self.limit = limit
        self.max_bytes = max_bytes
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="identity")
        self._lock = Lock()
        self._pending = set()
        self._bytes = self._completed = self._failed = self._deferred = self._peak = 0

    def close(self):
        self._pool.shutdown(wait=True)

    def snapshot(self):
        with self._lock:
            return dict(
                outstanding=len(self._pending),
                peak=self._peak,
                bytes=self._bytes,
                completed=self._completed,
                failed=self._failed,
                deferred=self._deferred,
            )

    def submit(self, sample, identity):
        size = len(sample.jpeg)
        with self._lock:
            if sample.session_id in self._pending:
                return False
            if len(self._pending) >= self.limit or self._bytes + size > self.max_bytes:
                self._deferred += 1
                return False
            self._pending.add(sample.session_id)
            self._bytes += size
            self._peak = max(self._peak, len(self._pending))
        try:
            self._pool.submit(self._run, sample, identity)
        except Exception:
            self._release(sample, False)
            raise
        return True

    def _release(self, sample, success):
        with self._lock:
            self._pending.remove(sample.session_id)
            self._bytes -= len(sample.jpeg)
            self._completed += int(success)
            self._failed += int(not success)

    def _run(self, sample, identity):
        success = False
        try:
            self._check(sample, identity)
            success = True
        except Exception:
            log.exception("Periodic identity check failed for session %s", sample.session_id)
        finally:
            self._release(sample, success)

    @staticmethod
    def _check(sample, identity):
        # A previous operation could have finished between metadata read and reservation.
        _, previous = read_session_meta(sample.session_id)
        if time.time() - previous.get("last_check_at", 0) < (3 if previous.get("retry") else sample.interval):
            return
        reference = FrameStorage.read_reference(sample.reference_id)
        match = compare(identity, reference, sample.jpeg, sample.alignment)
        retry = match.get("reason") in INCONCLUSIVE
        receipt = {
            "studentId": sample.student_id,
            "channel": "identity",
            "referenceId": sample.reference_id,
            "observedAt": sample.observed_at,
            "identityVerified": bool(match.get("match")),
        }
        observations = []

        def update(state):
            coverage = state.setdefault("_identity_coverage", {})
            observations.extend(apply_match(coverage, match, sample.tick))
            coverage["last_check_at"] = time.time()
            coverage["retry"] = retry
            if reference is not None:
                receipt["identityChecks"] = coverage["checks"]

        def evidence(event):
            from core.video.pipeline import decode_frame

            return FrameStorage(decode_frame(sample.jpeg)).save_evidence(event)

        # Persist counters, evidence and the receipt together. Read the latest state
        # inside the write transaction so newer pose and audio updates survive.
        observe(
            sample.session_id,
            observations,
            sample.tick,
            set() if retry else {"identity_uncertain"},
            evidence_writer=evidence,
            identity_interval=sample.interval,
            state_updater=update,
            identity_receipt=receipt if reference is not None else None,
        )
