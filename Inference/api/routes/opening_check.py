"""Internal comparison for an examiner-approved waiting-room request."""

import os
import re
import secrets
from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool

from api.deps import get_identity_analyzer, get_liveness_analyzer, identity_slot
from core.challenges import frontal
from core.face_alignment import alignment_for, compare_frame
from core.pose_coordinates import identity_pose_ready
from core.config import settings

router = APIRouter()


def compare_opening_frame(reference: Path, frame: bytes) -> bool:
    try:
        reviewed = reference.read_bytes()
    except OSError:
        return False
    if not reviewed or reviewed == frame:
        return False
    pose = get_liveness_analyzer().analyze_continuous(frame)
    if not pose.get("has_face") or pose.get("quality_reason") or not identity_pose_ready(pose) or not frontal(pose):
        return False
    result = compare_frame(get_identity_analyzer(), reviewed, frame, True, alignment_for(pose))
    return bool(result.get("match"))


@router.post("/internal/opening-check/{student}/{reference}", include_in_schema=False)
async def opening_check(student: UUID, reference: str, request: Request):
    key = request.headers.get("x-api-key", "")
    if not settings.ai_api_key or not secrets.compare_digest(key.encode(), settings.ai_api_key.encode()):
        raise HTTPException(403)
    if not re.fullmatch(r"manual_[0-9a-f]{32}", reference):
        raise HTTPException(404)
    if request.headers.get("content-type") != "image/jpeg":
        raise HTTPException(415)
    size = request.headers.get("content-length", "")
    if not size.isdecimal() or len(size) > 7 or not 0 < int(size) <= 2_000_000:
        raise HTTPException(413)
    path = Path(os.environ.get("INFERENCE_IMAGES_PATH", "images")) / "references" / (reference + ".jpg")
    async with identity_slot(str(student)):
        frame = await request.body()
        matched = await run_in_threadpool(compare_opening_frame, path, frame)
    return Response(status_code=204 if matched else 409)
