"""Read Core's clock before taking a scarce model slot."""

import httpx
from fastapi import Depends, HTTPException
from fastapi.concurrency import run_in_threadpool

from api.auth import core_client, get_current_user
from core.config import settings
from core.verification import challenges


async def check_window(exam_id, student_id, present=False):
    url = settings.core_api_url.rsplit("/violations", 1)[0] + f"/internal/lobby/{exam_id}"
    client = await core_client()
    try:
        response = await client.post(
            url, params={"studentId": student_id, "present": present},
            headers={"X-Api-Key": settings.ai_api_key},
        )
    except httpx.HTTPError as exc:
        raise HTTPException(503, "Waiting room unavailable", headers={"Retry-After": "2"}) from exc
    if response.status_code in (404, 409):
        raise HTTPException(409, "This exam is unavailable or its waiting room is closed.")
    if response.status_code != 200:
        raise HTTPException(503, "Waiting room unavailable", headers={"Retry-After": "2"})
    return response.json()


async def lobby_window(task: str, challenge_id: str, user_info: dict = Depends(get_current_user)):
    if task != "lobby":
        return None
    try:
        row = await run_in_threadpool(challenges.active, challenge_id, user_info["id"], task)
    except challenges.ChallengeConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    if row["login_session"] != user_info["sid"]:
        raise HTTPException(409, "Please verify again after signing in.")
    return await check_window(row["exam"], row["student"])


async def report_presence(exam_id, student_id):
    try:
        await check_window(exam_id, student_id, present=True)
    except HTTPException:
        # Display-only status expires automatically. Try again on the next sample.
        pass
