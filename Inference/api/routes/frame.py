from core.frame_pipeline import process_frame
from fastapi import Header
from api.auth import acknowledge_analysis
from fastapi import HTTPException
from api.deps import get_identity_analyzer
from api.deps import analysis_slot
from api.auth import get_current_user, require_active_session
# api/routes/frame.py
from fastapi import APIRouter, File, UploadFile, BackgroundTasks, Depends, Query
from fastapi.concurrency import run_in_threadpool
from api.deps import get_liveness_analyzer, get_object_detector
from models.liveness_analyzer import LivenessAnalyzer
from models.object_detector   import ObjectDetector

router = APIRouter()

@router.post("/analyze/frame")
async def analyze_frame(
    background_tasks: BackgroundTasks,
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
    # Validate the lease after waiting. The receipt can run alongside the next frame.
    async with analysis_slot():
        session = await require_active_session(user_info, session_id, session_token)
        if relative_ts is None or relative_ts < 0 or relative_ts > 86400: raise HTTPException(400, "Invalid capture time")
        contents = await file.read(4 * 1024 * 1024 + 1)
        if len(contents) > 4 * 1024 * 1024: raise HTTPException(413, "Frame too large")
        result = await run_in_threadpool(
            process_frame, contents, session, session_id, relative_ts, liveness, detector, identity
        )
    await acknowledge_analysis(user_info, session_id, "camera")
    return result
