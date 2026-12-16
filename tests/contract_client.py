"""HTTP, admission and recording helpers for disposable Core deployments."""

import base64
import hashlib
import hmac
import json
import os
from pathlib import Path
import urllib.error
import urllib.request

URL = os.environ.get("EXAMGUARDIAN_TEST_URL", "")
KEY = os.environ.get("EXAMGUARDIAN_TEST_KEY", "")


def jwt_token(claims, key=KEY):
    def encode(value):
        return base64.urlsafe_b64encode(
            json.dumps(value, separators=(",", ":")).encode()
        ).rstrip(b"=")

    content = encode({"alg": "HS256", "typ": "JWT"}) + b"." + encode(claims)
    signature = base64.urlsafe_b64encode(
        hmac.new(
            hmac.new(
                b"examguardian-integration-test-ai-key", b"admission:v1", hashlib.sha256
            ).digest()
            if claims.get("aud") == "ExamGuardianAdmission"
            else key.encode(),
            content,
            hashlib.sha256,
        ).digest()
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
