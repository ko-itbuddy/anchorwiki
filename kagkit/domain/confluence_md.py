"""Pure Confluence storage-XHTML to Markdown converter and URL parser.

Only imports from `PURE_STDLIB` so it stays valid inside `kagkit/domain/`.
"""

from __future__ import annotations

import re
from typing import Any

from kagkit.domain.design_unit import sanitize_unit_slug

_CODE_MACRO_RE = re.compile(
    r'<ac:structured-macro[^>]*ac:name="code"[^>]*>.*?'
    r'(?:<ac:parameter[^>]*ac:name="language"[^>]*>([^<]*)</ac:parameter>.*?)?'
    r'<ac:plain-text-body>\s*<!\[CDATA\[(.*?)\]\]>\s*</ac:plain-text-body>.*?'
    r'</ac:structured-macro>',
    re.IGNORECASE | re.DOTALL,
)
_ATTACHMENT_IMG_RE = re.compile(
    r'<ri:attachment[^>]*ri:filename="([^"]+)"', re.IGNORECASE
)
_HTML_IMG_SRC_RE = re.compile(
    r'<img[^>]*\bsrc=["\']([^"\']+)["\']', re.IGNORECASE
)
_HEADING_RE = re.compile(r"<h([1-6])[^>]*>(.*?)</h\1>", re.IGNORECASE | re.DOTALL)
_LI_RE = re.compile(r"<li[^>]*>(.*?)</li>", re.IGNORECASE | re.DOTALL)
_TR_RE = re.compile(r"<tr[^>]*>(.*?)</tr>", re.IGNORECASE | re.DOTALL)
_CELL_RE = re.compile(r"<t[hd][^>]*>(.*?)</t[hd]>", re.IGNORECASE | re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_NUM_ENT_RE = re.compile(r"&#(\d+);")
_HEX_ENT_RE = re.compile(r"&#x([0-9A-Fa-f]+);")
_CONF_WIKI_RE = re.compile(
    r"^https?://([^/]+)(?:/wiki)?/spaces/([^/]+)/pages/(\d+)(?:/([^?#]*))?",
    re.IGNORECASE,
)
_CONF_SPACE_RE = re.compile(
    r"^https?://([^/]+)(?:/wiki)?/spaces/([^/?#]+)(?:/overview)?/?(?:[?#].*)?$",
    re.IGNORECASE,
)
_CONF_VIEWPAGE_RE = re.compile(
    r"^https?://([^/]+).*?[?&]pageId=(\d+)",
    re.IGNORECASE,
)
_BARE_PAGE_ID_RE = re.compile(r"^\d+$")

_IMAGE_EXT_RE = re.compile(r"\.(?:png|jpe?g|webp|svg)$", re.IGNORECASE)


def _unescape_entities(text: str) -> str:
    out = (
        text.replace("&nbsp;", " ")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
        .replace("&apos;", "'")
        .replace("&amp;", "&")
    )
    out = _NUM_ENT_RE.sub(lambda m: chr(int(m.group(1))), out)
    out = _HEX_ENT_RE.sub(lambda m: chr(int(m.group(1), 16)), out)
    return out


def parse_confluence_url(url_or_id: str) -> dict[str, Any]:
    """Parse a Confluence page URL or numeric page ID into canonical metadata."""
    raw = url_or_id.strip()
    if _BARE_PAGE_ID_RE.match(raw):
        return {
            "page_id": raw,
            "space_key": "",
            "host": "",
            "slug": f"page-{raw}",
        }
    m = _CONF_WIKI_RE.match(raw)
    if m:
        host, space_key, page_id, slug = m.group(1), m.group(2), m.group(3), (m.group(4) or "").strip()
        return {
            "page_id": page_id,
            "space_key": space_key,
            "host": host,
            "slug": sanitize_unit_slug(f"confluence-{page_id}-{slug}" if slug else f"confluence-{page_id}"),
        }
    ms = _CONF_SPACE_RE.match(raw)
    if ms:
        host, space_key = ms.group(1), ms.group(2)
        return {
            "page_id": "",
            "space_key": space_key,
            "host": host,
            "slug": sanitize_unit_slug(f"confluence-space-{space_key}"),
        }
    mv = _CONF_VIEWPAGE_RE.match(raw)
    if mv:
        host, page_id = mv.group(1), mv.group(2)
        return {
            "page_id": page_id,
            "space_key": "",
            "host": host,
            "slug": sanitize_unit_slug(f"confluence-{page_id}"),
        }
    raise ValueError(f"not a valid Confluence URL or page ID: {url_or_id!r}")


def _strip_tags_inline(fragment: str) -> str:
    return " ".join(_unescape_entities(_TAG_RE.sub(" ", fragment)).split()).strip()


def confluence_storage_to_markdown(xhtml: str) -> tuple[str, tuple[str, ...]]:
    """Convert Confluence storage XHTML to clean Markdown + extracted image attachment names."""
    if not xhtml:
        return "", ()

    seen_imgs: set[str] = set()
    img_names: list[str] = []
    for name in _ATTACHMENT_IMG_RE.findall(xhtml):
        clean = name.strip()
        if clean and _IMAGE_EXT_RE.search(clean) and clean not in seen_imgs:
            seen_imgs.add(clean)
            img_names.append(clean)
    for src in _HTML_IMG_SRC_RE.findall(xhtml):
        base = src.split("?", 1)[0].rsplit("/", 1)[-1].strip()
        if base and _IMAGE_EXT_RE.search(base) and base not in seen_imgs:
            seen_imgs.add(base)
            img_names.append(base)

    text = xhtml.replace("\r\n", "\n")

    def _code_repl(match: re.Match[str]) -> str:
        lang = (match.group(1) or "").strip()
        body = match.group(2).rstrip("\n")
        return f"\n\n```{lang}\n{body}\n```\n\n"

    text = _CODE_MACRO_RE.sub(_code_repl, text)

    def _heading_repl(match: re.Match[str]) -> str:
        level = int(match.group(1))
        title = _strip_tags_inline(match.group(2))
        return f"\n\n{'#' * level} {title}\n\n"

    text = _HEADING_RE.sub(_heading_repl, text)

    def _tr_repl(match: re.Match[str]) -> str:
        cells = [_strip_tags_inline(c) for c in _CELL_RE.findall(match.group(1))]
        if not cells:
            return "\n"
        return "\n| " + " | ".join(cells) + " |\n"

    text = _TR_RE.sub(_tr_repl, text)
    text = _LI_RE.sub(lambda m: f"\n- {_strip_tags_inline(m.group(1))}", text)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</p\s*>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(?:div|ul|ol|table|blockquote)\s*>", "\n\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub("", text)
    text = _unescape_entities(text)

    # Collapse excessive blank lines while trimming each line cleanly.
    lines = [ln.rstrip() for ln in text.split("\n")]
    out_lines: list[str] = []
    blank_count = 0
    for ln in lines:
        if not ln.strip():
            blank_count += 1
            if blank_count <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_count = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip(), tuple(img_names)
