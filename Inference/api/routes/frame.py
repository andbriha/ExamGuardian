from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile

from api.auth import acknowledge_analysis, get_current_user, require_active_session
from api.deps import analysis_slot, get_identity_analyzer, get_liveness_analyzer, get_object_detector
from core.video.pipeline import InvalidFrame
from core.video.runtime import FrameRuntime
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector import ObjectDetector

router = APIRouter()

MAX_FRAME_BYTES = 4 * 1024 * 1024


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
):
    if relative_ts is None or not 0 <= relative_ts <= 86400:
        raise HTTPException(400, "Invalid capture time")
    if file.size is not None and file.size > MAX_FRAME_BYTES:
        raise HTTPException(413, "Frame too large")

    # Check the lease after queuing. Don't run models for an already abandoned upload.
    async with analysis_slot() as gate:
        if await request.is_disconnected():
            raise HTTPException(499, "Client disconnected")
        session = await require_active_session(user_info, session_id, session_token)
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
        threshold = min(6, max(1, gate.waiting_limit // 2))
        result["next_frame_interval_seconds"] = 2 if gate.pending >= threshold else 1
    # Release the model before waiting on Core.
    await acknowledge_analysis(user_info, session_id, "camera")
    return result
