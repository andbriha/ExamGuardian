"""Stage 5: End-to-end real-MP4 + real-WAV injection through two native Qt `appClient` processes.

Spins up an isolated, disposable Docker stack (`PostgreSQL 16` + `Core` + `Inference` + `Nginx TLS`),
extracts real 15-FPS video frames from RAVDESS regression actors (`Actors 05, 06, 07`) and 2nd-camera
desk recordings (`real_desk_paper_writing.mp4`, `real_desk_paper_phone.mp4`) plus real 16 kHz WAV audio
(`real_noise_keyboard.wav`, `real_speech_clear.wav`), and runs two simultaneous C++ `appClient --rehearsal`
(`EXAMGUARDIAN_TEST_MODE=real_media`) processes over HTTPS through `Nginx TLS`:

  - Student 0 (Honest): Actor 05 reference + Actor 05 live MP4 + desk paper writing MP4 + keyboard typing WAV
      -> Expected: graded 100, `Delivered` H.264 recordings (camera, screen, desk), 0 live cheating alerts,
         0 desk phone flags, periodic identity confirmed.
  - Student 1 (Violating): Actor 06 reference + Actor 07 live impostor MP4 + desk phone MP4 + real speech WAV
      -> Expected: graded 0, `Delivered` H.264 recordings (camera, screen, desk), live `identity_uncertain`
         and `voice_activity` alerts delivered to Core, plus desk post-clip `cell_phone` detection.
"""
from __future__ import annotations

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from uuid import uuid4

import cv2

REPO_ROOT = Path(__file__).resolve().parents[3]
TESTS_DIR = REPO_ROOT / "tests"
INFERENCE_DIR = REPO_ROOT / "Inference"
for _p in (str(REPO_ROOT), str(TESTS_DIR), str(INFERENCE_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from tests.ai_realism.acceptance import qt_media_passed, reviews_complete
import native_test_tls  # noqa: E402
from tests.ai_realism.scripts.prepare_real_mini_dataset import (  # noqa: E402
    DEFAULT_PACK_DIR,
    DEFAULT_RAW_DIR,
    build_real_mini_dataset,
)
from tests.ai_realism.ravdess import (
    DEFAULT_CACHE_DIR as RAVDESS_CACHE_DIR,
    MANIFEST_PATH as RAVDESS_MANIFEST,
    ensure_ravdess_clip,
)
from tests.ai_realism.video_samples import encode_jpeg, sample_video_1fps

DEFAULT_OUT_DIR = REPO_ROOT / "tests" / "ai_realism" / "results" / "qt_real_media_e2e"
DEFAULT_CLIENT_BIN = Path(tempfile.gettempdir()) / "examguardian-qt-rehearsal" / (
    "appClient.exe" if os.name == "nt" else "appClient"
)


def _pick_free_port(preferred: int, avoid: set[int]) -> int:
    for candidate in [preferred, *range(18320, 18420)]:
        if candidate in avoid:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind(("127.0.0.1", candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError("Could not allocate disposable loopback port")


def _extract_mp4_to_15fps_jpegs(mp4_path: Path, out_dir: Path, target_seconds: int = 20) -> int:
    out_dir.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(mp4_path))
    if not cap.isOpened():
        raise RuntimeError(f"Could not open MP4: {mp4_path}")
    src_fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
    raw_frames = []
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            raw_frames.append(cv2.resize(frame, (640, 360), interpolation=cv2.INTER_AREA))
    finally:
        cap.release()
    if not raw_frames:
        raise RuntimeError(f"No frames decoded from {mp4_path}")

    total_out = target_seconds * 15
    for idx in range(total_out):
        t_sec = idx / 15.0
        src_idx = int(round(t_sec * src_fps)) % len(raw_frames)
        cv2.imwrite(
            str(out_dir / f"{idx:04d}.jpg"),
            raw_frames[src_idx],
            [int(cv2.IMWRITE_JPEG_QUALITY), 88],
        )
    return total_out


def _http_json(base_url: str, path: str, method: str = "GET", payload: object | None = None, token: str | None = None):
    headers = {}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(base_url + path, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            raw = resp.read()
            ctype = resp.headers.get("Content-Type", "")
            body = json.loads(raw.decode("utf-8")) if "json" in ctype and raw else raw
            return resp.status, body
    except urllib.error.HTTPError as err:
        raw = err.read()
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = raw.decode("utf-8", errors="replace")
        return err.code, body


def _sign_admission_jwt(student_id: str, exam_id: int, jti: str, ai_key: str, issuer: str) -> str:
    import hashlib
    import hmac
    import jwt

    secret = hmac.new(ai_key.encode("utf-8"), b"admission:v1", hashlib.sha256).digest()
    now = int(time.time())
    return jwt.encode(
        {
            "sub": student_id,
            "exam_id": str(exam_id),
            "purpose": "admission",
            "jti": jti,
            "iss": issuer,
            "aud": "ExamGuardianAdmission",
            "iat": now,
            "exp": now + 300,
        },
        secret,
        algorithm="HS256",
    )


def _seed_reference_in_ai_container(ai_container: str, ref_key: str, jpeg_bytes: bytes) -> None:
    b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    script = (
        "import base64, sqlite3, sys, time\n"
        "from pathlib import Path\n"
        "key, data = sys.argv[1], base64.b64decode(sys.stdin.read())\n"
        "refs = Path('/app/images/references')\n"
        "refs.mkdir(parents=True, exist_ok=True)\n"
        "(refs / f'{key}.jpg').write_bytes(data)\n"
        "db = sqlite3.connect('/app/state/verification.sqlite3', timeout=5)\n"
        "with db:\n"
        "    db.execute('CREATE TABLE IF NOT EXISTS reference_cleanup (id TEXT PRIMARY KEY, delete_after REAL NOT NULL)')\n"
        "    db.execute('INSERT OR REPLACE INTO reference_cleanup(id, delete_after) VALUES (?, ?)', (key, time.time() + 9 * 3600))\n"
        "db.close()\n"
    )
    subprocess.run(
        ["docker", "exec", "-i", ai_container, "python", "-c", script, ref_key],
        input=b64,
        text=True,
        check=True,
        timeout=15,
    )


def _ensure_core_image() -> None:
    res = subprocess.run(
        ["docker", "image", "inspect", "examguardian-core-contract:local"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if res.returncode != 0:
        subprocess.run(
            ["docker", "build", "--build-arg", "EnableDevelopmentTools=false", "-t", "examguardian-core-contract:local", str(REPO_ROOT / "Core")],
            check=True,
        )


def run_qt_real_media_e2e(
    client_bin: Path = DEFAULT_CLIENT_BIN,
    pack_dir: Path = DEFAULT_PACK_DIR,
    ravdess_dir: Path = RAVDESS_CACHE_DIR,
    output_dir: Path | None = DEFAULT_OUT_DIR,
    duration_sec: int = 20,
) -> dict:
    if duration_sec not in range(20, 61, 5):
        raise ValueError("Use a multiple of 5 between 20 and 60 seconds for the Qt recording and review checks.")
    if not client_bin.is_file():
        raise FileNotFoundError(f"Rehearsal appClient binary not found at {client_bin}")
    if not (pack_dir / "real_desk_paper_writing.mp4").is_file():
        build_real_mini_dataset(DEFAULT_RAW_DIR, pack_dir)

    manifest = {e["actor"]: e for e in json.loads(RAVDESS_MANIFEST.read_text(encoding="utf-8"))}
    actor05_ref = ensure_ravdess_clip(ravdess_dir, "05", manifest["05"]["reference"], allow_download=False)
    actor05_probe = ensure_ravdess_clip(ravdess_dir, "05", manifest["05"]["probe"], allow_download=False)
    actor06_ref = ensure_ravdess_clip(ravdess_dir, "06", manifest["06"]["reference"], allow_download=False)
    actor07_probe = ensure_ravdess_clip(ravdess_dir, "07", manifest["07"]["probe"], allow_download=False)

    _ensure_core_image()

    avoid = {4200, 4321, 5000, 5432, 8000, 8080, 8081}
    api_port = _pick_free_port(18311, avoid)
    avoid.add(api_port)
    ai_port = _pick_free_port(18312, avoid)
    avoid.add(ai_port)
    tls_port = _pick_free_port(18313, avoid)

    suffix = uuid4().hex[:10]
    network = f"examguardian-qtreal-{suffix}"
    db_name = f"examguardian-qtreal-db-{suffix}"
    api_name = f"examguardian-qtreal-api-{suffix}"
    ai_name = f"examguardian-qtreal-ai-{suffix}"
    nginx_name = f"examguardian-qtreal-nginx-{suffix}"
    vol_images = f"examguardian-qtreal-images-{suffix}"
    vol_recordings = f"examguardian-qtreal-rec-{suffix}"
    vol_state = f"examguardian-qtreal-state-{suffix}"

    jwt_key = "examguardian-integration-test-signing-key-2026"
    ai_key = "examguardian-integration-test-ai-key-32bytes!"
    jwt_issuer = "ExamGuardianTest"
    jwt_audience = "ExamGuardianTestClient"
    admin_pw = "Contract-Bootstrap-Password-2026!"

    procs = []
    work_dir = Path(tempfile.mkdtemp(prefix=f"eg_qt_real_{suffix}_"))
    try:
        tls_dir = work_dir / "tls"
        native_test_tls.issue(tls_dir)
        shutil.copyfile(tls_dir / "server.pem", tls_dir / "fullchain.pem")
        shutil.copyfile(tls_dir / "server.key", tls_dir / "privkey.pem")

        # Prepare real 15-FPS frame directories for both Qt processes
        s0_cam_dir = work_dir / "s0_camera"
        s0_desk_dir = work_dir / "s0_desk"
        s1_cam_dir = work_dir / "s1_camera"
        s1_desk_dir = work_dir / "s1_desk"
        _extract_mp4_to_15fps_jpegs(actor05_probe, s0_cam_dir, duration_sec)
        _extract_mp4_to_15fps_jpegs(pack_dir / "real_desk_paper_writing.mp4", s0_desk_dir, duration_sec)
        _extract_mp4_to_15fps_jpegs(actor07_probe, s1_cam_dir, duration_sec)
        _extract_mp4_to_15fps_jpegs(pack_dir / "real_desk_paper_phone.mp4", s1_desk_dir, duration_sec)

        ref05_jpg = encode_jpeg(sample_video_1fps(actor05_ref)[1], 90)
        ref06_jpg = encode_jpeg(sample_video_1fps(actor06_ref)[1], 90)

        subprocess.run(["docker", "network", "create", network], check=True, stdout=subprocess.DEVNULL)
        subprocess.run(
            [
                "docker", "run", "-d", "--name", db_name, "--network", network, "--network-alias", "db",
                "--tmpfs", "/var/lib/postgresql/data",
                "-e", "POSTGRES_USER=tester", "-e", "POSTGRES_PASSWORD=examguardian-test-only",
                "-e", "POSTGRES_DB=examguardian_test", "postgres:16-alpine",
            ],
            check=True, stdout=subprocess.DEVNULL,
        )
        for _ in range(30):
            if subprocess.run(["docker", "exec", db_name, "pg_isready", "-h", "127.0.0.1", "-U", "tester", "-d", "examguardian_test"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0:
                break
            time.sleep(1)

        api_env = [
            "-e", "ConnectionStrings__DefaultConnection=Host=db;Database=examguardian_test;Username=tester;Password=examguardian-test-only",
            "-e", f"Jwt__Key={jwt_key}", "-e", f"Jwt__Issuer={jwt_issuer}", "-e", f"Jwt__Audience={jwt_audience}",
            "-e", f"AiService__ApiKey={ai_key}", "-e", "AiService__InternalUrl=http://ai_service:8000",
            "-e", "Bootstrap__ExaminerLogin=admin", "-e", f"Bootstrap__ExaminerPassword={admin_pw}",
            "-e", "Development__AllowIdentityBypass=false", "-e", "ASPNETCORE_ENVIRONMENT=Production",
            "-e", "Security__AuthRequestsPerMinute=10000", "-e", "Logging__LogLevel__Default=Warning",
            "-e", "INFERENCE_IMAGES_PATH=/app/InferenceImages", "-e", "RECORDING_REVIEW=1",
        ]
        subprocess.run(
            ["docker", "run", "--rm", "--network", network, *api_env, "examguardian-core-contract:local", "--migrate"],
            check=True, stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            [
                "docker", "run", "-d", "--name", api_name, "--network", network, "--network-alias", "api",
                "-p", f"127.0.0.1:{api_port}:8080",
                "-v", f"{vol_images}:/app/InferenceImages", "-v", f"{vol_recordings}:/app/ExamVideos",
                *api_env, "examguardian-core-contract:local",
            ],
            check=True, stdout=subprocess.DEVNULL,
        )

        # Mount latest local Inference Python modules (including face_alignment.py & align=False fix)
        ai_mounts = ["-v", f"{vol_recordings}:/app/recordings:ro", "-e", "RECORDING_REVIEW_PATH=/app/recordings"]
        parts = ["api", "core", "main.py", "model-manifest.json", "download_motion_models.py"]
        for sub in ("motion", "silero"):
            if (INFERENCE_DIR / "models" / sub).is_dir():
                parts.append(f"models/{sub}")
        parts.extend(f"models/{p.name}" for p in (INFERENCE_DIR / "models").glob("*.py"))
        for part in parts:
            ai_mounts.extend(["--mount", f"type=bind,source={INFERENCE_DIR / part},target=/app/{part},readonly"])

        subprocess.run(
            [
                "docker", "run", "-d", "--name", ai_name, "--pids-limit", "256",
                "--network", network, "--network-alias", "ai_service",
                "-p", f"127.0.0.1:{ai_port}:8000", *ai_mounts,
                "-v", f"{vol_state}:/app/state", "-v", f"{vol_images}:/app/images",
                "-v", "examguardian-dev_deepface_cache:/home/app/.deepface:ro",
                "-e", "INFERENCE_IMAGES_PATH=/app/images",
                "-e", f"AI_API_KEY={ai_key}",
                "-e", f"JWT__ISSUER={jwt_issuer}",
                "-e", f"JWT__AUDIENCE={jwt_audience}",
                "-e", "IDENTITY_CHECK_WARMUP_INTERVAL_SECONDS=15",
                "-e", "OMP_WAIT_POLICY=PASSIVE", "-e", "OPENBLAS_NUM_THREADS=1",
                "examguardian-dev-ai_service",
            ],
            check=True, stdout=subprocess.DEVNULL,
        )

        nginx_conf = REPO_ROOT / "monitor" / "nginx.tls.conf"
        subprocess.run(
            [
                "docker", "run", "-d", "--name", nginx_name, "--network", network,
                "-p", f"127.0.0.1:{tls_port}:443",
                "--mount", f"type=bind,source={nginx_conf},target=/etc/nginx/conf.d/default.conf,readonly",
                "--mount", f"type=bind,source={tls_dir},target=/etc/nginx/tls,readonly",
                "nginx:alpine",
            ],
            check=True, stdout=subprocess.DEVNULL,
        )

        api_url = f"http://127.0.0.1:{api_port}"
        ai_url = f"http://127.0.0.1:{ai_port}"
        api_ready = ai_ready = False
        for _ in range(90):
            try:
                if not api_ready and _http_json(api_url, "/health/ready")[0] == 200:
                    api_ready = True
                st, body = _http_json(ai_url, "/health/ready")
                if st == 200 and isinstance(body, dict) and body.get("ready"):
                    ai_ready = True
                if api_ready and ai_ready:
                    break
            except OSError:
                pass
            time.sleep(1)
        if not (api_ready and ai_ready):
            raise RuntimeError(f"Stack failed readiness (api={api_ready}, ai={ai_ready})")

        # Provision exam + 2 test students
        st, auth_admin = _http_json(api_url, "/api/Auth/login", "POST", {"login": "admin", "password": admin_pw})
        assert st == 200, auth_admin
        teacher_token = auth_admin["response"]["accessToken"]

        students = []
        for idx, ref_bytes in enumerate((ref05_jpg, ref06_jpg)):
            login = f"test_qtreal_{idx}_{uuid4().hex[:8]}"
            pw = "Integration-Test-Password-2026!"
            st, created = _http_json(
                api_url, "/api/Students", "POST",
                {"fullName": f"Qt Real Participant {idx}", "login": login, "password": pw, "group": "QTREAL", "role": "Student"},
                teacher_token,
            )
            assert st == 201, created
            ref_key = secrets.token_urlsafe(32)
            _seed_reference_in_ai_container(ai_name, ref_key, ref_bytes)
            students.append({"id": created["id"], "login": login, "password": pw, "ref_key": ref_key})

        st, exam = _http_json(
            api_url, "/api/Exams", "POST",
            {
                "title": "Qt Real Media E2E " + uuid4().hex[:6],
                "durationMinutes": 30,
                "requireDeskCamera": True,
                "recordScreen": True,
                "allowSpeech": False,
                "questions": [
                    {"text": "Select option 0", "points": 2, "correctIndex": 0, "options": ["Correct", "Wrong"]}
                ],
            },
            teacher_token,
        )
        assert st == 201, exam
        exam_id = exam["id"]
        qid = str(exam["questions"][0]["id"])

        qt_path_prefix = ""
        if os.name == "nt":
            qt_bins = [r"C:\Qt\6.10.1\mingw_64\bin", r"C:\Qt\Tools\mingw1310_64\bin"]
            qt_path_prefix = ";".join(p for p in qt_bins if Path(p).is_dir()) + ";"

        configs = [
            {
                "student": students[0],
                "cam_dir": s0_cam_dir,
                "desk_dir": s0_desk_dir,
                "wav": pack_dir / "real_noise_keyboard.wav",
                "answers": {qid: 0},
                "expected_score": 100,
            },
            {
                "student": students[1],
                "cam_dir": s1_cam_dir,
                "desk_dir": s1_desk_dir,
                "wav": pack_dir / "real_speech_clear.wav",
                "answers": {qid: 1},
                "expected_score": 0,
            },
        ]

        for cfg in configs:
            stu = cfg["student"]
            adm = _sign_admission_jwt(stu["id"], exam_id, stu["ref_key"], ai_key, jwt_issuer)
            env = dict(
                os.environ,
                PATH=qt_path_prefix + os.environ.get("PATH", ""),
                QT_QPA_PLATFORM="offscreen",
                QT_QUICK_BACKEND="software",
                EXAMGUARDIAN_URL=f"https://127.0.0.1:{tls_port}",
                EXAMGUARDIAN_TEST_TLS_PORT=str(tls_port),
                EXAMGUARDIAN_TEST_CA=str(tls_dir / "ca.pem"),
                EXAMGUARDIAN_TEST_MODE="real_media",
                EXAMGUARDIAN_TEST_DURATION_SEC=str(duration_sec),
                EXAMGUARDIAN_TEST_EXAM_ID=str(exam_id),
                EXAMGUARDIAN_TEST_STUDENT_LOGIN=stu["login"],
                EXAMGUARDIAN_TEST_STUDENT_PASSWORD=stu["password"],
                EXAMGUARDIAN_TEST_ADMISSION=adm,
                EXAMGUARDIAN_TEST_ANSWERS=json.dumps(cfg["answers"]),
                EXAMGUARDIAN_TEST_CAMERA_FRAMES_DIR=str(cfg["cam_dir"]),
                EXAMGUARDIAN_TEST_DESK_FRAMES_DIR=str(cfg["desk_dir"]),
                EXAMGUARDIAN_TEST_WAV_PATH=str(cfg["wav"]),
            )
            procs.append(
                subprocess.Popen(
                    [str(client_bin), "--rehearsal"],
                    env=env,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                    text=True,
                )
            )

        with ThreadPoolExecutor(2) as pool:
            outputs = list(pool.map(lambda p: (*p.communicate(timeout=150), p.returncode), procs))

        client_results = []
        for idx, (out_txt, err_txt, rc) in enumerate(outputs):
            lines = [ln.strip() for ln in out_txt.splitlines() if ln.strip()]
            client_results.append({"student_index": idx, "exit_code": rc, "events": lines, "stderr": err_txt[-400:]})
            if rc != 0 or "Delivered" not in lines:
                raise RuntimeError(f"Qt appClient {idx} failed (rc={rc}): events={lines} stderr={err_txt}")

        # Wait up to 45s for Inference outbox drain AND post-clip camera/desk recording review to finish
        session_summaries = []
        expected_clips = duration_sec // 5
        deadline = time.time() + 45.0
        while True:
            session_summaries.clear()
            st_ai, ai_health = _http_json(ai_url, "/health/ready")
            delivery = ai_health.get("delivery", {}) if st_ai == 200 and isinstance(ai_health, dict) else {}
            outbox_pending = delivery.get("pending")
            outbox_failed = delivery.get("failed")

            for idx, cfg in enumerate(configs):
                stu = cfg["student"]
                _, rows = _http_json(api_url, f"/api/ExamSessions/by-student/{stu['id']}", token=teacher_token)
                sess = rows[0]
                sid = sess["id"]
                _, violations = _http_json(api_url, f"/api/Violations/by-session/{sid}", token=teacher_token)
                v_types = sorted({v["violationType"] for v in violations})

                stream_info = {}
                for stream in ("camera", "screen", "desk"):
                    _, chunks = _http_json(api_url, f"/api/video/{sid}/chunks?stream={stream}", token=teacher_token)
                    reviews = [c.get("cameraReview") or {} for c in chunks]
                    phone_flags = sum(
                        any(f.get("reason") == "cell_phone" for f in (r.get("intervals") or []))
                        for r in reviews
                    )
                    paper_changes = sum(len(((r.get("paper") or {}).get("changes") or [])) for r in reviews)
                    stream_info[stream] = {
                        "chunks": len(chunks),
                        "statuses": [r.get("status") for r in reviews],
                        "phone_flagged_clips": phone_flags,
                        "paper_changes": paper_changes,
                    }

                session_summaries.append({
                    "student_index": idx,
                    "role": "honest_holdout_actor05" if idx == 0 else "impostor_actor07_speech_desk_phone",
                    "session_id": sid,
                    "score": sess["score"],
                    "expected_score": cfg["expected_score"],
                    "evidence_status": sess.get("evidenceStatus"),
                    "identity_checks": sess["identityChecksCount"],
                    "last_identity_verified_at": sess["lastIdentityVerifiedAt"],
                    "live_violation_types": v_types,
                    "streams": stream_info,
                })

            s1_types = set(session_summaries[1]["live_violation_types"])
            if (
                reviews_complete(session_summaries, expected_clips)
                and outbox_failed == 0
                and all(s["identity_checks"] > 0 for s in session_summaries)
                and session_summaries[0]["last_identity_verified_at"]
                and outbox_pending == 0
                and "identity_uncertain" in s1_types
                and "voice_activity" in s1_types
            ):
                break
            if time.time() >= deadline:
                raise TimeoutError(f"Incomplete reviews or receipts: {delivery=} {session_summaries=}")
            time.sleep(1.5)

        # Decode first frame of uploaded Qt H.264 MP4 inside Core container to confirm valid H.264 bitstream
        for summary in session_summaries:
            sid = summary["session_id"]
            _, cam_chunks = _http_json(api_url, f"/api/video/{sid}/chunks?stream=camera", token=teacher_token)
            _, mp4_bytes = _http_json(api_url, cam_chunks[0]["url"])
            raw_rgb = subprocess.check_output(
                [
                    "docker", "exec", "-i", api_name, "sh", "-ec",
                    'clip=$(mktemp) && trap \'rm -f "$clip"\' EXIT && cat > "$clip" && '
                    'ffmpeg -loglevel error -i "$clip" -frames:v 1 -f rawvideo -pix_fmt rgb24 pipe:1',
                ],
                input=mp4_bytes,
                timeout=15,
            )
            summary["decoded_first_frame_rgb_bytes"] = len(raw_rgb)

        passed = qt_media_passed(session_summaries, expected_clips, outbox_pending) and outbox_failed == 0

        report = {
            "delivery": delivery,
            "admission": "test_fixture",
            "benchmark": "stage5_qt_real_media_e2e",
            "duration_sec": duration_sec,
            "passed": passed,
            "clients": client_results,
            "sessions": session_summaries,
        }
        if output_dir is not None:
            output_dir.mkdir(parents=True, exist_ok=True)
            (output_dir / "qt_real_media_report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
            md = [
                "# Stage 5 — Native Qt `appClient` Real-MP4 & Real-WAV Docker E2E Report",
                "",
                f"- **Stack:** `2 × Qt6 C++ appClient.exe` → `Nginx TLS (HTTPS)` → `ASP.NET Core + PostgreSQL 16` + `FastAPI Inference (Real Weights)`",
                f"- **Overall Verdict:** **{'PASS' if passed else 'FAIL'}** (`duration = {duration_sec}s`, `3` H.264 streams/student + live frames + 16 kHz PCM audio)",
                "",
                "Admission uses a test fixture. Identity counts come from periodic checks during the exam.",
                "",
                "| Student | Profile | Score | Identity checks | Last match (UTC) | Evidence | Decoded H.264 RGB | Live Alerts | Desk Phone Clips | Desk Paper Changes |",
                "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
                *[
                    f"| `#{s['student_index']}` | `{s['role']}` | `{s['score']}` | {s['identity_checks']} | {s['last_identity_verified_at'] or 'none'} | **`{s['evidence_status']}`** | `{s['decoded_first_frame_rgb_bytes']} B` | `{', '.join(s['live_violation_types']) or 'none'}` | **`{s['streams']['desk']['phone_flagged_clips']}`** | `{s['streams']['desk']['paper_changes']}` |"
                    for s in session_summaries
                ],
            ]
            (output_dir / "qt_real_media_report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
        return report
    finally:
        for proc in procs:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        for cname in (nginx_name, ai_name, api_name, db_name):
            subprocess.run(["docker", "rm", "--force", cname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for vname in (vol_images, vol_recordings, vol_state):
            subprocess.run(["docker", "volume", "rm", vname], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run(["docker", "network", "rm", network], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        shutil.rmtree(work_dir, ignore_errors=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--client-bin", type=Path, default=DEFAULT_CLIENT_BIN)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT_DIR)
    parser.add_argument("--duration-sec", type=int, default=20)
    args = parser.parse_args()
    rep = run_qt_real_media_e2e(args.client_bin, output_dir=args.output_dir, duration_sec=args.duration_sec)
    print("[QtRealMediaE2E] passed=", rep["passed"])
    print("[QtRealMediaE2E] sessions=", json.dumps(rep["sessions"]))
    if not rep["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
