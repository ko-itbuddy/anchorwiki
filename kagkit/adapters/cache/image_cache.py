"""External `0700`/`0600` binary asset cache implementing `BinaryAssetCachePort`."""

from __future__ import annotations

import hashlib
import os
import shutil
from pathlib import Path

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.vcs.inside import refuse_link_out
from kagkit.domain.cache_policy import has_secret_content
from kagkit.domain.design_unit import (
    MAX_UNIT_DIMENSION_PX,
    inspect_image_bytes,
    sanitize_unit_slug,
)


class DesignImageCache:
    """Stores per-unit Figma/Confluence/Jira images strictly outside the git repository."""

    def __init__(self, cache_dir: str | Path | None = None) -> None:
        base = Path(cache_dir) if cache_dir is not None else default_cache_dir()
        self.root = base / "design-units"

    def store_image(
        self,
        source: str,
        unit_id: str,
        data: bytes,
        ext: str,
        *,
        version: str = "v1",
        max_px: int = MAX_UNIT_DIMENSION_PX,
    ) -> tuple[str, str, int, int]:
        norm_ext = ("." + ext.lstrip(".")).lower()
        width, height = inspect_image_bytes(data, norm_ext, max_px=max_px)
        if norm_ext == ".svg":
            svg_text = data.decode("utf-8")
            if has_secret_content(svg_text):
                raise ValueError("refused_secret in svg")

        img_sha = hashlib.sha256(data).hexdigest()
        src_slug = sanitize_unit_slug(source)
        unit_slug = sanitize_unit_slug(unit_id)
        ver_slug = sanitize_unit_slug(version or "v1")
        rel_path = f"{src_slug}/{unit_slug}@{ver_slug}-{img_sha[:12]}{norm_ext}"

        src_dir = self.root / src_slug
        src_dir.mkdir(parents=True, exist_ok=True)
        for d in (self.root, src_dir):
            try:
                os.chmod(d, 0o700)
            except OSError:
                pass

        dest = self.root / rel_path
        dest.write_bytes(data)
        try:
            os.chmod(dest, 0o600)
        except OSError:
            pass

        return rel_path, img_sha, width, height

    def resolve(self, rel_path: str) -> Path:
        if not rel_path or rel_path.startswith(("/", "\\")):
            raise ValueError(f"invalid cache relative path: {rel_path!r}")
        if ".." in rel_path.replace("\\", "/").split("/"):
            raise ValueError(f"path traversal denied in cache path: {rel_path!r}")
        root_resolved = self.root.resolve()
        target = (root_resolved / rel_path).resolve()
        if not target.is_relative_to(root_resolved):
            raise ValueError(f"cache path escapes cache root: {rel_path!r}")
        return target

    def copy_to(self, rel_path: str, dest_dir: str, stem: str) -> str | None:
        if not rel_path:
            return None
        cached_path = self.resolve(rel_path)
        if not cached_path.is_file():
            return None
        ext = cached_path.suffix.lower()
        dest_name = f"{stem}{ext}"
        target_dir = Path(dest_dir)
        target_dir.mkdir(parents=True, exist_ok=True)
        refuse_link_out(target_dir, target_dir / dest_name)
        shutil.copy2(cached_path, target_dir / dest_name)
        return dest_name

    def purge(self) -> int:
        if not self.root.is_dir():
            return 0
        removed = 0
        for p in sorted(self.root.rglob("*"), reverse=True):
            if p.is_file():
                p.unlink()
                removed += 1
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        try:
            self.root.rmdir()
        except OSError:
            pass
        return removed
