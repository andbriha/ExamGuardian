import asyncio

from fastapi import APIRouter, Depends, File, Header, HTTPException, Query, Request, UploadFile

from api.auth import acknowledge_analysis, get_current_user, require_active_session
from api.deps import analysis_slot, get_identity_analyzer, get_liveness_analyzer, get_object_detector
from core.frame_pipeline import process_frame
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector import ObjectDetector

router = APIRouter()

MAX_FRAME_BYTES = 4 * 1024 * 1024


async def _finish_inference(work):
    """Keep the model slot until native code returns, including on repeated cancellation."""
    try:
        return await asyncio.shield(work)
    except asyncio.CancelledError:
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if not work.cancelled():
            work.exception()  # Retrieve any failure without masking the caller's cancellation.
        raise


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
    async with analysis_slot():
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
        work = asyncio.get_running_loop().run_in_executor(
            request.state.frames, process_frame, contents, session, session_id, relative_ts,
            liveness, detector, identity, request.state.faces
        )
        result = await _finish_inference(work)
    # Release the model before waiting on Core.
    await acknowledge_analysis(user_info, session_id, "camera")
    return result
