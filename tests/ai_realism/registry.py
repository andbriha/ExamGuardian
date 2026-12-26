"""Tag-based asset registry. Scenarios query tags instead of hardcoding filenames."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import random
from typing import Iterable


DEFAULT_CATALOG_PATH = Path(__file__).resolve().parent / "catalog.json"
OVERLAY_FILENAMES = ("catalog_overlay.json", "catalog_patch.json")


@dataclass(frozen=True)
class MediaAsset:
    id: str
    kind: str
    duration_sec: float
    tags: frozenset[str]
    sources: tuple[str, ...]
    license: str = "CC0-1.0"
    pii: str = "none"
    sha256: str | None = None
    fps: int | None = None
    sample_rate: int | None = None

    @property
    def origin(self) -> str:
        for tag in sorted(self.tags):
            if tag.startswith("origin:"):
                return tag.split(":", 1)[1]
        return "unknown"

    def matches(
        self,
        require: Iterable[str] = (),
        any_of: Iterable[str] = (),
        exclude: Iterable[str] = (),
        allowed_origins: Iterable[str] | None = None,
        allow_consented_pii: bool = True,
    ) -> bool:
        req_set = set(require)
        if not req_set.issubset(self.tags):
            return False
        any_set = set(any_of)
        if any_set and not (any_set & self.tags):
            return False
        exc_set = set(exclude)
        if exc_set & self.tags:
            return False
        if not allow_consented_pii and self.pii == "consented_volunteer":
            return False
        if allowed_origins is not None and self.origin not in set(allowed_origins):
            return False
        return True


def _parse_catalog_payload(raw: bytes, path: Path) -> list[MediaAsset]:
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml  # Optional: only required if user switches to YAML catalog.

        payload = yaml.safe_load(raw.decode("utf-8"))
    else:
        payload = json.loads(raw.decode("utf-8-sig"))

    rows = payload.get("assets") or []
    if not rows:
        raise ValueError(f"Catalog {path} contains no assets")

    return [
        MediaAsset(
            id=str(row["id"]),
            kind=str(row["kind"]),
            duration_sec=float(row.get("duration_sec", 0.0)),
            tags=frozenset(str(t) for t in row.get("tags", [])),
            sources=tuple(str(s) for s in row.get("sources", [])),
            license=str(row.get("license", "CC0-1.0")),
            pii=str(row.get("pii", "none")),
            sha256=row.get("sha256"),
            fps=int(row["fps"]) if row.get("fps") is not None else None,
            sample_rate=int(row["sample_rate"]) if row.get("sample_rate") is not None else None,
        )
        for row in rows
    ]


class AssetRegistry:
    def __init__(
        self,
        assets: Iterable[MediaAsset],
        catalog_sha256: str,
        *,
        overlay_ids: Iterable[str] = (),
        allowed_origins: Iterable[str] | None = None,
        allow_consented_pii: bool = True,
    ):
        items = list(assets)
        seen: set[str] = set()
        for item in items:
            if item.id in seen:
                raise ValueError(f"Duplicate asset id in catalog: {item.id}")
            if not item.tags:
                raise ValueError(f"Asset {item.id} must declare at least one tag")
            if not item.sources:
                raise ValueError(f"Asset {item.id} must declare at least one source URI")
            seen.add(item.id)
        self._assets = tuple(items)
        self._by_id = {a.id: a for a in self._assets}
        self._overlay_ids = frozenset(overlay_ids)
        self.catalog_sha256 = catalog_sha256
        self.allowed_origins = set(allowed_origins) if allowed_origins is not None else None
        self.allow_consented_pii = allow_consented_pii

    @classmethod
    def from_file(
        cls,
        path: Path = DEFAULT_CATALOG_PATH,
        allowed_origins: Iterable[str] | None = None,
        allow_consented_pii: bool = True,
        *,
        overlay_paths: Iterable[Path] = (),
        local_override_dir: Path | None = None,
        force_synthetic: bool = False,
    ) -> "AssetRegistry":
        base_raw = path.read_bytes()
        hasher = hashlib.sha256(base_raw)
        merged_by_id: dict[str, MediaAsset] = {
            asset.id: asset for asset in _parse_catalog_payload(base_raw, path)
        }
        overlay_ids: set[str] = set()

        if not force_synthetic:
            resolved_overlays = [p for p in overlay_paths if p is not None]
            env_local = os.environ.get("EXAMGUARDIAN_LOCAL_MEDIA_DIR", "").strip()
            effective_local = local_override_dir or (Path(env_local) if env_local else None)
            if effective_local and effective_local.is_dir():
                for candidate_name in OVERLAY_FILENAMES:
                    candidate = effective_local / candidate_name
                    if candidate.is_file() and candidate not in resolved_overlays:
                        resolved_overlays.append(candidate)

            for ov_path in resolved_overlays:
                ov_raw = ov_path.read_bytes()
                hasher.update(b"\x00")
                hasher.update(ov_raw)
                for ov_asset in _parse_catalog_payload(ov_raw, ov_path):
                    merged_by_id[ov_asset.id] = ov_asset
                    overlay_ids.add(ov_asset.id)

        return cls(
            merged_by_id.values(),
            catalog_sha256=hasher.hexdigest(),
            overlay_ids=overlay_ids,
            allowed_origins=allowed_origins,
            allow_consented_pii=allow_consented_pii,
        )

    @property
    def all_assets(self) -> tuple[MediaAsset, ...]:
        return self._assets

    @property
    def overlay_ids(self) -> frozenset[str]:
        return self._overlay_ids

    def get(self, asset_id: str) -> MediaAsset:
        if asset_id not in self._by_id:
            raise KeyError(f"Unknown asset id: {asset_id}")
        return self._by_id[asset_id]

    def select(
        self,
        require: Iterable[str] = (),
        any_of: Iterable[str] = (),
        exclude: Iterable[str] = (),
    ) -> list[MediaAsset]:
        return [
            asset
            for asset in self._assets
            if asset.matches(
                require=require,
                any_of=any_of,
                exclude=exclude,
                allowed_origins=self.allowed_origins,
                allow_consented_pii=self.allow_consented_pii,
            )
        ]

    def pick(
        self,
        require: Iterable[str] = (),
        any_of: Iterable[str] = (),
        exclude: Iterable[str] = (),
        seed: int | None = None,
        rng: random.Random | None = None,
    ) -> MediaAsset:
        matches = self.select(require=require, any_of=any_of, exclude=exclude)
        if not matches:
            raise LookupError(
                f"No catalog asset matched require={list(require)} any_of={list(any_of)} exclude={list(exclude)}"
            )
        if self._overlay_ids:
            preferred = [asset for asset in matches if asset.id in self._overlay_ids]
            if preferred:
                matches = preferred
        if rng is not None:
            return rng.choice(matches)
        if seed is not None:
            return random.Random(seed).choice(matches)
        return matches[0]
