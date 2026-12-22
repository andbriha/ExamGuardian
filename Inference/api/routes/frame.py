from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile

from api.auth import acknowledge_analysis, get_current_user, require_active_session, validate_relative_ts
from api.deps import analysis_slot, get_identity_analyzer, get_liveness_analyzer, get_object_detector
from core.capacity import StudentSlotGuard
from core.video.pipeline import InvalidFrame
from core.video.runtime import FrameRuntime
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector import ObjectDetector

router = APIRouter()

MAX_FRAME_BYTES = 4 * 1024 * 1024
_frame_students = StudentSlotGuard("analysis")
_calibration_students = StudentSlotGuard("calibration")


@router.post("/analyze/frame")
async def analyze_frame(
    request: Request,
    session_token: str = Header(...,alias="X-Session-Token"),
    user_info: dict = Depends(get_current_user),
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

    # Check the lease after queuing. Don't run models for an already abandoned upload.
    async with _frame_students.slot(user_info.get("id")):
        async with analysis_slot() as gate:
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            session = await require_active_session(user_info, session_id, session_token)
            validate_relative_ts(relative_ts, session)
            try:
                contents = await file.read(MAX_FRAME_BYTES + 1)
            finally:
                await file.close()
            if len(contents) > MAX_FRAME_BYTES:
                raise HTTPException(413, "Frame too large")
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            runtime: FrameRuntime = request.state.frame_runtime
            try:
                result = await runtime.analyze(
                    contents, session, session_id, relative_ts, liveness, detector, identity
                )
            except InvalidFrame as exc:
                raise HTTPException(400, str(exc)) from exc
            # Slow only the next sample. Reassess on every successful frame so
            # clients recover independently as the shared queue drains.
            threshold = min(3, max(1, gate.waiting_limit // 2))
            if not gaze or not session.get("estimateGaze"):
                result.pop("eyes", None)
            result["next_frame_interval_seconds"] = 2 if gate.pending >= threshold else 1
    # Release the model before waiting on Core.
    await acknowledge_analysis(user_info, session_id, "camera")
    return result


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
        async with analysis_slot():
            if await request.is_disconnected():
                raise HTTPException(499, "Client disconnected")
            try:
                return await request.state.frame_runtime.calibrate(bytes(data), liveness)
            except InvalidFrame as exc:
                raise HTTPException(400, str(exc)) from exc
