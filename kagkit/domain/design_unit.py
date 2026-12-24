"""Pure domain helpers for Figma/UI design units and image header inspection.

No I/O and no third-party dependencies. Image header parsing uses built-in
`int.from_bytes` so this module stays inside `PURE_STDLIB`.
"""

from __future__ import annotations

import math
import re
import urllib.parse
from dataclasses import dataclass
from typing import Any

from kagkit.domain.markdown import outline_of
from kagkit.domain.source_date import moment_of
from kagkit.domain.unit_links import UnitLink, header_line, of_header
from kagkit.domain.whole_html import WholeHtml

MAX_UNIT_DIMENSION_PX = 4096
MAX_UNIT_IMAGE_BYTES = 10 * 1024 * 1024
VALID_UNIT_KINDS: frozenset[str] = frozenset({"screen", "component", "section", "page", "ticket"})
EXTERNAL_CONNECTORS: frozenset[str] = frozenset({"figma", "confluence", "jira"})
_URL_CREDS_RE = re.compile(r"https?://[^/\s:@]+:[^/\s@]+@", re.IGNORECASE)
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

_SIMPLE_NODE_DASH_RE = re.compile(r"^\d+-\d+$")
_NON_SLUG_RE = re.compile(r"[^A-Za-z0-9._-]+")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:[\\/]")
_PNG_SIG = b"\x89PNG\r\n\x1a\n"
_JPEG_SOF_MARKERS: frozenset[int] = frozenset(
    {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}
)


def sanitize_unit_slug(raw: str) -> str:
    """Convert an arbitrary unit/node/source identifier into a collision-safe NTFS-safe slug."""
    import hashlib

    orig = raw.strip()
    if not orig:
        raise ValueError(f"empty slug from {raw!r}")
    has_non_ascii = any(ord(ch) > 127 for ch in orig)
    cleaned = orig.replace(":", "-").replace("/", "-").replace("\\", "-")
    cleaned = _NON_SLUG_RE.sub("-", cleaned)
    cleaned = re.sub(r"-{2,}", "-", cleaned).strip(".-_")
    if has_non_ascii:
        digest = hashlib.sha256(orig.encode("utf-8")).hexdigest()[:8]
        cleaned = f"{cleaned}-{digest}" if cleaned else f"u-{digest}"
    if not cleaned:
        raise ValueError(f"empty slug from {raw!r}")
    base = cleaned.split(".", 1)[0].upper()
    if base in _WIN_RESERVED_NAMES:
        raise ValueError(f"reserved filename slug not allowed: {raw!r}")
    return cleaned


def _address(url: str) -> urllib.parse.SplitResult | None:
    """The parts of a web address; None for what is none."""
    if any(c in url for c in "\t\r\n"):  # `urlsplit` would take them out without a word
        return None
    try:
        found = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    return found if found.scheme in ("http", "https") else None


def _figma_parts(url: str) -> tuple[str, str]:
    """(file key, query) of `https://www.figma.com/design/<key>/...`."""
    found = _address(url.strip())
    if found and found.netloc.lower() in ("figma.com", "www.figma.com"):
        parts = found.path.split("/")
        if len(parts) > 2 and parts[1].lower() in ("design", "file", "board", "proto") and parts[2].isascii() and parts[2].isalnum():
            return parts[2], found.query
    raise ValueError(f"not a valid Figma URL: {url!r}")


def parse_figma_url(url: str) -> dict[str, Any]:
    """Parse a Figma URL into file key and canonical node ID metadata."""
    file_key, query = _figma_parts(url)
    fields = urllib.parse.parse_qsl(query)
    raw_node_id = next((value.strip() for key, value in fields if key.lower() == "node-id"), "")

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


class _SvgFound(Exception):
    pass


class _FirstSvg(WholeHtml):
    """Stops at the first `<svg>` tag. A comment or an entity of a document type that looks like one is none."""

    attributes: dict[str, str]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.rpartition(":")[2] == "svg":
            self.attributes = {name: (value or "").strip() for name, value in attrs}
            raise _SvgFound


def _svg_attributes(text: str) -> dict[str, str]:
    reader = _FirstSvg()
    try:
        reader.feed(text)  # no `close`: a tag that never ends is none
    except _SvgFound:
        return reader.attributes
    raise ValueError("corrupt or unrecognized SVG (missing <svg> tag)")


def _pixels(length: str) -> int:
    """A length in pixels, 0 for another unit or none."""
    number = length.lower().removesuffix("px").rstrip()
    whole, point, rest = number.partition(".")
    if not (number.isascii() and whole.isdigit() and (rest.isdigit() or not point)):
        return 0
    return math.ceil(float(number))


def _parse_svg_size(data: bytes) -> tuple[int, int]:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValueError("SVG is not valid UTF-8") from exc
    attrs = _svg_attributes(text)

    width, height = _pixels(attrs.get("width", "")), _pixels(attrs.get("height", ""))
    if width > 0 and height > 0:
        return width, height

    if "viewbox" in attrs:
        parts = attrs["viewbox"].replace(",", " ").split()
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
    changed_at: str = ""  # the service's date of this version of the page or file
    connector: str = ""
    reader: str = ""  # the number of the way in which the connector turned the answer into this text
    origin_url: str = ""
    file_key: str = ""
    node_id: str = ""
    page_id: str = ""
    ticket_key: str = ""
    ticket_status: str = ""
    ticket_state: str = ""  # the category of the status: new, indeterminate or done
    space_key: str = ""  # of a page
    links: tuple[UnitLink, ...] = ()
    parent_unit_id: str = ""
    image_sha256: str = ""
    image_width: int = 0
    image_height: int = 0
    cached_image_rel: str = ""
    extra_images: tuple[str, ...] = ()
    keywords: tuple[str, ...] = ()
    parts: tuple[tuple[str, str], ...] = ()  # node of each component that it shows, and of the set it belongs to or ""
    body: str = ""


def resolve_and_validate_origin_url(
    connector: str,
    origin_url: str,
    *,
    file_key: str = "",
    node_id: str = "",
    page_id: str = "",
    ticket_key: str = "",
) -> str:
    """Validate (or canonically derive for Figma) the mandatory source `origin_url` and object identity."""
    conn = (connector or "").strip().lower()
    url = (origin_url or "").strip()
    if url and _URL_CREDS_RE.search(url):
        raise ValueError("origin_url must not contain embedded credentials")

    if conn == "figma":
        if not url and file_key.strip() and node_id.strip():
            url = f"https://www.figma.com/design/{file_key.strip()}/unit?node-id={sanitize_unit_slug(node_id.strip())}"
        if not url.startswith(("https://", "http://")):
            raise ValueError("figma units require a valid http(s) origin_url with node-id")
        if "figma.com/" not in url.lower() or "node-id=" not in url.lower():
            raise ValueError("figma origin_url must include figma.com/ and node-id= for unit-level provenance")
        parsed = parse_figma_url(url)
        if file_key.strip() and parsed["file_key"] != file_key.strip():
            raise ValueError(
                f"figma origin_url file_key {parsed['file_key']!r} does not match {file_key.strip()!r}"
            )
        if node_id.strip():
            want_nid = node_id.strip().replace("-", ":") if (node_id.strip().count("-") == 1 and ":" not in node_id.strip()) else node_id.strip()
            got_nid = str(parsed["node_id"]).replace("-", ":") if (str(parsed["node_id"]).count("-") == 1 and ":" not in str(parsed["node_id"])) else str(parsed["node_id"])
            if got_nid != want_nid:
                raise ValueError(
                    f"figma origin_url node_id {parsed['node_id']!r} does not match {node_id.strip()!r}"
                )
        return url

    if conn == "confluence":
        if not url.startswith(("https://", "http://")):
            raise ValueError("confluence units require a valid http(s) origin_url")
        if page_id.strip():
            if not _names_page(url, page_id.strip()):
                raise ValueError(f"confluence origin_url does not match page_id {page_id.strip()!r}")
        return url

    if conn == "jira":
        if not url.startswith(("https://", "http://")):
            raise ValueError("jira units require a valid http(s) origin_url (/browse/KEY)")
        url_key = _browsed_key(url)
        if not url_key:
            raise ValueError("jira origin_url must be a /browse/<TICKET-KEY> URL")
        if ticket_key.strip() and url_key != ticket_key.strip().upper():
            raise ValueError(
                f"jira origin_url key {url_key!r} does not match ticket_key {ticket_key.strip().upper()!r}"
            )
        return url

    if url and not url.startswith(("https://", "http://")):
        raise ValueError(f"origin_url must start with http:// or https://: {url!r}")
    return url


def _names_page(url: str, page_id: str) -> bool:
    """Whether a Confluence address leads to this page: `/pages/<id>` or `pageId=<id>`."""
    found = _address(url)
    if not found:
        return False
    path = found.path.split("/")
    return ("pages", page_id) in zip(path, path[1:]) or any(
        page_id in urllib.parse.parse_qs(part).get("pageId", ()) for part in (found.query, found.fragment))


def _browsed_key(url: str) -> str:
    """The ticket key behind `/browse/`, in capitals; "" without one."""
    found = _address(url)
    path = found.path.split("/") if found else []
    for before, key in zip(path, path[1:]):
        project, dash, number = key.rpartition("-")
        if (before == "browse" and key.isascii() and dash and number.isdigit()
                and project[:1].isalpha() and project.replace("_", "a").isalnum()):
            return key.upper()
    return ""


def _extract_h2_headings(md_text: str) -> set[str]:
    """The titles of the second level; what stands in code is none."""
    return {h.title for h in outline_of(md_text).headings.values() if h.level == 2}


def ensure_structured_unit_body(
    connector: str,
    body: str,
    *,
    cfg: dict[str, Any] | None = None,
    origin_url: str = "",
    extra_meta: dict[str, str] | None = None,
) -> str:
    """Wrap or append missing configured template sections outside fenced code blocks."""
    clean_body = (body or "").replace("\r\n", "\n").strip()
    conn = (connector or "").strip().lower()
    if conn not in EXTERNAL_CONNECTORS:
        return clean_body

    convs = (cfg or {}).get("conventions") or {}
    if conn == "figma":
        sections = list((convs.get("figma") or {}).get("required_sections") or ["요약", "구성 및 문구", "상태 및 동작"])
    elif conn == "confluence":
        sections = list((convs.get("confluence") or {}).get("template_sections") or ["개요", "결정 및 규칙", "연관 코드·화면"])
    else:
        sections = list((convs.get("jira") or {}).get("template_sections") or ["배경 및 목적", "요구사항 및 완료 조건", "연관 코드·문서·화면"])

    meta = extra_meta or {}
    existing_h2 = _extract_h2_headings(clean_body)
    if existing_h2:
        missing = [sec for sec in sections if sec not in existing_h2]
        if not missing:
            return clean_body
        parts = [clean_body, ""]
        for sec in missing:
            parts.append(f"## {sec}")
            if sec == sections[-1]:
                refs: list[str] = []
                if origin_url:
                    refs.append(f"- 원본 링크: {origin_url}")
                for k, v in meta.items():
                    if v:
                        refs.append(f"- {k}: {v}")
                parts.append("\n".join(refs) if refs else "- 미확인")
            else:
                parts.append("- 미확인")
            parts.append("")
        return "\n".join(parts).strip()

    out: list[str] = []
    for idx, sec in enumerate(sections):
        out.append(f"## {sec}")
        if idx == 0:
            out.append(clean_body or "미확인")
        elif idx == len(sections) - 1:
            refs = []
            if origin_url:
                refs.append(f"- 원본 링크: {origin_url}")
            for k, v in meta.items():
                if v:
                    refs.append(f"- {k}: {v}")
            out.append("\n".join(refs) if refs else "- 미확인")
        else:
            out.append("- 미확인")
        out.append("")
    return "\n".join(out).strip()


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


def _is_unsafe_rel_path(path: str) -> bool:
    if path.startswith(("/", "\\")) or bool(_DRIVE_PREFIX_RE.match(path)):
        return True
    parts = path.replace("\\", "/").split("/")
    return ".." in parts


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
    if spec.cached_image_rel and _is_unsafe_rel_path(spec.cached_image_rel):
        raise ValueError("cached_image_rel must be a safe relative cache path without '..'")
    for ex in spec.extra_images:
        if ex and _is_unsafe_rel_path(ex):
            raise ValueError("extra_images entries must be safe relative cache paths without '..'")

    norm_origin = resolve_and_validate_origin_url(
        spec.connector,
        spec.origin_url,
        file_key=spec.file_key,
        node_id=spec.node_id,
        page_id=spec.page_id,
        ticket_key=spec.ticket_key,
    )

    lines = [
        f"# {spec.title.strip()}",
        f"unit_id: {spec.unit_id.strip()}",
        f"unit_kind: {spec.unit_kind}",
        f"version: {(spec.version or 'v1').strip()}",
    ]
    if changed_at := moment_of(spec.changed_at):
        lines.append(f"changed_at: {changed_at}")
    if spec.connector.strip():
        lines.append(f"connector: {spec.connector.strip()}")
    if spec.reader.strip():
        lines.append(f"reader: {spec.reader.strip()}")
    if norm_origin:
        lines.append(f"origin_url: {norm_origin}")
    if spec.file_key.strip():
        lines.append(f"file_key: {spec.file_key.strip()}")
    if spec.node_id.strip():
        lines.append(f"node_id: {spec.node_id.strip()}")
    if spec.page_id.strip():
        lines.append(f"page_id: {spec.page_id.strip()}")
    if spec.space_key.strip():
        lines.append(f"space_key: {spec.space_key.strip()}")
    if spec.ticket_key.strip():
        lines.append(f"ticket_key: {spec.ticket_key.strip()}")
    if spec.ticket_status.strip():
        lines.append(f"ticket_status: {spec.ticket_status.strip()}")
    if spec.ticket_state.strip():
        lines.append(f"ticket_state: {spec.ticket_state.strip()}")
    lines += [header_line(n, link) for n, link in enumerate(spec.links, 1)]
    if spec.parent_unit_id.strip():
        lines.append(f"parent_unit_id: {spec.parent_unit_id.strip()}")
    if spec.parts:
        lines.append(f"parts: {', '.join(f'{part} in {group}' if group else part for part, group in spec.parts)}")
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
        changed_at=moment_of(meta.get("changed_at")),
        connector=meta.get("connector", ""),
        reader=meta.get("reader", ""),
        origin_url=meta.get("origin_url", ""),
        file_key=meta.get("file_key", ""),
        node_id=meta.get("node_id", ""),
        page_id=meta.get("page_id", ""),
        space_key=meta.get("space_key", ""),
        ticket_key=meta.get("ticket_key", ""),
        ticket_status=meta.get("ticket_status", ""),
        ticket_state=meta.get("ticket_state", ""),
        links=tuple(link for name, value in meta.items() if name.startswith("link_") and (link := of_header(value))),
        parent_unit_id=meta.get("parent_unit_id", ""),
        image_sha256=meta.get("image_sha256", ""),
        image_width=width,
        image_height=height,
        cached_image_rel=meta.get("cached_image", ""),
        extra_images=extra_images,
        keywords=keywords,
        parts=tuple((part.strip(), group.strip()) for part, _, group in (p.partition(" in ") for p in meta.get("parts", "").split(",")) if part.strip()),
        body=body,
    )
