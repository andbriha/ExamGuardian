"""Fetch only the pinned RAVDESS video members, with bounded input and output."""
import hashlib
from pathlib import Path
import re
import struct
import time
import urllib.request as http
import zlib

REPO_ROOT = Path(__file__).resolve().parents[2]
MAX_CLIP_BYTES = 16_000_000
MANIFEST_PATH = REPO_ROOT / "tests" / "ai_realism" / "ravdess_speech.json"
DEFAULT_CACHE_DIR = REPO_ROOT / ".cache" / "ai_realism" / "ravdess_speech"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _fetch_range(url: str, start: int, end: int) -> bytes:
    byte_range = f"{start}-{end}"
    for attempt in range(3):
        try:
            req = http.Request(
                url,
                headers={
                    "Range": f"bytes={byte_range}",
                    "User-Agent": "ExamGuardian-noncommercial-evaluation/1.0",
                },
            )
            with http.urlopen(req, timeout=45) as resp:
                if resp.status != 206:
                    raise ValueError(f"Expected HTTP 206, got {resp.status}")
                match = re.fullmatch(r"bytes (\d+)-(\d+)/(\d+)", resp.headers.get("Content-Range", ""))
                if not match:
                    raise ValueError(f"Unexpected Content-Range: {resp.headers.get('Content-Range')}")
                got_start, got_end, _ = map(int, match.groups())
                if got_start != start or got_end != end:
                    raise ValueError(f"Range mismatch: requested {byte_range}, got {got_start}-{got_end}")
                if got_end - got_start > 16_000_000:
                    raise ValueError("Refusing range larger than 16 MB")
                payload = resp.read(got_end - got_start + 1)
                if len(payload) != got_end - got_start + 1:
                    raise ValueError("Truncated range payload")
                return payload
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(4 * (attempt + 1))
    raise RuntimeError("Unreachable")


def ensure_ravdess_clip(cache_dir: Path, actor: str, spec: dict, *, allow_download: bool) -> Path:
    if not re.fullmatch(r"[0-9]{2}", actor) or not re.fullmatch(
        rf"02-01-(?:[0-9]{{2}}-){{4}}{actor}\.mp4", spec["file"]
    ):
        raise ValueError("Unexpected RAVDESS member name")
    cache_dir.mkdir(parents=True, exist_ok=True)
    target = cache_dir / spec["file"]
    if target.is_file():
        digest = _sha256_bytes(target.read_bytes())
        if digest == spec["sha256"]:
            return target
        if not allow_download:
            raise ValueError(f"SHA-256 mismatch for {target}: expected {spec['sha256']}, got {digest}")

    if not allow_download:
        raise FileNotFoundError(f"Missing cached RAVDESS clip {target} (run without --offline to download)")

    url = f"https://zenodo.org/records/1188976/files/Video_Speech_Actor_{actor}.zip"
    start = int(spec["offset"])
    comp_len = int(spec["compressed"])
    if start < 0 or not 0 < comp_len <= MAX_CLIP_BYTES:
        raise ValueError("Invalid RAVDESS archive range")
    chunk = _fetch_range(url, start, start + comp_len + 1023)
    if not chunk.startswith(b"PK\x03\x04"):
        raise ValueError(f"Invalid ZIP local header for Actor_{actor}/{spec['file']}")
    # Local ZIP header, starting at the compression method (byte 8).
    comp_method, _, _, _, _, _, name_len, extra_len = struct.unpack_from("<HHHIIIHH", chunk, 8)
    member_name = chunk[30 : 30 + name_len].decode("utf-8")
    expected_member = f"Actor_{actor}/{spec['file']}"
    if member_name != expected_member:
        raise ValueError(f"Unexpected ZIP member {member_name}, expected {expected_member}")
    body_start = 30 + name_len + extra_len
    raw = chunk[body_start : body_start + comp_len]
    if len(raw) != comp_len or comp_method not in (0, 8):
        raise ValueError("Missing or unsupported RAVDESS archive entry")
    data = raw
    if comp_method == 8:
        decoder = zlib.decompressobj(-15)
        data = decoder.decompress(raw, MAX_CLIP_BYTES + 1)
        if len(data) > MAX_CLIP_BYTES or not decoder.eof or decoder.unused_data:
            raise ValueError("Invalid or oversized RAVDESS clip")
    digest = _sha256_bytes(data)
    if digest != spec["sha256"]:
        raise ValueError(f"Downloaded clip SHA-256 mismatch for {spec['file']}: {digest}")
    target.write_bytes(data)
    return target
