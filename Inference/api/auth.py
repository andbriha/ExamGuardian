import os
import threading
import time
from datetime import datetime, timezone
from functools import lru_cache
from uuid import UUID
import jwt
import httpx
from fastapi import HTTPException, Security
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from core.config import settings

security = HTTPBearer(auto_error=False)
_core_sync_client = httpx.Client(timeout=5)
_core_async_client = None
_cache_lock = threading.Lock()
_login_cache: dict[tuple[str, str], float] = {}
_ack_cache: dict[tuple[int, str], float] = {}
_ack_identity_checks: dict[int, int] = {}


def clear_auth_caches():
    with _cache_lock:
        _login_cache.clear()
        _ack_cache.clear()
        _ack_identity_checks.clear()

@lru_cache(maxsize=1)
def access_key_client():
    url = os.environ.get("JWT_JWKS_URL", "http://api:8080/.well-known/jwks.json")
    return jwt.PyJWKClient(url, cache_keys=True, lifespan=60, timeout=5)

def access_verification_key(token):
    # URL is deployment-owned, never taken from untrusted jku/x5u headers.
    return access_key_client().get_signing_key_from_jwt(token).key

def require_login_session(user_id, session_id, *, allow_cache: bool = True):
    ttl = settings.login_session_cache_seconds if allow_cache else 0
    key = (str(user_id), str(session_id))
    now = time.monotonic()
    if ttl > 0:
        with _cache_lock:
            if _login_cache.get(key, 0.0) > now:
                return
    url = settings.core_api_url.rsplit("/violations", 1)[0] + f"/internal/auth-sessions/{session_id}"
    try:
        response = _core_sync_client.get(url, params={"studentId": user_id}, headers={"X-Api-Key": settings.ai_api_key})
    except httpx.HTTPError:
        raise HTTPException(503, "Authentication authority unavailable")
    if response.status_code == 401:
        with _cache_lock:
            _login_cache.pop(key, None)
        raise HTTPException(401, "Session revoked")
    if response.status_code != 204:
        raise HTTPException(503, "Authentication authority unavailable")
    if settings.login_session_cache_seconds > 0:
        with _cache_lock:
            if len(_login_cache) > 512:
                cutoff = time.monotonic()
                for cached_key in [k for k, exp in _login_cache.items() if exp <= cutoff]:
                    _login_cache.pop(cached_key, None)
            _login_cache[key] = time.monotonic() + settings.login_session_cache_seconds

async def core_client():
    global _core_async_client
    if _core_async_client is None: _core_async_client = httpx.AsyncClient(timeout=5)
    return _core_async_client

async def close_auth_clients():
    global _core_async_client
    clear_auth_caches()
    _core_sync_client.close()
    if _core_async_client is not None: await _core_async_client.aclose()
    _core_async_client = None

def _authenticate_student(creds: HTTPAuthorizationCredentials | None, *, allow_cache: bool) -> dict:
    if not creds:
        raise HTTPException(401, "Authentication required")
    issuer = os.environ.get("JWT__ISSUER") or settings.jwt_issuer
    audience = os.environ.get("JWT__AUDIENCE") or settings.jwt_audience
    if not issuer or not audience:
        raise HTTPException(503, "Authentication is not configured")
    try:
        if jwt.get_unverified_header(creds.credentials).get("alg") != "RS256": raise jwt.InvalidAlgorithmError("Unsupported algorithm")
        payload = jwt.decode(creds.credentials, access_verification_key(creds.credentials), algorithms=["RS256"], issuer=issuer, audience=audience,
                             options={"require": ["exp", "sub", "iss", "aud", "sid"]})
        user_id = str(UUID(payload["sub"]))
        role = payload.get("http://schemas.microsoft.com/ws/2008/06/identity/claims/role") or payload.get("role")
        if role != "Student":
            raise HTTPException(403, "Student access required")
        require_login_session(user_id, str(UUID(payload["sid"])), allow_cache=allow_cache)
        return {"id": user_id, "sid": str(UUID(payload["sid"])), "login": payload.get("login", "")}
    except jwt.PyJWKClientConnectionError:
        raise HTTPException(503, "Signing keys unavailable")
    except (jwt.PyJWKClientError, jwt.InvalidTokenError, ValueError, KeyError):
        raise HTTPException(401, "Invalid or expired token")


def get_current_user(creds: HTTPAuthorizationCredentials | None = Security(security)) -> dict:
    # Verification and admission endpoints always check Core live so logout revokes immediately.
    return _authenticate_student(creds, allow_cache=False)


def get_continuous_user(creds: HTTPAuthorizationCredentials | None = Security(security)) -> dict:
    # Continuous frame/audio routes also validate X-Session-Token against Core on each request.
    return _authenticate_student(creds, allow_cache=True)

async def require_active_session(
    user: dict,
    session_id: int,
    session_token: str,
    *,
    capture_seconds: int | None = None,
) -> dict:
    if session_id <= 0:
        raise HTTPException(400, "A session is required")
    url = settings.core_api_url.rsplit("/violations", 1)[0] + f"/internal/sessions/{session_id}"
    params: dict = {"studentId": user["id"]}
    if capture_seconds is not None:
        params["captureSeconds"] = int(capture_seconds)
    try:
        client = await core_client()
        response = await client.get(url, params=params, headers={"X-Api-Key": settings.ai_api_key,"X-Session-Token":session_token})
    except httpx.HTTPError:
        raise HTTPException(503, "Session validation unavailable")
    if response.status_code in (403,404):
        raise HTTPException(403, "Session is not active or does not belong to you")
    if response.status_code != 200:
        raise HTTPException(503, "Session validation unavailable")
    return response.json()

def validate_relative_ts(relative_ts: int | None, session: dict | None = None, skew_seconds: int = 15) -> int:
    if relative_ts is None or not 0 <= relative_ts <= 86400:
        raise HTTPException(400, "Invalid capture time")
    start_raw = (session or {}).get("startTime")
    if isinstance(start_raw, str) and start_raw:
        try:
            start = datetime.fromisoformat(start_raw.replace("Z", "+00:00"))
            if start.tzinfo is None:
                start = start.replace(tzinfo=timezone.utc)
            now_raw = (session or {}).get("serverTimeUtc")
            if isinstance(now_raw, str) and now_raw:
                now = datetime.fromisoformat(now_raw.replace("Z", "+00:00"))
                if now.tzinfo is None:
                    now = now.replace(tzinfo=timezone.utc)
            else:
                now = datetime.now(timezone.utc)
            max_allowed = max(0, int((now - start).total_seconds())) + skew_seconds
            if relative_ts > max_allowed:
                raise HTTPException(400, "Capture time exceeds elapsed session time")
        except ValueError:
            pass
    return relative_ts


async def acknowledge_analysis(
    user: dict,
    session_id: int,
    channel: str,
    *,
    identity_verified: bool = False,
    identity_checks: int | None = None,
    observed_at: str | None = None,
):
    interval = settings.analysis_receipt_interval_seconds
    sid = int(session_id)
    key = (sid, channel)
    checks_val = int(identity_checks) if channel == "camera" and identity_checks is not None and identity_checks > 0 else 0
    force_identity = False
    if channel == "camera":
        with _cache_lock:
            prev_checks = _ack_identity_checks.get(sid, 0)
        if identity_verified or checks_val > prev_checks:
            force_identity = True
    if interval > 0 and not force_identity:
        now = time.monotonic()
        with _cache_lock:
            last_ack = _ack_cache.get(key)
            if last_ack is not None and now - last_ack < interval:
                return
    url = settings.core_api_url.rsplit("/violations", 1)[0] + f"/internal/sessions/{session_id}/observed"
    payload: dict = {"studentId": user["id"], "channel": channel}
    if isinstance(observed_at, str) and observed_at:
        payload["observedAt"] = observed_at
    if channel == "camera":
        if identity_verified:
            payload["identityVerified"] = True
        if checks_val > 0:
            payload["identityChecks"] = checks_val
    try:
        client = await core_client()
        response = await client.post(url, json=payload, headers={"X-Api-Key": settings.ai_api_key})
        if response.status_code != 204:
            raise HTTPException(503, "Analysis receipt not acknowledged")
    except httpx.HTTPError:
        raise HTTPException(503, "Analysis receipt unavailable")
    now = time.monotonic()
    with _cache_lock:
        if interval > 0:
            if len(_ack_cache) > 512:
                cutoff = now - 60.0
                for cached_key in [k for k, ts in _ack_cache.items() if ts < cutoff]:
                    _ack_cache.pop(cached_key, None)
            _ack_cache[key] = now
        if channel == "camera" and checks_val > 0:
            if len(_ack_identity_checks) > 512:
                _ack_identity_checks.clear()
            _ack_identity_checks[sid] = max(_ack_identity_checks.get(sid, 0), checks_val)
