from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile

from api.auth import acknowledge_analysis, get_continuous_user, get_current_user, require_active_session, validate_relative_ts
from api.deps import analysis_slot, first_camera_turn, get_identity_analyzer, get_liveness_analyzer, get_object_detector
from core.capacity import StudentSlotGuard
from core.config import settings
from core.video.pipeline import InvalidFrame
from core.video.runtime import FrameRuntime
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector import ObjectDetector

router = APIRouter()

MAX_FRAME_BYTES = 4 * 1024 * 1024
_frame_students = StudentSlotGuard("analysis")
_calibration_students = StudentSlotGuard("calibration")


def recommended_frame_interval(pending: int, waiting_limit: int, workers: int = 1) -> int:
    # Start pacing before the first burst fills the queue. One extra round
    # of queued frames per replica is enough to request a two-second interval.
    threshold = 3 if workers == 1 else workers
    if pending < min(threshold, max(1, waiting_limit // 2)):
        return 1
    if pending < 6 * workers:
        return 2
    if pending < 10 * workers:
        return 3
    if pending < 14 * workers:
        return 4
    return 6


def camera_interval(gate):
    interval = recommended_frame_interval(gate.pending, gate.waiting_limit, gate.workers)
    budget = settings.inference_frame_budget_fps
    if not budget:
        return interval
    # A calibrated sustainable rate keeps clients from all accelerating as
    # soon as a burst drains. Use only recently admitted, authenticated IDs.
    students = gate.recent_students()
    for seconds in (1, 2, 3, 4, 6):
        if students <= budget * seconds:
            return max(interval, seconds)
    return 6


@router.post("/analyze/frame")
async def analyze_frame(
    request: Request,
    session_token: str = Header(...,alias="X-Session-Token"),
    user_info: dict = Depends(get_continuous_user),
    student_id: str | None = Query(default=None),
    session_id: int = Query(..., gt=0),
    relative_ts: int | None = Query(default=0),
    file: UploadFile = File(...),
    liveness: LivenessAnalyzer = Depends(get_liveness_analyzer),
    detector: ObjectDetector   = Depends(get_object_detector),
    identity=Depends(get_identity_analyzer),
    gaze: bool = False,
):
    if relative_ts is None or not 0 <= relative_ts <= 86400:
        raise HTTPException(400, "Invalid capture time")
    if file.size is not None and file.size > MAX_FRAME_BYTES:
        raise HTTPException(413, "Frame too large")

    # Check the lease and session before acquiring the shared CPU model slot so
    # Core HTTP round-trips never stall inference for other students.
    async with _frame_students.slot(user_info.get("id")):
        if await request.is_disconnected():
            raise HTTPException(499, "Client disconnected")
        try:
            contents = await file.read(MAX_FRAME_BYTES + 1)
        finally:
            await file.close()
        if len(contents) > MAX_FRAME_BYTES:
            raise HTTPException(413, "Frame too large")
        session = await require_active_session(user_info, session_id, session_token)
        validate_relative_ts(relative_ts, session)
        # Give the other half of a staggered class its first turn before a
        # repeat frame, even while the recent-student count is still growing.
        first_turn = first_camera_turn(user_info.get("id"))
        async with analysis_slot(user_info.get("id")) as gate:
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            spacing = max(2 if first_turn else 1, camera_interval(gate))
            runtime: FrameRuntime = request.state.frame_runtime
            try:
                result = await runtime.analyze(
                    contents, session, session_id, relative_ts, liveness, detector, identity,
                    sample_interval=spacing,
                )
            except InvalidFrame as exc:
                raise HTTPException(400, str(exc)) from exc
            # Slow only the next sample. Reassess on every successful frame so
            # clients recover independently as the shared queue drains.
            eyes = result.get("eyes") if gaze and session.get("estimateGaze") else None
            coverage = result.get("identity_coverage")
            identity_verified = bool(result.get("identity_verified"))
            identity_checks = int(coverage.get("checks", 0)) if isinstance(coverage, dict) else 0
            status = result.get("status", "processed")
    # Release the model before waiting on Core.
    ack_kwargs: dict = {}
    if identity_verified:
        ack_kwargs["identity_verified"] = True
    if identity_checks > 0:
        ack_kwargs["identity_checks"] = identity_checks
    await acknowledge_analysis(user_info, session_id, "camera", **ack_kwargs)
    # Never expose raw AI detections, pose angles, or identity schedule to the student client.
    response = {
        "status": status,
        "violation": False,
        "relative_ts": relative_ts,
        "next_frame_interval_seconds": spacing,
    }
    if eyes is not None:
        response["eyes"] = eyes
    return response


@router.post("/analyze/calibration")
async def calibration(request: Request, exam_id: int = Query(..., gt=0),
                      user: dict = Depends(get_current_user),
                      liveness: LivenessAnalyzer = Depends(get_liveness_analyzer)):
    from api.lobby import check_window

    if request.headers.get("content-type") != "image/jpeg":
        raise HTTPException(415, "Expected a JPEG frame")
    data = bytearray()
    async for part in request.stream():
        if len(data) + len(part) > MAX_FRAME_BYTES:
            raise HTTPException(413, "Frame too large")
        data.extend(part)
    if not (await check_window(exam_id, user["id"])).get("estimateGaze"):
        raise HTTPException(403, "Gaze estimation disabled")

    async with _calibration_students.slot(user.get("id")):
        async with analysis_slot(user.get("id")):
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            try:
                return await request.state.frame_runtime.calibrate(bytes(data), liveness)
            except InvalidFrame as exc:
                raise HTTPException(400, str(exc)) from exc
