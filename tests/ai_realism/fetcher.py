"""Lazy external media fetcher supporting Hugging Face Datasets, Google Drive, HTTPS, local files, and proc://."""
from __future__ import annotations

import hashlib
import http.cookiejar
import os
from pathlib import Path
import re
import shutil
import urllib.error
import urllib.parse
import urllib.request

from .procedural import generate_procedural_asset
from .registry import MediaAsset
from .runtime import REPO_ROOT


DEFAULT_CACHE_DIR = REPO_ROOT / ".cache" / "ai_realism"


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            h.update(chunk)
    return h.hexdigest()


def _expand_env_template(uri: str) -> str | None:
    """Expand ${VAR} placeholders; return None if a required variable is unset/empty."""
    missing = False

    def repl(match: re.Match[str]) -> str:
        nonlocal missing
        name = match.group(1)
        val = os.environ.get(name, "").strip()
        if not val:
            missing = True
            return ""
        return val

    expanded = re.sub(r"\$\{([A-Za-z0-9_]+)\}", repl, uri)
    return None if missing else expanded


def resolve_file_uri(uri: str) -> Path:
    """Convert `file:///C:/...`, `file://C:\\...`, or `file:///path` cleanly across Windows and POSIX."""
    if not uri.startswith("file://"):
        raise ValueError(f"Not a file:// URI: {uri}")
    raw_local = urllib.parse.unquote(uri[len("file://"):])
    if os.name == "nt" and len(raw_local) >= 3 and raw_local[0] == "/" and raw_local[2] == ":":
        raw_local = raw_local[1:]
    return Path(raw_local)


def resolve_hf_url(uri: str) -> str:
    """Convert hf://datasets/<owner>/<repo>/<path>[@<rev>] to a direct Hugging Face HTTPS resolve URL."""
    prefix = "hf://datasets/"
    if not uri.startswith(prefix):
        raise ValueError(f"Not a Hugging Face dataset URI: {uri}")
    rest = uri[len(prefix):]
    revision = "main"
    if "@" in rest:
        rest, revision = rest.rsplit("@", 1)
    parts = [p for p in rest.split("/") if p]
    if len(parts) < 3:
        raise ValueError(f"hf:// URI must include <owner>/<repo>/<path>: {uri}")
    owner, repo = parts[0], parts[1]
    rel_path = "/".join(parts[2:])
    return f"https://huggingface.co/datasets/{owner}/{repo}/resolve/{revision}/{rel_path}"


def resolve_gdrive_url(uri: str) -> str:
    prefix = "gdrive://"
    if not uri.startswith(prefix):
        raise ValueError(f"Not a Google Drive URI: {uri}")
    file_id = uri[len(prefix):].strip("/")
    if not re.fullmatch(r"[A-Za-z0-9_-]{10,128}", file_id):
        raise ValueError(f"Invalid Google Drive file ID in {uri}")
    return f"https://drive.usercontent.google.com/download?id={file_id}&export=download&confirm=t"


class AssetFetcher:
    def __init__(
        self,
        cache_dir: Path | None = None,
        offline_only: bool = False,
        force_synthetic: bool = False,
        local_override_dir: Path | None = None,
        timeout_sec: int = 45,
    ):
        env_cache = os.environ.get("EXAMGUARDIAN_AI_CACHE", "").strip()
        self.cache_dir = Path(env_cache) if env_cache else (cache_dir or DEFAULT_CACHE_DIR)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.offline_only = offline_only
        self.force_synthetic = force_synthetic
        env_local = os.environ.get("EXAMGUARDIAN_LOCAL_MEDIA_DIR", "").strip()
        self.local_override_dir = local_override_dir or (Path(env_local) if env_local else None)
        self.resolved_media: dict[str, dict] = {}
        self.timeout_sec = timeout_sec

    def _extension_for(self, asset: MediaAsset, uri: str) -> str:
        clean = uri.split("?", 1)[0].split("@", 1)[0]
        for ext in (".mp4", ".wav", ".jpg", ".jpeg", ".png"):
            if clean.lower().endswith(ext):
                return ext
        return {"video": ".mp4", "audio": ".wav", "image": ".jpg"}.get(asset.kind, ".bin")

    def _verify_hash(self, path: Path, expected_sha256: str | None) -> None:
        if expected_sha256:
            actual = sha256_file(path)
            if actual.lower() != expected_sha256.lower():
                path.unlink(missing_ok=True)
                raise ValueError(
                    f"SHA-256 mismatch for {path.name}: expected {expected_sha256}, got {actual}"
                )

    def _download_http(self, url: str, target: Path, headers: dict[str, str] | None = None) -> None:
        jar = http.cookiejar.CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        req = urllib.request.Request(url, headers={"User-Agent": "ExamGuardian-Eval/1.0", **(headers or {})})
        tmp = target.with_name(target.name + ".part")
        try:
            with opener.open(req, timeout=self.timeout_sec) as resp, tmp.open("wb") as out:
                if resp.status >= 400:
                    raise urllib.error.HTTPError(url, resp.status, "Download failed", resp.headers, None)
                shutil.copyfileobj(resp, out, length=65536)
            tmp.replace(target)
        except Exception:
            tmp.unlink(missing_ok=True)
            raise

    def fetch(self, asset: MediaAsset) -> tuple[Path, str]:
        """Return `(local_path, resolved_source_scheme)` for `asset`."""
        path, source = self._resolve(asset)
        if asset.id not in self.resolved_media:
            self.resolved_media[asset.id] = {
                "source": source, "file": path.name, "sha256": sha256_file(path)
            }
        return path, source

    def _resolve(self, asset: MediaAsset) -> tuple[Path, str]:
        # 1. Optional local drop-in override folder for freshly recorded volunteer/webcam clips.
        if self.force_synthetic:
            uri = next((s for s in asset.sources if s.startswith("proc://")), None)
            if not uri:
                raise ValueError(f"No procedural source for {asset.id}")
            return generate_procedural_asset(uri, self.cache_dir, force_synthetic=True), "procedural"
        if self.local_override_dir and self.local_override_dir.is_dir():
            for ext in (".mp4", ".wav", ".jpg", ".jpeg", ".png"):
                candidate = self.local_override_dir / f"{asset.id}{ext}"
                # Legacy public packs mislabeled the p02 downward clip as p01.
                if asset.id == "face_looking_down_p01" and (self.local_override_dir / "real_face_looking_down_p02.mp4").exists():
                    continue
                if candidate.is_file():
                    self._verify_hash(candidate, asset.sha256)
                    return candidate, "local_override"

        errors: list[str] = []
        for raw_uri in asset.sources:
            uri = _expand_env_template(raw_uri)
            if uri is None:
                continue

            if uri.startswith("proc://"):
                path = generate_procedural_asset(uri, self.cache_dir, force_synthetic=self.force_synthetic)
                return path, "procedural"

            if uri.startswith("file://"):
                local_path = resolve_file_uri(uri)
                if local_path.is_file():
                    try:
                        self._verify_hash(local_path, asset.sha256)
                        return local_path, "file"
                    except ValueError as exc:
                        errors.append(str(exc))
                        continue
                errors.append(f"{uri}: file not found")
                continue

            ext = self._extension_for(asset, uri)
            uri_key = hashlib.sha256(uri.encode("utf-8")).hexdigest()[:12]
            cached = self.cache_dir / "downloads" / f"{asset.id}_{uri_key}{ext}"
            cached.parent.mkdir(parents=True, exist_ok=True)

            if cached.is_file():
                try:
                    self._verify_hash(cached, asset.sha256)
                    scheme = uri.split("://", 1)[0]
                    return cached, scheme
                except ValueError as exc:
                    errors.append(str(exc))

            if self.offline_only:
                errors.append(f"{uri}: skipped in offline_only mode")
                continue

            try:
                headers: dict[str, str] = {}
                if uri.startswith("hf://"):
                    url = resolve_hf_url(uri)
                    hf_token = os.environ.get("HF_TOKEN", "").strip()
                    if hf_token:
                        headers["Authorization"] = f"Bearer {hf_token}"
                    scheme = "hf"
                elif uri.startswith("gdrive://"):
                    url = resolve_gdrive_url(uri)
                    scheme = "gdrive"
                elif uri.startswith(("https://", "http://")):
                    url = uri
                    scheme = "https"
                else:
                    errors.append(f"Unsupported URI scheme: {uri}")
                    continue

                self._download_http(url, cached, headers=headers)
                self._verify_hash(cached, asset.sha256)
                return cached, scheme
            except Exception as exc:
                errors.append(f"{uri}: {type(exc).__name__}: {exc}")

        raise RuntimeError(f"Could not resolve any source for asset '{asset.id}': {'; '.join(errors)}")
