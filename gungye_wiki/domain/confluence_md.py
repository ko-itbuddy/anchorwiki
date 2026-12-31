"""Pure Confluence storage-XHTML to Markdown converter and URL parser.

Only imports from `PURE_STDLIB` so it stays valid inside `gungye_wiki/domain/`.
`html.parser` reads the tags, as an XML parser stops at the first fault and the rest of a broken page would be lost;
it knows no entity that a page declares and opens nothing outside.
"""

from __future__ import annotations

import html.entities
from collections import Counter, deque
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlsplit

from gungye_wiki.domain.design_unit import sanitize_unit_slug
from gungye_wiki.domain.jira_md import parse_jira_url
from gungye_wiki.domain.kinds import note
from gungye_wiki.domain.struck import strike
from gungye_wiki.domain.unit_links import UnitLink, host_of, page_at, ticket_at
from gungye_wiki.domain.whole_html import WholeXml

_IMAGES = (".png", ".jpg", ".jpeg", ".webp", ".svg")


def _is_number(text: str) -> bool:
    return text.isascii() and text.isdigit()


def _sign(name: str) -> str | None:
    """What stands between `&` and `;`. A page is XML: a number means the character of that number, not what HTML makes of it."""
    if not name.startswith("#"):
        return html.entities.html5.get(f"{name};")
    digits, base = (name[2:], 16) if name[1:2] in ("x", "X") else (name[1:], 10)
    if not (digits.isascii() and digits.isalnum() and len(digits) <= 7):
        return None
    try:
        code = int(digits, base)
    except ValueError:
        return None
    return chr(code) if 0 < code < 0x110000 and not 0xD800 <= code < 0xE000 else None


def _unescape_entities(text: str) -> str:
    """Each entity once. One that is not known, or has no semicolon, stays as it stands."""
    first, *others = text.split("&")
    out = [first]
    for piece in others:
        name, end, after = piece.partition(";")
        sign = _sign(name) if end else None
        out.append(f"&{piece}" if sign is None else sign + after)
    return "".join(out).replace("\u00a0", " ")


def parse_confluence_url(url_or_id: str) -> dict[str, Any]:
    """Parse a Confluence page URL or numeric page ID into canonical metadata."""
    raw = url_or_id.strip()

    def found(page_id: str, space_key: str, host: str, slug: str) -> dict[str, Any]:
        return {"page_id": page_id, "space_key": space_key, "host": host, "slug": slug}

    if _is_number(raw):
        return found(raw, "", "", f"page-{raw}")
    try:
        address = urlsplit(raw)
    except ValueError:
        address = urlsplit("")
    if address.scheme in ("http", "https") and address.netloc:
        host, parts = address.netloc, address.path.split("/")[1:]
        if parts and parts[0].lower() == "wiki":
            del parts[0]
        if len(parts) > 1 and parts[0].lower() == "spaces" and parts[1]:
            space, below = parts[1], parts[2:]
            if len(below) > 1 and below[0].lower() == "pages" and _is_number(below[1]):
                title = "/".join(below[2:]).strip()
                return found(below[1], space, host, sanitize_unit_slug(f"confluence-{below[1]}" + (f"-{title}" if title else "")))
            if "/".join(below).lower() in ("", "overview", "overview/"):
                return found("", space, host, sanitize_unit_slug(f"confluence-space-{space}"))
        for name, value in parse_qsl(address.query):
            if name.lower() == "pageid" and _is_number(value):
                return found(value, "", host, sanitize_unit_slug(f"confluence-{value}"))
    raise ValueError(f"not a valid Confluence URL or page ID: {url_or_id!r}")


def link_to(address: str, own_site: str = "") -> UnitLink | None:
    """The page or the ticket that an address leads to. None for any other address, and for one that holds a login."""
    if address.startswith("/") and not address.startswith("//"):
        address = f"{own_site}{address}"
    if "@" in address.split("?")[0].split("#")[0]:
        return None
    try:
        ticket = parse_jira_url(address)
        return ticket_at(ticket["ticket_key"], ticket["origin_url"])
    except ValueError:
        pass
    try:
        page = parse_confluence_url(address)
    except ValueError:
        return None
    if not page["page_id"] or not host_of(address):
        return None
    number = page["page_id"]
    return page_at(number, url=address.split("?")[0].split("#")[0] + ("" if page["space_key"] else f"?pageId={number}"))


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


class _Page(WholeXml):
    """The elements of a page. `faults` counts the places that are not well formed: their text is kept."""

    def __init__(self, xhtml: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = _Element("")
        self.open_ones = [self.root]
        self.faults = 0
        self.is_tag = False
        self._read(xhtml.replace("\r\n", "\n"))
        self.faults += len(self.open_ones) > 1

    def _read(self, xhtml: str) -> None:
        """In XML a `<` always begins markup, so each piece from one to the next is read alone: a quote that is never
        closed spoils one tag, not the page. `HTMLParser` ends a CDATA section at `] ]>` too, so it gets none."""
        at, end_of = 0, {"<!--": "-->", "<![CDATA[": "]]>", "<?": "?>"}
        while at < len(xhtml):
            if xhtml[at] != "<":
                at, begin = self._next(xhtml, at), at
                self._say(_unescape_entities(xhtml[begin:at]))
                continue
            opening = next((sign for sign in end_of if xhtml.startswith(sign, at)), "")
            if opening:
                begin = at + len(opening)
                end = xhtml.find(end_of[opening], begin)
                if end >= 0:
                    if opening == "<![CDATA[":
                        self._say(xhtml[begin:end])
                    at = end + len(end_of[opening])
                    continue
                del end_of[opening]  # none is closed from here on: do not look through the page again
            at, begin = self._next(xhtml, at + 1), at
            self._tag(xhtml[begin:at])

    @staticmethod
    def _next(xhtml: str, at: int) -> int:
        found = xhtml.find("<", at)
        return len(xhtml) if found < 0 else found

    def _say(self, text: str) -> None:
        self.open_ones[-1].children.append(text)

    def _tag(self, piece: str) -> None:
        """One tag and the text after it. What is no tag is text."""
        self.is_tag = False
        if piece[1:3].lstrip("/")[:1].isalpha():
            self.reset()
            self.feed(piece.replace("&", "&amp;"))  # entities are read here by the rules of XML, not there by those of HTML
            self.close()
        if not self.is_tag:
            self.faults += 1
            self._say(_unescape_entities(piece))

    def _add(self, name: str, attrs: list[tuple[str, str | None]]) -> _Element | None:
        if not all(sign.isalnum() or sign in ":._-" for sign in name):
            return None  # `<someone@example.org>`
        self.is_tag = True
        self.faults += any(value is None for _, value in attrs)  # XML has no attribute without a value
        element = _Element(name, {key: _unescape_entities(value or "") for key, value in attrs})
        self.open_ones[-1].children.append(element)
        return element

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        element = self._add(tag, attrs)
        if element and tag not in _EMPTY and len(self.open_ones) < _DEEPEST:
            self.open_ones.append(element)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self._add(tag, attrs)

    def handle_endtag(self, tag: str) -> None:
        self.is_tag = True
        if tag in _EMPTY:
            return
        depth = next((at for at in range(len(self.open_ones) - 1, 0, -1) if self.open_ones[at].name == tag), 0)
        self.faults += depth != len(self.open_ones) - 1 or not depth
        if depth:
            del self.open_ones[depth:]

    def handle_data(self, data: str) -> None:
        if self.is_tag:
            self._say(_unescape_entities(data))


def _elements(root: _Element) -> Iterator[_Element]:
    waiting = root.elements()[::-1]
    while waiting:
        element = waiting.pop()
        yield element
        waiting += element.elements()[::-1]


def is_struck(element: _Element) -> bool:
    """By its name or by its style."""
    return element.name in _STRUCK or _struck_by_style(element)


def _struck_by_style(element: _Element) -> bool:
    rules = (rule.partition(":") for rule in element.attrs.get("style", "").lower().split(";"))
    return any(name.strip().startswith("text-decoration") and "line-through" in value for name, _, value in rules)


_HEADINGS = frozenset({"h1", "h2", "h3", "h4", "h5", "h6"})
_STRUCK = frozenset({"del", "s", "strike"})
_LISTS = frozenset({"ul", "ol", "ac:task-list"})
_MACROS = frozenset({"ac:structured-macro", "ac:macro"})
_OWN_LINES = _LISTS | _MACROS | {"table", "pre"}
_PARAGRAPHS = frozenset({"p", "div", "blockquote", "table", "ac:rich-text-body", "ac:layout-cell", "ac:adf-content", "ac:caption"})
_NOT_SHOWN = frozenset({"ac:task-id", "ac:task-uuid", "ac:task-status", "ac:adf-attribute", "ac:adf-fallback", "ac:parameter"})
_PARTS = frozenset({"ac:parameter", "ac:rich-text-body", "ac:plain-text-body", "ac:link-body", "ac:plain-text-link-body"})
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

    def __init__(self, own_site: str = "", broken: bool = False) -> None:
        self.own_site = own_site
        self.broken = broken  # the page is not well formed
        self.links: dict[UnitLink, None] = {}  # what stands in the text now: nothing that is struck through
        self.struck = 0
        self.away: Counter[str] = Counter()
        self.elsewhere: Counter[str] = Counter()

    def all(self, element: _Element, inline: bool = False) -> str:
        return "".join(child if isinstance(child, str) else self.one(child, inline) for child in element.children)

    def leads_to(self, link: UnitLink | None) -> None:
        if link and not self.struck:
            self.links[link] = None

    def line(self, element: _Element) -> str:
        struck = _struck_by_style(element)
        self.struck += struck
        text = " ".join(self.all(element, inline=True).split())
        self.struck -= struck
        return strike(text) if struck else text

    def one(self, element: _Element, inline: bool) -> str:
        name = element.name
        if name in _NOT_SHOWN:
            return ""
        if name in _HEADINGS:
            title = self.line(element)
            return f" {title} " if inline else f"\n\n{'#' * int(name[1])} {title}\n\n"
        if is_struck(element):
            self.struck += 1
            inner = strike(self.all(element, inline))
            self.struck -= 1
            return inner if name in _STRUCK or name == "span" else f"\n{inner}\n\n"
        if name == "tr":
            cells = [self.line(cell) for cell in element.elements() if cell.name in ("td", "th")]
            return (" " + " ".join(cells) + " " if inline else "\n| " + " | ".join(cells) + " |\n") if cells else "\n"
        if name in _LISTS:
            return " " + " ".join(self.line(item) for item in element.elements()) + " " if inline else self.items(element) + "\n\n"
        if name in _MACROS:
            return self.macro(element, inline) + self.astray(element, inline)
        if name in ("a", "ac:link"):
            return self.link(element) + (self.astray(element, inline) if name == "ac:link" else "")
        if name == "ac:adf-extension":
            return self.all(element if element.first("ac:adf-content") else element.first("ac:adf-fallback") or element, inline)
        if name.startswith("ri:"):
            return self.target(element)
        if name == "ac:image":
            address, file, caption = element.first("ri:url"), element.first("ri:attachment"), element.first("ac:caption")
            own = file.attrs.get("ri:filename") if file else ""  # the editor fills in the name of the file, which is no description
            about = [text for key in ("ac:alt", "ac:title") if (text := element.attrs.get(key, "").strip()) and text != own]
            return " ".join(filter(None, [self.target(address) if address else "", self.target(file) if file and file.elements() else "", *dict.fromkeys(about), self.line(caption) if caption else ""]))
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

    def astray(self, element: _Element, inline: bool) -> str:
        """What stands in a macro or a link and is no part of it: the text after one that is never closed."""
        if not self.broken:
            return ""
        return self.all(_Element("", children=[
            child for child in element.children
            if isinstance(child, str) or not (child.name in _PARTS or child.name.startswith("ri:"))
        ]), inline)

    def items(self, element: _Element) -> str:
        out = []
        for item in element.elements():
            mark, body = "- ", item
            if item.name == "ac:task":
                status, body = item.first("ac:task-status"), item.first("ac:task-body") or item
                mark = f"- [{'x' if status and status.text().strip() == 'complete' else ' '}] "
            own = _Element("")
            below: list[_Element] = []
            for child in body.children:
                if isinstance(child, _Element) and child.name in _OWN_LINES and not _is_inline_macro(child):
                    below.append(child)
                else:
                    own.children.append(child)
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
        if (not bodies and kind not in _WITHOUT_TEXT) or (kind == "jira" and "key" not in params):  # without a key it is a list of tickets
            self.elsewhere[kind or "?"] += 1
        if kind == "jira" and "key" in params:
            self.leads_to(ticket_at(params["key"].text()))
        if _is_inline_macro(element):
            return " ".join(shown)
        return "\n\n" + "\n\n".join([*shown, *(self.all(body, inline) for body in bodies)]) + "\n\n"

    def link(self, element: _Element) -> str:
        body = element if element.name == "a" else element.first("ac:link-body", "ac:plain-text-link-body")
        text = self.line(body) if body else ""
        if element.name == "a":
            address = element.attrs.get("href", "").strip()
            self.leads_to(link_to(address, self.own_site))
            return text if not address or address == text or address.startswith("#") else f"[{text}]({address})" if text else address
        target = next((child for child in element.elements() if child.name.startswith("ri:")), None)
        if target is None:
            return text
        name = self.target(target)
        if target.name == "ri:page":
            self.leads_to(page_at(title=target.attrs.get("ri:content-title", ""), space=target.attrs.get("ri:space-key", "")))
        elif target.name == "ri:url":
            self.leads_to(link_to(name, self.own_site))
        if not text or text == name:
            return name
        if target.name == "ri:url":
            return f"[{text}]({name})"
        kind = {"ri:page": "페이지", "ri:blog-post": "페이지", "ri:attachment": "첨부", "ri:space": "공간",
                "ri:shortcut": "바로 가기", "ri:content-entity": "내용 번호"}.get(target.name)
        return f"{text}({kind}: {name})" if kind and name else text

    def target(self, element: _Element) -> str:
        attrs = element.attrs
        if element.name == "ri:user":
            self.away["user"] += 1
            return "@이름 모름"
        if element.name in ("ri:page", "ri:blog-post"):
            space = attrs.get("ri:space-key", "")
            day = attrs.get("ri:posting-day", "")
            return attrs.get("ri:content-title", "") + (f", {day}" if day else "") + (f", 공간 {space}" if space else "")
        if element.name == "ri:shortcut":
            return "@".join(filter(None, (attrs.get("ri:parameter"), attrs.get("ri:key"))))  # as it is typed: [ABC-123@jira]
        if element.name == "ri:attachment" and (page := element.first("ri:page", "ri:blog-post", "ri:content-entity")):  # it is attached there
            return f"{attrs.get('ri:filename', '')}, {self.target(page)}"
        return attrs.get("ri:filename") or attrs.get("ri:value") or attrs.get("ri:space-key") or attrs.get("ri:content-id") or ""

    def left_out(self) -> list[str]:
        told: list[str] = []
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


def _image_names(root: _Element) -> tuple[str, ...]:
    attached, shown = [], []
    for element in _elements(root):
        if element.name == "ri:attachment":
            attached.append(element.attrs.get("ri:filename", "").strip())
        elif element.name == "img":
            shown.append(element.attrs.get("src", "").split("?", 1)[0].rsplit("/", 1)[-1].strip())
    return tuple(dict.fromkeys(name for name in attached + shown if name.lower().endswith(_IMAGES)))


def confluence_storage_to_markdown(
    xhtml: str, left_out: list[str] | None = None, links: list[UnitLink] | None = None, own_site: str = "",
) -> tuple[str, tuple[str, ...]]:
    """Convert Confluence storage XHTML to Markdown and the names of its attached images.

    What the page shows and its storage text does not hold is added to `left_out`, also how many places are not
    well formed, and
    each page and ticket that it links to is added to `links`.
    """
    if not xhtml:
        return "", ()
    page = _Page(xhtml)
    writer = _Writer(own_site, broken=page.faults > 0)
    text = _tidy(writer.all(page.root))
    if left_out is not None:
        left_out.extend(writer.left_out())
        if page.faults:
            left_out.append(f"형식이 깨져 글자만 남긴 곳 {page.faults}개")
    if links is not None:
        links.extend(writer.links)
    return text, _image_names(page.root)
