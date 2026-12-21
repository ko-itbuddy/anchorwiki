"""Pure domain helpers for Figma/UI design units and image header inspection.

No I/O and no third-party dependencies. Image header parsing uses built-in
`int.from_bytes` so this module stays inside `PURE_STDLIB`.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any

MAX_UNIT_DIMENSION_PX = 4096
MAX_UNIT_IMAGE_BYTES = 10 * 1024 * 1024
VALID_UNIT_KINDS: frozenset[str] = frozenset({"screen", "component", "section", "page"})
ALLOWED_IMAGE_EXTS: frozenset[str] = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})

_WIN_RESERVED_NAMES: frozenset[str] = frozenset(
    {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        "COM1",
        "COM2",
        "COM3",
        "COM4",
        "COM5",
        "COM6",
        "COM7",
        "COM8",
        "COM9",
        "LPT1",
        "LPT2",
        "LPT3",
        "LPT4",
        "LPT5",
        "LPT6",
        "LPT7",
        "LPT8",
        "LPT9",
    }
)

_FIGMA_URL_RE = re.compile(
    r"^https?://(?:www\.)?figma\.com/(?:design|file|board|proto)/([A-Za-z0-9]+)(?:/[^?#]*)?(?:\?([^#]*))?(?:#.*)?$",
    re.IGNORECASE,
)
_HEX_ESC_RE = re.compile(r"%([0-9A-Fa-f]{2})")
_SIMPLE_NODE_DASH_RE = re.compile(r"^\d+-\d+$")
_NON_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:[\\/]")
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SOF_MARKERS: frozenset[int] = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)
_SVG_TAG_RE = re.compile(r"<svg\b([^>]*)>", re.IGNORECASE | re.DOTALL)
_SVG_ATTR_RE = re.compile(r"""\b(width|height|viewBox)\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_SVG_NUM_RE = re.compile(r"^\s*([0-9]+(?:\.[0-9]+)?)\s*(?:px)?\s*$", re.IGNORECASE)


def sanitize_unit_slug(raw: str) -> str:
    """Convert an arbitrary unit/node/source identifier into an NTFS-safe slug."""
    cleaned = raw.strip().replace(":", "-").replace("/", "-").replace("\\", "-")
    cleaned = _NON_SLUG_RE.sub("-", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip(".-_")
    if not cleaned:
        raise ValueError(f"empty slug from {raw!r}")
    base = cleaned.split(".", 1)[0].upper()
    if base in _WIN_RESERVED_NAMES:
        raise ValueError(f"reserved filename slug not allowed: {raw!r}")
    return cleaned


def _pct_decode(value: str) -> str:
    return _HEX_ESC_RE.sub(lambda m: chr(int(m.group(1), 16)), value)


def parse_figma_url(url: str) -> dict[str, Any]:
    """Parse a Figma URL into file key and canonical node ID metadata."""
    text = url.strip()
    m = _FIGMA_URL_RE.match(text)
    if not m:
        raise ValueError(f"not a valid Figma URL: {url!r}")
    file_key = m.group(1)
    query = m.group(2) or ""
    raw_node_id = ""
    for part in query.split("&"):
        if not part:
            continue
        if "=" not in part:
            continue
        k, v = part.split("=", 1)
        if _pct_decode(k).lower() == "node-id":
            raw_node_id = _pct_decode(v.replace("+", " ")).strip()
            break

    node_id = ""
    safe_node_id = ""
    if raw_node_id:
        if _SIMPLE_NODE_DASH_RE.match(raw_node_id):
            node_id = raw_node_id.replace("-", ":")
        else:
            node_id = raw_node_id
        safe_node_id = sanitize_unit_slug(node_id)

    return {
        "file_key": file_key,
        "node_id": node_id,
        "safe_node_id": safe_node_id,
        "has_node_id": bool(node_id),
    }


def _parse_png_size(data: bytes) -> tuple[int, int]:
    if len(data) < 24 or data[:8] != _PNG_SIG or data[12:16] != b"IHDR":
        raise ValueError("corrupt or unrecognized PNG header")
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return width, height


def _parse_jpeg_size(data: bytes) -> tuple[int, int]:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        raise ValueError("corrupt or unrecognized JPEG header")
    idx = 2
    n = len(data)
    while idx < n:
        if data[idx] != 0xFF:
            raise ValueError("corrupt JPEG marker stream")
        while idx < n and data[idx] == 0xFF:
            idx += 1
        if idx >= n:
            break
        marker = data[idx]
        idx += 1
        if marker in (0xD8, 0x01) or (0xD0 <= marker <= 0xD7):
            continue
        if marker in (0xD9, 0xDA):
            break
        if idx + 2 > n:
            raise ValueError("truncated JPEG segment length")
        seg_len = int.from_bytes(data[idx : idx + 2], "big")
        if seg_len < 2 or idx + seg_len > n:
            raise ValueError("invalid JPEG segment length")
        if marker in _JPEG_SOF_MARKERS:
            if seg_len < 7:
                raise ValueError("truncated JPEG SOF segment")
            height = int.from_bytes(data[idx + 3 : idx + 5], "big")
            width = int.from_bytes(data[idx + 5 : idx + 7], "big")
            return width, height
        idx += seg_len
    raise ValueError("JPEG SOF marker not found")


def _parse_webp_size(data: bytes) -> tuple[int, int]:
    if len(data) < 25 or data[:4] != b"RIFF" or data[8:12] != b"WEBP":
        raise ValueError("corrupt or unrecognized WEBP header")
    chunk = data[12:16]
    if chunk == b"VP8 ":
        if len(data) < 30 or data[23:26] != b"\x9d\x01\x2a":
            raise ValueError("invalid WEBP VP8 frame header")
        width = int.from_bytes(data[26:28], "little") & 0x3FFF
        height = int.from_bytes(data[28:30], "little") & 0x3FFF
        return width, height
    if chunk == b"VP8L":
        if data[20] != 0x2F:
            raise ValueError("invalid WEBP VP8L signature")
        bits = int.from_bytes(data[21:25], "little")
        width = (bits & 0x3FFF) + 1
        height = ((bits >> 14) & 0x3FFF) + 1
        return width, height
    if chunk == b"VP8X":
        if len(data) < 30:
            raise ValueError("invalid WEBP VP8X header")
        width = int.from_bytes(data[24:27], "little") + 1
        height = int.from_bytes(data[27:30], "little") + 1
        return width, height
    raise ValueError(f"unsupported WEBP chunk type: {chunk!r}")


def _parse_svg_size(data: bytes) -> tuple[int, int]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("SVG is not valid UTF-8") from exc
    m = _SVG_TAG_RE.search(text)
    if not m:
        raise ValueError("corrupt or unrecognized SVG (missing <svg> tag)")
    attrs_raw = m.group(1)
    attrs: dict[str, str] = {}
    for am in _SVG_ATTR_RE.finditer(attrs_raw):
        key = am.group(1).lower()
        val = am.group(2) if am.group(2) is not None else (am.group(3) or "")
        attrs[key] = val.strip()

    width = 0
    height = 0
    if "width" in attrs:
        wm = _SVG_NUM_RE.match(attrs["width"])
        if wm:
            width = math.ceil(float(wm.group(1)))
    if "height" in attrs:
        hm = _SVG_NUM_RE.match(attrs["height"])
        if hm:
            height = math.ceil(float(hm.group(1)))
    if width > 0 and height > 0:
        return width, height

    if "viewbox" in attrs:
        parts = re.split(r"[\s,]+", attrs["viewbox"].strip())
        if len(parts) == 4:
            try:
                vb_w = math.ceil(float(parts[2]))
                vb_h = math.ceil(float(parts[3]))
                if width <= 0:
                    width = vb_w
                if height <= 0:
                    height = vb_h
            except ValueError:
                pass

    if width > 0 and height > 0:
        return width, height
    if "%" in attrs.get("width", "") or "%" in attrs.get("height", ""):
        return (1, 1)
    raise ValueError("SVG missing numeric width/height or viewBox")


def inspect_image_bytes(
    data: bytes,
    ext: str,
    *,
    max_px: int = MAX_UNIT_DIMENSION_PX,
    max_bytes: int = MAX_UNIT_IMAGE_BYTES,
) -> tuple[int, int]:
    """Validate image header, byte cap, and unit dimension limit without external libs."""
    norm_ext = ext.lower().strip()
    if norm_ext and not norm_ext.startswith("."):
        norm_ext = "." + norm_ext
    if norm_ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError(f"unsupported image extension: {ext!r}")
    if not data:
        raise ValueError("empty image data")
    if len(data) > max_bytes:
        raise ValueError(f"image exceeds {max_bytes} bytes")

    if norm_ext == ".png":
        width, height = _parse_png_size(data)
    elif norm_ext in (".jpg", ".jpeg"):
        width, height = _parse_jpeg_size(data)
    elif norm_ext == ".webp":
        width, height = _parse_webp_size(data)
    elif norm_ext == ".svg":
        width, height = _parse_svg_size(data)
    else:
        raise ValueError(f"unsupported image extension: {ext!r}")

    if width <= 0 or height <= 0:
        raise ValueError(f"invalid image dimensions: {width}x{height}px")
    if width > max_px or height > max_px:
        raise ValueError(
            f"image dimensions {width}x{height}px exceed unit limit ({max_px}px); "
            "export individual Frame/Component units instead of full canvas"
        )
    return width, height


@dataclass(frozen=True)
class DesignUnitSpec:
    unit_id: str
    title: str
    unit_kind: str = "screen"
    version: str = "v1"
    connector: str = ""
    file_key: str = ""
    node_id: str = ""
    page_id: str = ""
    parent_unit_id: str = ""
    image_sha256: str = ""
    image_width: int = 0
    image_height: int = 0
    cached_image_rel: str = ""
    extra_images: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    body: str = ""


def normalize_keywords(items: Any) -> tuple[str, ...]:
    """Deduplicate and trim keyword strings while preserving order."""
    if not items:
        return ()
    if isinstance(items, str):
        raw_list = [p for p in items.split(",")]
    else:
        raw_list = [str(p) for p in items]
    seen: set[str] = set()
    out: list[str] = []
    for raw in raw_list:
        kw = " ".join(raw.split()).strip()
        if not kw:
            continue
        low = kw.lower()
        if low in seen:
            continue
        seen.add(low)
        out.append(kw)
    return tuple(out)


def _is_absolute_path(path: str) -> bool:
    return path.startswith(("/", "\\")) or bool(_DRIVE_PREFIX_RE.match(path))


def render_unit_markdown(spec: DesignUnitSpec) -> str:
    """Render a deterministic LF-terminated `.unit.md` file."""
    if spec.unit_kind not in VALID_UNIT_KINDS:
        raise ValueError(
            f"invalid unit_kind {spec.unit_kind!r}; expected one of {sorted(VALID_UNIT_KINDS)}"
        )
    if not spec.unit_id.strip():
        raise ValueError("unit_id cannot be empty")
    if not spec.title.strip():
        raise ValueError("title cannot be empty")
    if spec.cached_image_rel and _is_absolute_path(spec.cached_image_rel):
        raise ValueError("cached_image_rel must be a relative cache path, not absolute")
    for ex in spec.extra_images:
        if ex and _is_absolute_path(ex):
            raise ValueError("extra_images entries must be relative cache paths, not absolute")

    lines = [
        f"# {spec.title.strip()}",
        f"unit_id: {spec.unit_id.strip()}",
        f"unit_kind: {spec.unit_kind}",
        f"version: {(spec.version or 'v1').strip()}",
    ]
    if spec.connector.strip():
        lines.append(f"connector: {spec.connector.strip()}")
    if spec.file_key.strip():
        lines.append(f"file_key: {spec.file_key.strip()}")
    if spec.node_id.strip():
        lines.append(f"node_id: {spec.node_id.strip()}")
    if spec.page_id.strip():
        lines.append(f"page_id: {spec.page_id.strip()}")
    if spec.parent_unit_id.strip():
        lines.append(f"parent_unit_id: {spec.parent_unit_id.strip()}")
    if spec.image_sha256.strip():
        lines.append(f"image_sha256: {spec.image_sha256.strip()}")
    if spec.image_width > 0 and spec.image_height > 0:
        lines.append(f"image_size: {spec.image_width}x{spec.image_height}")
    if spec.cached_image_rel.strip():
        lines.append(f"cached_image: {spec.cached_image_rel.replace(chr(92), '/').strip()}")
    clean_extra = [e.replace(chr(92), "/").strip() for e in spec.extra_images if e.strip()]
    if clean_extra:
        lines.append(f"extra_images: {', '.join(clean_extra)}")
    clean_kw = normalize_keywords(spec.keywords)
    if clean_kw:
        lines.append(f"keywords: {', '.join(clean_kw)}")

    body = spec.body.replace("\r\n", "\n").strip()
    if body:
        lines.append("")
        lines.append(body)
    return "\n".join(lines) + "\n"


def parse_unit_markdown(text: str, fallback_unit_id: str = "") -> DesignUnitSpec:
    """Parse a deterministic `.unit.md` file into a `DesignUnitSpec`."""
    lines = text.replace("\r\n", "\n").split("\n")
    title = ""
    meta: dict[str, str] = {}
    body_start = len(lines)

    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx < len(lines) and lines[idx].startswith("# "):
        title = lines[idx][2:].strip()
        idx += 1

    while idx < len(lines):
        line = lines[idx]
        if not line.strip():
            body_start = idx + 1
            break
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip()
            idx += 1
        else:
            body_start = idx
            break

    body = "\n".join(lines[body_start:]).strip()
    unit_id = meta.get("unit_id") or fallback_unit_id
    unit_kind = meta.get("unit_kind") or "screen"
    if unit_kind not in VALID_UNIT_KINDS:
        unit_kind = "screen"
    width = 0
    height = 0
    size_str = meta.get("image_size", "")
    if "x" in size_str.lower():
        parts = size_str.lower().split("x", 1)
        try:
            width = int(parts[0].strip())
            height = int(parts[1].strip())
        except ValueError:
            width, height = 0, 0

    extra_raw = meta.get("extra_images", "")
    extra_images = tuple(p.strip() for p in extra_raw.split(",") if p.strip()) if extra_raw else ()
    keywords = normalize_keywords(meta.get("keywords", ""))

    return DesignUnitSpec(
        unit_id=unit_id,
        title=title or unit_id,
        unit_kind=unit_kind,
        version=meta.get("version") or "v1",
        connector=meta.get("connector", ""),
        file_key=meta.get("file_key", ""),
        node_id=meta.get("node_id", ""),
        page_id=meta.get("page_id", ""),
        parent_unit_id=meta.get("parent_unit_id", ""),
        image_sha256=meta.get("image_sha256", ""),
        image_width=width,
        image_height=height,
        cached_image_rel=meta.get("cached_image", ""),
        extra_images=extra_images,
        keywords=keywords,
        body=body,
    )
