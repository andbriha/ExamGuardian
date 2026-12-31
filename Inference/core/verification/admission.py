"""Sign admission after the final verification step has been consumed."""

import hashlib
import hmac
import os

import jwt

from core.config import settings


class SigningUnavailable(Exception):
    pass


def issue_admission(student_id, exam_id, challenge_id, now, row=None):
    if len(settings.ai_api_key) < 32:
        raise SigningUnavailable("Admission signing is not configured")
    key = hmac.new(settings.ai_api_key.encode(), b"admission:v1", hashlib.sha256).digest()
    claims = {
        "sub": student_id,
        "exam_id": str(exam_id),
        "purpose": "admission",
        "jti": challenge_id,
        "iss": os.environ.get("JWT__ISSUER") or settings.jwt_issuer,
        "aud": "ExamGuardianAdmission",
        "iat": int(now),
        "exp": int(now) + 120,
    }
    if row is not None and row["policy_version"] is not None:
        claims.update(policy_version=row["policy_version"], sid=row["login_session"])
    return jwt.encode(claims, key, algorithm="HS256")
