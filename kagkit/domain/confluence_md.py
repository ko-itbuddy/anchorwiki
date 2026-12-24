"""Pure Confluence storage-XHTML to Markdown converter and URL parser.

Only imports from `PURE_STDLIB` so it stays valid inside `kagkit/domain/`.
"""

from __future__ import annotations

import re
from collections import Counter, deque
from dataclasses import dataclass, field
from typing import Any

from kagkit.domain.design_unit import sanitize_unit_slug
from kagkit.domain.kinds import note
from kagkit.domain.struck import strike

_ATTACHMENT_IMG_RE = re.compile(
    r'<ri:attachment[^>]*ri:filename="([^"]+)"', re.IGNORECASE
)
_HTML_IMG_SRC_RE = re.compile(
    r'<img[^>]*\bsrc=["\']([^"\']+)["\']', re.IGNORECASE
)
# An attribute value holds no `<` in XML: a quote that is never closed ends at the next tag.
_TOKEN_RE = re.compile(
    r"<!--.*?-->|<!\[CDATA\[(?P<cdata>.*?)\]\]>"
    r"|<(?P<close>/?)(?P<name>[A-Za-z][\w:.-]*)(?P<attrs>(?:[^<>\"']|\"[^\"<]*\"|'[^'<]*')*)>",
    re.DOTALL,
)
_ATTR_RE = re.compile(r"([\w:.-]+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)')")
_LINE_THROUGH_RE = re.compile(r"text-decoration[^;]*:[^;]*line-through", re.IGNORECASE)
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


_NAMED_ENTITIES = {
    "nbsp": " ", "lt": "<", "gt": ">", "quot": '"', "apos": "'", "amp": "&",
    "mdash": "\u2014", "ndash": "\u2013", "hellip": "\u2026", "middot": "\u00b7", "bull": "\u2022",
    "lsquo": "\u2018", "rsquo": "\u2019", "ldquo": "\u201c", "rdquo": "\u201d", "laquo": "\u00ab", "raquo": "\u00bb",
    "larr": "\u2190", "uarr": "\u2191", "rarr": "\u2192", "darr": "\u2193", "harr": "\u2194", "rArr": "\u21d2",
    "times": "\u00d7", "divide": "\u00f7", "plusmn": "\u00b1", "le": "\u2264", "ge": "\u2265", "ne": "\u2260", "deg": "\u00b0",
    "copy": "\u00a9", "reg": "\u00ae", "trade": "\u2122", "euro": "\u20ac", "sect": "\u00a7", "para": "\u00b6",
}
_ENTITY_RE = re.compile(r"&(?:#(\d{1,7})|#[xX]([0-9A-Fa-f]{1,6})|([A-Za-z]\w{1,30}));")


def _unescape_entities(text: str) -> str:
    """Each entity once. One that is not known stays as it stands."""

    def one(match: re.Match[str]) -> str:
        if match.group(3):
            return _NAMED_ENTITIES.get(match.group(3), match.group())
        code = int(match.group(1)) if match.group(1) else int(match.group(2), 16)
        return chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else match.group()

    return _ENTITY_RE.sub(one, text).replace("\u00a0", " ")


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


@dataclass
class _Element:
    name: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[_Element | str] = field(default_factory=list)

    def elements(self) -> list[_Element]:
        return [child for child in self.children if isinstance(child, _Element)]

    def first(self, *names: str) -> _Element | None:
        """The nearest element of one of these names, at any depth."""
        waiting = deque(self.elements())
        while waiting:
            element = waiting.popleft()
            if element.name in names:
                return element
            waiting.extend(element.elements())
        return None

    def text(self) -> str:
        return "".join(child if isinstance(child, str) else child.text() for child in self.children)


_EMPTY = frozenset({"br", "hr", "img", "col"})
_DEEPEST = 200  # elements inside each other; what stands deeper keeps its text and loses its form


def _parse(xhtml: str) -> _Element:
    root = _Element("")
    open_ones, at = [root], 0
    for token in _TOKEN_RE.finditer(xhtml):
        if token.start() > at:
            open_ones[-1].children.append(_unescape_entities(xhtml[at:token.start()]))
        at = token.end()
        if token["cdata"] is not None:
            open_ones[-1].children.append(token["cdata"])
        if not token["name"]:
            continue
        name = token["name"].lower()
        if token["close"]:
            for depth in range(len(open_ones) - 1, 0, -1):
                if open_ones[depth].name == name:
                    del open_ones[depth:]
                    break
            continue
        attrs = {key.lower(): _unescape_entities(one or other) for key, one, other in _ATTR_RE.findall(token["attrs"])}
        element = _Element(name, attrs)
        open_ones[-1].children.append(element)
        if name not in _EMPTY and not token["attrs"].rstrip().endswith("/") and len(open_ones) < _DEEPEST:
            open_ones.append(element)
    open_ones[-1].children.append(_unescape_entities(xhtml[at:]))
    return root


_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_STRUCK = frozenset({"del", "s", "strike"})
_LISTS = frozenset({"ul", "ol", "ac:task-list"})
_MACROS = frozenset({"ac:structured-macro", "ac:macro"})
_OWN_LINES = _LISTS | _MACROS | {"table", "pre"}
_PARAGRAPHS = frozenset({"p", "div", "blockquote", "table", "ac:rich-text-body", "ac:layout-cell", "ac:adf-content", "ac:caption"})
_NOT_SHOWN = frozenset({"ac:task-id", "ac:task-uuid", "ac:task-status", "ac:adf-attribute", "ac:adf-fallback", "ac:parameter"})
_CODE_MACROS = frozenset({"code", "noformat"})
_WITHOUT_TEXT = frozenset({"toc", "toc-zone", "anchor", "status", "jira"})
_HOW_IT_LOOKS = frozenset(
    "all allchildren align atlassian-macro-output-type bgcolor bordercolor borderstyle borderwidth class collapse color colour "
    "columnids columns depth exclude firstline frameborder height hidden icon indent language linenumbers "
    "marginheight marginwidth maximumissues maxlevel minlevel "
    "outline panelcolor panelicon paneliconid panelicontext printable reverse scrolling server serverid sort spaces style subtle theme "
    "titlebgcolor titlecolor type width".split()
)


class _Writer:
    """Writes the elements as Markdown. `away` counts what the page shows and its text does not hold."""

    def __init__(self) -> None:
        self.away: Counter[str] = Counter()
        self.elsewhere: Counter[str] = Counter()

    def all(self, element: _Element, inline: bool = False) -> str:
        return "".join(child if isinstance(child, str) else self.one(child, inline) for child in element.children)

    def line(self, element: _Element) -> str:
        text = " ".join(self.all(element, inline=True).split())
        return strike(text) if _LINE_THROUGH_RE.search(element.attrs.get("style", "")) else text

    def one(self, element: _Element, inline: bool) -> str:
        name = element.name
        if name in _NOT_SHOWN:
            return ""
        if name in _HEADINGS:
            title = self.line(element)
            return f" {title} " if inline else f"\n\n{'#' * int(name[1])} {title}\n\n"
        if name in _STRUCK or _LINE_THROUGH_RE.search(element.attrs.get("style", "")):
            inner = strike(self.all(element, inline))
            return inner if name in _STRUCK or name == "span" else f"\n{inner}\n\n"
        if name == "tr":
            cells = [self.line(cell) for cell in element.elements() if cell.name in ("td", "th")]
            return (" " + " ".join(cells) + " " if inline else "\n| " + " | ".join(cells) + " |\n") if cells else "\n"
        if name in _LISTS:
            return " " + " ".join(self.line(item) for item in element.elements()) + " " if inline else self.items(element) + "\n\n"
        if name in _MACROS:
            return self.macro(element, inline)
        if name in ("a", "ac:link"):
            return self.link(element)
        if name == "ac:adf-extension":
            return self.all(element if element.first("ac:adf-content") else element.first("ac:adf-fallback") or element, inline)
        if name.startswith("ri:"):
            return self.target(element)
        if name == "ac:image":
            address = element.first("ri:url")
            caption = element.first("ac:caption")
            return " ".join(filter(None, [self.target(address) if address else "", self.line(caption) if caption else ""]))
        if name == "ac:emoticon":
            return element.attrs.get("ac:emoji-fallback") or f":{element.attrs.get('ac:name', '')}:"
        if name == "time":
            return element.attrs.get("datetime", "") or self.all(element, inline)
        if name == "ac:placeholder":
            self.away["placeholder"] += 1
            return ""
        if name == "br":
            return "\n"
        if name == "hr":
            return "\n\n"
        return f"\n{self.all(element, inline)}\n\n" if name in _PARAGRAPHS else self.all(element, inline)

    def items(self, element: _Element) -> str:
        out = []
        for item in element.elements():
            mark, body = "- ", item
            if item.name == "ac:task":
                status, body = item.first("ac:task-status"), item.first("ac:task-body") or item
                mark = f"- [{'x' if status and status.text().strip() == 'complete' else ' '}] "
            own, below = _Element(""), []
            for child in body.children:
                apart = isinstance(child, _Element) and child.name in _OWN_LINES and not _is_inline_macro(child)
                (below if apart else own.children).append(child)
            if item.name in _LISTS:
                below, own = [item], _Element("")
            lines = [ln for child in below for ln in _tidy(self.one(child, False)).split("\n") if ln]
            text = self.line(own)
            out += [f"{mark}{text}"] if text or not lines else []
            out += [f"  {ln}" for ln in lines]
        return "\n" + "\n".join(out)

    def macro(self, element: _Element, inline: bool) -> str:
        kind = element.attrs.get("ac:name", "").lower()
        params = {
            child.attrs.get("ac:name", "").lower(): child for child in element.elements() if child.name == "ac:parameter"
        }
        shown = [self.line(child) for key, child in params.items() if key not in _HOW_IT_LOOKS]
        if kind in _CODE_MACROS:
            source = element.first("ac:plain-text-body")
            code = source.text().replace("\r\n", "\n").strip("\n") if source else ""
            if inline:
                return " " + " ".join([*shown, f"`{code}`" if code else ""]) + " "
            language = params["language"].text().strip() if "language" in params else ""
            return "\n\n" + "\n".join([*shown, f"```{language}\n{code}\n```"]) + "\n\n"
        if kind in ("toc", "toc-zone", "anchor"):
            shown = []
        bodies = [child for child in element.elements() if child.name in ("ac:rich-text-body", "ac:plain-text-body")]
        if not bodies and kind not in _WITHOUT_TEXT:
            self.elsewhere[kind or "?"] += 1
        if _is_inline_macro(element):
            return " ".join(shown)
        return "\n\n" + "\n\n".join([*shown, *(self.all(body, inline) for body in bodies)]) + "\n\n"

    def link(self, element: _Element) -> str:
        body = element if element.name == "a" else element.first("ac:link-body", "ac:plain-text-link-body")
        text = self.line(body) if body else ""
        if element.name == "a":
            address = element.attrs.get("href", "").strip()
            return text if not address or address == text or address.startswith("#") else f"[{text}]({address})" if text else address
        target = next((child for child in element.elements() if child.name.startswith("ri:")), None)
        if target is None:
            return text
        name = self.target(target)
        if not text or text == name:
            return name
        if target.name == "ri:url":
            return f"[{text}]({name})"
        kind = {"ri:page": "페이지", "ri:blog-post": "페이지", "ri:attachment": "첨부", "ri:space": "공간"}.get(target.name)
        return f"{text}({kind}: {name})" if kind and name else text

    def target(self, element: _Element) -> str:
        attrs = element.attrs
        if element.name == "ri:user":
            self.away["user"] += 1
            return "@이름 모름"
        if element.name in ("ri:page", "ri:blog-post"):
            space = attrs.get("ri:space-key", "")
            return attrs.get("ri:content-title", "") + (f", 공간 {space}" if space else "")
        return attrs.get("ri:filename") or attrs.get("ri:value") or attrs.get("ri:space-key") or ""

    def left_out(self) -> list[str]:
        told = []
        if self.elsewhere:
            told.append(note(f"다른 곳의 내용을 보여 주는 매크로 {self.elsewhere.total()}개", self.elsewhere))
        if self.away["user"]:
            told.append(f"언급한 사람 이름 {self.away['user']}개")
        if self.away["placeholder"]:
            told.append(f"틀의 안내 글 {self.away['placeholder']}개")
        return told


def _is_inline_macro(element: _Element) -> bool:
    return element.name in _MACROS and element.attrs.get("ac:name", "").lower() in ("status", "jira", "anchor")


def _tidy(text: str) -> str:
    """Lines without space at their end, and never two empty ones together."""
    lines: list[str] = []
    for line in (raw.rstrip() for raw in text.split("\n")):
        if line or (lines and lines[-1]):
            lines.append(line)
    return "\n".join(lines).strip()


def _image_names(xhtml: str) -> tuple[str, ...]:
    names = [_unescape_entities(name).strip() for name in _ATTACHMENT_IMG_RE.findall(xhtml)]
    names += [src.split("?", 1)[0].rsplit("/", 1)[-1].strip() for src in _HTML_IMG_SRC_RE.findall(xhtml)]
    return tuple(dict.fromkeys(name for name in names if _IMAGE_EXT_RE.search(name)))


def confluence_storage_to_markdown(xhtml: str, left_out: list[str] | None = None) -> tuple[str, tuple[str, ...]]:
    """Convert Confluence storage XHTML to Markdown and the names of its attached images.

    What the page shows and its storage text does not hold is added to `left_out`.
    """
    if not xhtml:
        return "", ()
    writer = _Writer()
    text = _tidy(writer.all(_parse(xhtml.replace("\r\n", "\n"))))
    if left_out is not None:
        left_out.extend(writer.left_out())
    return text, _image_names(xhtml)
