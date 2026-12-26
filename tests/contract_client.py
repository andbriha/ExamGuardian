"""HTTP, admission, environment safety guards, and recording helpers for disposable Core deployments."""

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import urllib.error
from urllib.parse import urlsplit
import urllib.request

URL = os.environ.get("EXAMGUARDIAN_TEST_URL", "")
AI_URL = os.environ.get("EXAMGUARDIAN_TEST_AI_URL", "")
KEY = os.environ.get("EXAMGUARDIAN_TEST_KEY", "")
AI_KEY = os.environ.get("EXAMGUARDIAN_TEST_AI_KEY", "examguardian-integration-test-ai-key")
JWT_ISSUER = os.environ.get("EXAMGUARDIAN_TEST_ISSUER", "ExamGuardianTest")
JWT_AUDIENCE = os.environ.get("EXAMGUARDIAN_TEST_AUDIENCE", "ExamGuardianTestClient")

# Ports used by standard development or production services — never target them with destructive contract tests.
_PROTECTED_LIVE_PORTS = frozenset({80, 443, 4200, 4321, 5000, 5432, 8000, 8080, 8081})


def is_disposable_loopback_url(url: str) -> bool:
    """Verify `url` targets an explicit non-live loopback port (`127.0.0.1` or `localhost`)."""
    if not url:
        return False
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost"):
        return False
    port = parsed.port
    return port is not None and 1024 <= port <= 65535 and port not in _PROTECTED_LIVE_PORTS


def is_disposable_contract_env() -> bool:
    return bool(KEY) and is_disposable_loopback_url(URL)


def is_disposable_ai_contract_env() -> bool:
    return is_disposable_contract_env() and is_disposable_loopback_url(AI_URL) and AI_URL != URL


def jwt_token(claims, key=KEY):
    def encode(value):
        return base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode()
        ).rstrip(b"=")

    content = encode({"alg": "HS256", "typ": "JWT"}) + b"." + encode(claims)
    signing_secret = (
        hmac.new(AI_KEY.encode(), b"admission:v1", hashlib.sha256).digest()
        if claims.get("aud") == "ExamGuardianAdmission"
        else key.encode()
    )
    signature = base64.urlsafe_b64encode(
        hmac.new(signing_secret, content, hashlib.sha256).digest()
    ).rstrip(b"=")
    return (content + b"." + signature).decode()


CAPABILITIES = {}


def request(
    path,
    method="GET",
    data=None,
    token=None,
    content_type="application/json",
    capabilities=True,
    extra_headers=None,
):
    if (
        method == "PATCH"
        and path.startswith("/api/Violations/")
        and path.endswith("/review")
        and isinstance(data, dict)
        and token
        and "expectedVersion" not in data
    ):
        status, observation = request(path.removesuffix("/review"), token=token)
        if status == 200:
            data = {**data, "expectedVersion": observation["reviewVersion"]}
    if (
        method == "POST"
        and path.startswith("/api/ExamSessions/")
        and path.endswith("/review")
        and isinstance(data, dict)
        and token
        and "expectedVersion" not in data
    ):
        status, attempt = request(path.removesuffix("/review"), token=token)
        if status == 200:
            data = {**data, "expectedVersion": attempt["reviewVersion"]}
    body = (
        json.dumps(data).encode()
        if data is not None and not isinstance(data, bytes)
        else data
    )
    headers = {"Content-Type": content_type}
    if token:
        headers["Authorization"] = "Bearer " + token
    if capabilities and token in CAPABILITIES:
        headers.update(CAPABILITIES[token])
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(URL + path, body, headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as response:
            raw = response.read()
            return (
                response.status,
                json.loads(raw)
                if raw and response.headers.get_content_type() == "application/json"
                else raw,
            )
    except urllib.error.HTTPError as response:
        raw = response.read()
        try:
            raw = json.loads(raw)
        except ValueError:
            pass
        return response.code, raw


def upload_video(
    sid, index, token, stream="camera", content=None, duration=1, offset=0
):
    if content is None:
        content = Path(os.environ["EXAMGUARDIAN_TEST_VIDEO"]).read_bytes()
    boundary = "examguardian-contract"
    fields = {
        "sessionId": sid,
        "chunkIndex": index,
        "stream": stream,
        "startOffsetSeconds": offset,
        "durationSeconds": duration,
    }
    body = b"".join(
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'
        ).encode()
        for key, value in fields.items()
    )
    body += (
        (
            f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="clip.mp4"\r\nContent-Type: video/mp4\r\n\r\n'
        ).encode()
        + content
        + f"\r\n--{boundary}--\r\n".encode()
    )
    return request(
        "/api/video/upload-chunk",
        "POST",
        body,
        token,
        f"multipart/form-data; boundary={boundary}",
    )
