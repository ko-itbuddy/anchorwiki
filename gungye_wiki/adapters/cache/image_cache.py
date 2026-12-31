"""External `0700`/`0600` binary asset cache implementing `BinaryAssetCachePort`."""

from __future__ import annotations

import hashlib
import io
import os
import shutil
import sys
from pathlib import Path

from gungye_wiki.adapters.system.any_link import all_below, is_link
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.program import starter
from gungye_wiki.adapters.vcs.inside import refuse_link_out
from gungye_wiki.domain.cache_policy import has_secret_content
from gungye_wiki.domain.design_unit import (
    ALLOWED_IMAGE_EXTS,
    MAX_UNIT_DIMENSION_PX,
    MAX_UNIT_IMAGE_BYTES,
    sanitize_unit_slug,
    svg_size,
)


class ImageReaderMissing(SystemExit):
    """Ends the command: a picture whose size nobody could read is not stored."""


def _holds(data: bytes, ext: str) -> bool:
    """Whether the file starts as its ending says; the reader of sizes goes by the content alone."""
    if ext == ".png":
        return data.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    return data.startswith(b"\xff\xd8")


def _raster_size(data: bytes, ext: str) -> tuple[int, int]:
    try:
        import imagesize
    except ImportError:
        raise ImageReaderMissing(
            "FAIL sizes of pictures are read with the package imagesize, which this Python does not have "
            f"({sys.executable}). Run: {starter(Path(__file__).resolve().parents[3])} install parsers --yes"
        ) from None
    if _holds(data, ext):  # bytes in memory only: a text would be opened as a file or an address
        width, height = imagesize.get(io.BytesIO(data), exif_rotation=False)
        if (width, height) != (-1, -1):
            return width, height
    kind = "JPEG" if ext in (".jpg", ".jpeg") else ext[1:].upper()
    raise ValueError(f"corrupt or unrecognized {kind} header")


def inspect_image_bytes(
    data: bytes,
    ext: str,
    *,
    max_px: int = MAX_UNIT_DIMENSION_PX,
    max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> tuple[int, int]:
    """Width and height of an image that may be stored: its kind, its bytes and its sides within the limits."""
    norm_ext = ext.lower().strip()
    if norm_ext and not norm_ext.startswith("."):
        norm_ext = "." + norm_ext
    if norm_ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(f"unsupported image extension: {ext!r}")
    if not data:
        raise ValueError("empty image data")
    if len(data) > max_bytes:
        raise ValueError(f"image exceeds {max_bytes} bytes")

    width, height = svg_size(data) if norm_ext == ".svg" else _raster_size(data, norm_ext)
    if width <= 0 or height <= 0:
        raise ValueError(f"invalid image dimensions: {width}x{height}px")
    if width > max_px or height > max_px:
        raise ValueError(
            f"image dimensions {width}x{height}px exceed unit limit ({max_px}px); "
            "export individual Frame/Component units instead of full canvas"
        )
    return width, height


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
        for p in all_below(self.root):
            if p.is_file() or is_link(p):
                p.unlink()
                removed += 1
            elif p.is_dir():
                try:
                    p.rmdir()
                except OSError:
                    pass
        if is_link(self.root):  # the user keeps the cache elsewhere
            return removed
        try:
            self.root.rmdir()
        except OSError:
            pass
        return removed
