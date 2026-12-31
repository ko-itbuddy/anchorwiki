"""Read HTTP URLs and named includes in server-rendered templates."""

from __future__ import annotations

import html
import posixpath
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit
from xml.parsers import expat

from gungye_wiki.adapters.route_map.syntax import Node, named, parse_loosely, text, walk
from gungye_wiki.domain.code_facts import FileFacts, RefFact
from gungye_wiki.domain.code_map import is_test_file
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.route_map import SAME_ORIGIN, Call, Gap, MapConfig, address_segments
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import Servers
from gungye_wiki.ports.route_map import ReadResult

READS: dict[str, tuple[str, ...]] = {}

_HTML_ENDINGS = (".html", ".htm", ".xhtml")
TEMPLATE_ENDINGS = (*_HTML_ENDINGS, ".vm", ".blade.php", ".ftl", ".ftlh", ".jsp", ".twig", ".mustache", ".hbs")
UNREAD_TEMPLATE = "server_template_unread"
_STATIC = frozenset({
    ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".woff", ".woff2", ".ttf", ".eot",
})
_STATIC_ROOTS = ("/css/", "/js/", "/images/", "/img/", "/assets/", "/static/", "/webjars/")
_API = ("/api/", "/graphql/", "/rest/")
_VERBS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_LINK_ATTRS = frozenset({"action", "href", "src", "onclick", "replace", "insert", "include"})
_FRAGMENT_ATTRS = frozenset({"th:replace", "th:insert", "th:include"})
_METHOD_ATTRS = frozenset({"data-th-method", "th:method", "method"})
_CONTEXT_PATHS = ("${pageContext.request.contextPath}", "${request.contextPath}")
_ROUTE_METHODS = frozenset({"get", "post", "put", "patch", "delete", "options"})
_ROUTE_FACADE = "illuminate\\support\\facades\\route"
_HELPERS = frozenset({"route", "url", "path", "asset"})
_CACHE_VERSION = "11"


@dataclass(frozen=True)
class _Link:
    at: int
    target: str
    verb: str = "GET"
    fragment: bool = False
    bad: bool = False


def _first_php_literal(call: Node) -> str | None:
    arguments = call.child_by_field_name("arguments")
    args = named(arguments) if arguments is not None else []
    parts = named(args[0]) if args and args[0].type == "argument" else []
    if len(parts) != 1 or parts[0].type not in {"string", "encapsed_string"} or parts[0].has_error:
        return None
    segments = named(parts[0])
    if any(segment.type not in {"string_content", "escape_sequence"} for segment in segments):
        return None
    return "".join(text(segment) for segment in segments)


def _record_route_alias(declaration: Node, aliases: dict[str, bool]) -> None:
    modifiers = {"function", "const"}
    if any(child.type in modifiers for child in declaration.children):
        return
    clauses = named(declaration)
    prefix = ""
    if (group := next((part for part in clauses if part.type == "namespace_use_group"), None)) is not None:
        namespace = next((part for part in clauses if part.type == "namespace_name"), None)
        if namespace is not None:
            prefix = text(namespace).lower() + "\\"
        clauses = named(group)
    for clause in clauses:
        if clause.type != "namespace_use_clause" or any(child.type in modifiers for child in clause.children):
            continue
        parts = named(clause)
        if not parts or parts[0].type not in {"name", "qualified_name"}:
            continue
        target = prefix + text(parts[0]).lower()
        alias = clause.child_by_field_name("alias")
        name = text(alias).lower() if alias is not None else target.rsplit("\\", 1)[-1]
        aliases[name] = target.lstrip("\\") == _ROUTE_FACADE


def _route_calls(root: Node) -> Iterator[tuple[Node, dict[str, bool]]]:
    aliases: dict[str, bool] = {}
    outer: list[tuple[int, dict[str, bool]]] = []
    for node in walk(root):
        while outer and node.start_byte >= outer[-1][0]:
            _, aliases = outer.pop()
        if node.type == "namespace_definition":
            if (body := node.child_by_field_name("body")) is not None:
                outer.append((body.end_byte, aliases))
            aliases = {}
        elif node.type == "namespace_use_declaration":
            _record_route_alias(node, aliases)
        elif node.type == "scoped_call_expression":
            yield node, aliases


def _route_scope(call: Node, aliases: dict[str, bool]) -> bool:
    scope = call.child_by_field_name("scope")
    if scope is None or scope.type not in {"name", "qualified_name"}:
        # A missing semicolon can move the following route scope into an error node.
        separator = next((child for child in call.children if child.type == "::"), None)
        scope = separator.prev_named_sibling if separator is not None else None
        if scope is None or not scope.is_error:
            return False
    name = text(scope).lower()
    if name.startswith("\\"):
        return name in {"\\route", "\\" + _ROUTE_FACADE}
    if "\\" in name:
        return name == _ROUTE_FACADE
    return aliases.get(name, name == "route")


def _route_names(source: str) -> Iterator[tuple[str, str]]:
    if not source.lstrip().startswith(("<?php", "<?=")):
        source = "<?php " + source
    root = parse_loosely("php", source.encode("utf-8", "surrogateescape"))
    for call, aliases in _route_calls(root):
        name = call.child_by_field_name("name")
        if name is None or name.type != "name" or text(name).lower() not in _ROUTE_METHODS:
            continue
        if not _route_scope(call, aliases) or (path := _first_php_literal(call)) is None:
            continue
        link = call
        while (parent := link.parent) is not None and parent.type == "member_call_expression":
            if parent.child_by_field_name("object") != link:
                break
            method = parent.child_by_field_name("name")
            if method is not None and method.type == "name" and text(method).lower() == "name":
                if (route := _first_php_literal(parent)) is not None:
                    yield route, "/" + path.lstrip("/")
                break
            link = parent


def _spaces(source: str, at: int) -> int:
    while at < len(source) and source[at].isspace():
        at += 1
    return at


def _quoted(source: str, at: int) -> tuple[str, int] | None:
    quote = source[at:at + 1]
    if quote not in ("'", '"'):
        return None
    for end in range(at + 1, len(source)):
        if source[end] == quote:
            return source[at + 1:end], end + 1
        if source[end] in "\r\n":
            break
    return None


def _brace_end(source: str, start: int) -> int:
    at = start
    while at < len(source) and source[at] not in "{}":
        at += 1
    return at


def _placeholders(source: str, thyme: bool = False) -> str:
    parts: list[str] = []
    start = at = 0
    markers = ("${",) if thyme else ("${{", "{{", "${")
    while at < len(source):
        marker = next((m for m in markers if source.startswith(m, at)), "")
        if marker:
            inner = at + len(marker)
            end = _brace_end(source, inner)
            close = "}}" if marker.endswith("{{") else "}"
            if (not thyme or inner != end) and source.startswith(close, end):
                parts.extend((source[start:at], "{}"))
                start = at = end + len(close)
                continue
        if not thyme and source[at] == "$":
            end = at + (2 if source.startswith("$!", at) else 1)
            word = end
            while end < len(source) and is_word(source[end], "_."):
                end += 1
            if end > word:
                parts.extend((source[start:at], "{}"))
                start = at = end
                continue
        at += 1
    parts.append(source[start:])
    return "".join(parts)


def _thyme_target(expression: str) -> str:
    source = expression.split("(", 1)[0].strip()
    if not source.startswith(("'", '"')):
        return _placeholders(source, thyme=True) if source.startswith("/") else source
    literal = _quoted(source, 0)
    if literal is None:
        return ""
    head, at = literal
    parts = [head]
    while (at := _spaces(source, at)) < len(source):
        if source[at] != "+":
            return ""
        at = _spaces(source, at + 1)
        if source.startswith(("${", "*{"), at):
            end = _brace_end(source, at + 2)
            if end == at + 2 or source[end:end + 1] != "}":
                return ""
            parts.append("{}")
            at = end + 1
        elif (literal := _quoted(source, at)) is not None:
            value, at = literal
            parts.append(value)
        else:
            return ""
    return "".join(parts)


def _thyme_link(inner: str, at: int, verb: str, fragment: bool) -> _Link:
    if fragment:
        name, separator, _ = inner.partition("::")
        target = name.strip().strip("\"'") or ("::" if separator else "")
    else:
        target = _thyme_target(inner)
    return _Link(at, target, verb, fragment, not target or target.startswith(("${", "*{", "#{")))


def _thyme(
    raw: str, offset: int, verb: str = "GET", positions: list[int] | None = None,
) -> Iterator[_Link]:
    if positions is None:
        positions = _byte_offsets(raw)
    at = 0
    while at < len(raw):
        if not raw.startswith(("@{", "~{"), at):
            at += 1
            continue
        start = at
        at += 2
        quote = ""
        frames: list[tuple[int, int] | None] = [(start, 0)]
        closed: list[tuple[int, int]] = []
        while frames and at < len(raw):
            ch = raw[at]
            if quote:
                if ch == "\\":
                    at += 2
                    continue
                if ch == quote:
                    quote = ""
            elif ch in "\"'":
                quote = ch
            elif ch in "@~" and raw.startswith("{", at + 1):
                frames.append((at, len(closed)))
                at += 1
            elif ch == "{":
                frames.append(None)
            elif ch == "}":
                frame = frames.pop()
                if frame is not None:
                    opened, descendants = frame
                    # A complete expression owns its nested text. Keep only its span for recovery.
                    del closed[descendants:]
                    if frames:
                        closed.append((opened, at))
                    else:
                        yield _thyme_link(raw[opened + 2:at], offset + _byte_at(positions, opened), verb, raw[opened] == "~")
            at += 1
        for frame in frames:
            if frame is not None:
                opened, _ = frame
                yield _Link(offset + _byte_at(positions, opened), "", verb, raw[opened] == "~", True)
        for opened, end in closed:
            yield _thyme_link(raw[opened + 2:end], offset + _byte_at(positions, opened), verb, raw[opened] == "~")


def _tag_links(file: str, tag: str, attrs: list[tuple[str, str, int]], names: Mapping[str, str]) -> Iterator[_Link]:
    method = next((html.unescape(value).strip().upper() for key, value, _ in attrs if key in _METHOD_ATTRS), "GET")
    jsp = file.endswith(".jsp")
    for key, value, at in attrs:
        key = key.removeprefix("data-") if key.startswith("data-th-") else key
        if key.startswith("th-"):
            key = "th:" + key[3:]
        if key.removeprefix("th:") not in _LINK_ATTRS and not (jsp and tag == "c:url" and key == "value"):
            continue
        verb = method if key.endswith("action") else "GET"
        if key.startswith("th:"):
            raw, positions = _unescape_positions(value)
            if found := list(_thyme(raw, at, verb, positions)):
                yield from found
            elif key in _FRAGMENT_ATTRS:
                target = raw.split("::", 1)[0].strip()
                yield _Link(at, target, fragment=True, bad=not target or "${" in target)
            else:
                yield _Link(at, "", verb, bad=True)
        elif not file.endswith((".html", ".htm")):
            raw = html.unescape(value)
            if jsp and key in {"action", "href", "src", "value"}:
                for prefix in _CONTEXT_PATHS:
                    raw = raw.removeprefix(prefix)
                if raw.startswith("${") or key == "value":
                    yield _Link(at, raw, bad=not raw.startswith("/"))
                    continue
            yield from _plain_link(file, key, raw, at, verb, names)


def _helper(source: str) -> tuple[str, str] | None:
    at = 0
    while at < len(source):
        if not is_word(source[at]):
            at += 1
            continue
        start = at
        while at < len(source) and is_word(source[at]):
            at += 1
        name = source[start:at]
        if name in _HELPERS:
            opening = _spaces(source, at)
            if source.startswith("(", opening) and (literal := _quoted(source, _spaces(source, opening + 1))):
                return name, literal[0]
    return None


def _plain_link(file: str, key: str, raw: str, at: int, verb: str, names: Mapping[str, str]) -> Iterator[_Link]:
    absolute = raw.startswith(("/", "http://", "https://"))
    if "$" in raw or "{{" in raw or "{!!" in raw:
        if helper := _helper(raw):
            name, target = helper
            if name in {"route", "path"}:
                target = names.get(target, "")
            if name != "asset":
                yield _Link(at, target, verb, bad=not target)
        elif not absolute:
            yield _Link(at, "", verb, bad=True)
        else:
            yield _Link(at, _placeholders(raw), verb)
    elif absolute and key in {"href", "src", "action"} and not (file.endswith(".blade.php") and key == "action"):
        yield _Link(at, raw, verb)


def _byte_offsets(source: str) -> list[int] | None:
    if source.isascii():
        return None
    offsets = [0]
    for char in source:
        offsets.append(offsets[-1] + len(char.encode("utf-8", "surrogateescape")))
    return offsets


def _byte_at(offsets: list[int] | None, at: int) -> int:
    return at if offsets is None else offsets[at]


def _unescape_positions(value: str) -> tuple[str, list[int] | None]:
    if "&" not in value:
        return value, None
    source_offsets = _byte_offsets(value)
    head, *references = value.split("&")
    parts = [head]
    positions = [_byte_at(source_offsets, at) for at in range(len(head))]
    at = len(head)
    for reference in references:
        raw = "&" + reference
        decoded = html.unescape(raw)
        # Each chunk has at most one entity, at the start. Its suffix keeps its original offsets.
        suffix = 0
        while suffix < min(len(raw), len(decoded)) and raw[-suffix - 1] == decoded[-suffix - 1]:
            suffix += 1
        positions.extend([_byte_at(source_offsets, at)] * (len(decoded) - suffix))
        positions.extend(_byte_at(source_offsets, index) for index in range(at + len(raw) - suffix, at + len(raw)))
        parts.append(decoded)
        at += len(raw)
    return "".join(parts), positions


def _attributes(tag: Node) -> Iterator[tuple[str, str, int]]:
    for attr in named(tag):
        if attr.type != "attribute":
            continue
        children = named(attr)
        if len(children) != 2 or children[0].type != "attribute_name":
            continue
        key, value = children
        if value.type == "quoted_attribute_value":
            contents = named(value)
            if not contents and not value.has_error:
                yield text(key).lower(), "", value.start_byte + 1
                continue
            if len(contents) != 1:
                continue
            value = contents[0]
        if value.type == "attribute_value":
            yield text(key).lower(), value.text.decode("utf-8", "surrogateescape"), value.start_byte


def _line_tags(source: bytes, start: int, end: int) -> Iterator[tuple[int, bytes]]:
    """Find possible recovery boundaries at the start of lines in a damaged span."""
    at = start
    for row in source[start:end].split(b"\n"):
        body = row.lstrip(b" \t\r")
        if body.startswith(b"<") and body[1:2].isalpha():
            yield at + len(row) - len(body), body
        at += len(row) + 1


def _mask(source: bytearray, start: int, end: int) -> None:
    source[start:end] = b"\n".join(b" " * len(row) for row in source[start:end].split(b"\n"))


def _is_script_start(body: bytes) -> bool:
    return body[:7].lower() == b"<script" and body[7:8] in (b" ", b">", b"\t", b"\r")


def _raw_thyme(source: bytes, start: int, end: int) -> Iterator[_Link]:
    yield from _thyme(source[start:end].decode("utf-8", "surrogateescape"), start)


def _recover_script(source: bytes, raw: Node, masked: bytearray) -> Iterator[_Link]:
    start = raw.start_byte
    for boundary, body in _line_tags(source, start, raw.end_byte):
        yield from _raw_thyme(source, start, boundary)
        if not _is_script_start(body) or (end := body.find(b">")) < 0:
            _mask(masked, raw.prev_named_sibling.start_byte, boundary)
            return
        start = boundary + end + 1
    _mask(masked, raw.prev_named_sibling.start_byte, raw.end_byte)
    yield from _raw_thyme(source, start, raw.end_byte)


def _next_tag(source: bytes, start: int, end: int) -> int | None:
    while (at := source.find(b"<", start, end)) >= 0:
        following = source[at + 1:at + 2]
        if following.isalpha() or following == b"/":
            return at
        start = at + 1
    return None


def _unclosed_quote(attributes: list[Node]) -> tuple[int, int] | None:
    for attr, equals, quote in zip(attributes, attributes[1:], attributes[2:]):
        if attr.type == "attribute_name" and equals.type == "=" and quote.type in {"'", '"'}:
            return attr.start_byte, quote.end_byte
    return None


def _attribute_damage(source: bytes, attributes: list[Node], tag_end: int) -> tuple[int, int] | None:
    for attr in attributes:
        if attr.type != "attribute":
            continue
        # A following tag's opening quote can be consumed as this value's closing quote.
        parts = named(attr)
        if len(parts) != 2 or parts[1].type != "quoted_attribute_value":
            continue
        value = parts[1]
        if value.children[-1].is_missing:
            if (boundary := _next_tag(source, value.start_byte + 1, tag_end)) is not None:
                return attr.start_byte, boundary
            continue
        end = value.end_byte - 1
        boundary = _next_tag(source, value.start_byte + 1, end)
        if boundary is not None and source[boundary:end].rstrip().endswith(b"="):
            return attr.start_byte, boundary
    if unclosed := _unclosed_quote(attributes):
        start, value_start = unclosed
        if (boundary := _next_tag(source, value_start, tag_end)) is not None:
            return start, boundary
    return None


def _damaged_attribute(source: bytes, tag: Node) -> tuple[int, int] | None:
    children = tag.children
    # An ERROR can contain intact start tags before the flat tokens of a damaged one.
    starts = [at for at, (opening, name) in enumerate(zip(children, children[1:]))
              if opening.type == "<" and name.type == "tag_name"]
    for start, stop in zip(starts, [*starts[1:], len(children)]):
        end = children[stop].start_byte if stop < len(children) else tag.end_byte
        if damage := _attribute_damage(source, children[start + 2:stop], end):
            return damage
    return None


def _recover_tags(source: bytes, root: Node) -> Node:
    current = source
    masked: bytearray | None = None
    for _ in range(16):
        if not root.has_error:
            break
        spans: list[tuple[int, int]] = []
        covered = 0
        for node in walk(root):
            if node.start_byte < covered or not (node.is_error or node.has_error):
                continue
            if not (node.is_error or node.type in {"start_tag", "self_closing_tag"}):
                continue
            if damage := _damaged_attribute(current, node):
                start, boundary = damage
                if covered <= start < boundary <= len(current):
                    spans.append(damage)
                    covered = boundary
        if not spans:
            break
        if masked is None:
            masked = bytearray(current)
        for start, boundary in spans:
            masked[start] = ord(">")
            _mask(masked, start + 1, boundary)
        updated = bytes(masked)
        if updated == current:
            break
        current = updated
        root = parse_loosely("html", current)
    return root


def _is_thymeleaf_attribute(name: str) -> bool:
    name = name.lower()
    return name == "xmlns:th" or name.startswith(("th:", "data-th-"))


def _fallback_cdata_spans(source: bytes) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    if b"<![CDATA[" not in source:
        return spans
    at = 0
    while (start := source.find(b"<", at)) >= 0:
        if source.startswith(b"<!--", start):
            end = source.find(b"-->", start + 4)
            if end < 0:
                break
            at = end + 3
        elif source.startswith(b"<![CDATA[", start):
            end = source.find(b"]]>", start + 9)
            if end < 0:
                break
            at = end + 3
            spans.append((start, at))
        else:
            at = start + 1
            if not (source[at:at + 1].isalpha() or source[at:at + 1] in (b"/", b"!", b"?")):
                continue
            while at < len(source) and source[at] not in b"<>":
                if source[at] in b"\"'":
                    end = source.find(source[at:at + 1], at + 1)
                    if end < 0:
                        return spans
                    at = end
                at += 1
    return spans


def _scan_xhtml(source: bytes) -> tuple[bool | None, list[tuple[int, int]]]:
    def scan(data: bytes, offset: int) -> tuple[bool, list[tuple[int, int]]]:
        parser = expat.ParserCreate(encoding="UTF-8")
        parser.UseForeignDTD(True)
        parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
        has_th = False
        textarea_depth = 0
        start = 0
        spans: list[tuple[int, int]] = []

        def start_element(name: str, attrs: dict[str, str]) -> None:
            nonlocal has_th, textarea_depth
            if offset and parser.CurrentByteIndex == 0:
                return
            if not textarea_depth and not has_th:
                has_th = any(map(_is_thymeleaf_attribute, attrs))
            if textarea_depth or name.lower() == "textarea":
                textarea_depth += 1

        def end_element(name: str) -> None:
            nonlocal textarea_depth
            if textarea_depth:
                textarea_depth -= 1

        def start_cdata() -> None:
            nonlocal start
            start = parser.CurrentByteIndex - offset

        def end_cdata() -> None:
            end = parser.CurrentByteIndex + 3 - offset
            if 0 <= start < end <= len(source):
                spans.append((start, end))

        def refuse_entity(*_args: object) -> None:
            raise expat.ExpatError("entity declaration refused")

        parser.StartElementHandler = start_element
        parser.EndElementHandler = end_element
        parser.StartCdataSectionHandler = start_cdata
        parser.EndCdataSectionHandler = end_cdata
        parser.EntityDeclHandler = refuse_entity
        parser.Parse(data, True)
        return has_th, spans

    try:
        return scan(source, 0)
    except expat.ExpatError:
        try:
            return scan(b"<r>" + source + b"</r>", 3)
        except expat.ExpatError:
            return None, _fallback_cdata_spans(source)


def _blank_spans(source: bytes, spans: list[tuple[int, int]]) -> bytes:
    if not spans:
        return source
    masked = bytearray(source)
    for start, end in spans:
        _mask(masked, start, end)
    return bytes(masked)


def _textarea_opening(node: Node) -> Node | None:
    if node.type != "element":
        return None
    opening = node.named_child(0)
    if opening is not None and opening.type == "start_tag":
        tag = opening.named_child(0)
        if tag is not None and tag.type == "tag_name" and text(tag).lower() == "textarea":
            return opening
    return None


def _template_nodes(root: Node) -> Iterator[Node]:
    body_start = body_end = 0
    for node in walk(root):
        if body_start <= node.start_byte < body_end:
            continue
        opening = _textarea_opening(node)
        if opening is not None:
            body_start, body_end = opening.end_byte, node.end_byte
        yield node


def _tag_parts(node: Node) -> Iterator[list[Node]]:
    if node.type in {"start_tag", "self_closing_tag"}:
        yield named(node)
    elif node.is_error:
        children = node.children
        for at, child in enumerate(children):
            if child.type != "<" or at + 1 >= len(children) or children[at + 1].type != "tag_name":
                continue
            end = at + 2
            while end < len(children) and children[end].type == "attribute":
                end += 1
            if end < len(children) and children[end].type == "/>" and not children[end].is_missing:
                yield children[at + 2:end]


def _has_thymeleaf_attributes(root: Node) -> bool:
    for node in _template_nodes(root):
        for attr in (attr for parts in _tag_parts(node) for attr in parts):
            if attr.type != "attribute":
                continue
            key = attr.named_child(0)
            if key is not None and key.type == "attribute_name":
                if _is_thymeleaf_attribute(text(key)):
                    return True
    return False


def _in_non_markup(node: Node | None) -> bool:
    current = node
    while current is not None:
        if current.type in {"attribute", "quoted_attribute_value", "attribute_value", "raw_text"}:
            return True
        # The HTML grammar can parse a textarea body as ordinary markup.
        if _textarea_opening(current) is not None:
            return True
        current = current.parent
    return False


def _find_delimiter(root: Node, source: bytes, token: bytes, start: int, end: int) -> int:
    at = source.find(token, start, end)
    while at >= 0:
        candidate = root.descendant_for_byte_range(at, at + len(token))
        if candidate is None or not _in_non_markup(candidate):
            return at
        start = at + len(token)
        at = source.find(token, start, end)
    return -1


def _prototype_markup(file: str, source: bytes, root: Node, *, xml_thymeleaf: bool | None = None) -> bytes:
    if not file.lower().endswith(_HTML_ENDINGS):
        return source
    opening, closing = b"<!--/*/", b"/*/-->"
    markers = (b"th:", b"data-th-", b"@{", b"~{")
    thymeleaf_document = xml_thymeleaf if file.lower().endswith(".xhtml") else None
    spans: list[tuple[int, int]] = []
    unmasked_until = 0
    for node in _template_nodes(root):
        if node.type != "comment" or node.start_byte < unmasked_until or _in_non_markup(node):
            continue
        start, end = node.start_byte, node.end_byte
        block = source[start:end]
        if not block.startswith(opening) or block != node.text:
            continue
        close = end - len(closing)
        if not block.endswith(closing):
            # An inner HTML comment ends the parser's node before the prototype closes.
            if block.find(b"<!--", len(opening)) < 0:
                continue
            close = _find_delimiter(root, source, closing, end, len(source))
            if close < 0:
                continue
            end = close + len(closing)
        if _find_delimiter(root, source, opening, start + len(opening), close) >= 0:
            continue
        body = source[start + len(opening):close].lower()
        has_markers = any(marker in body for marker in markers)
        if not has_markers and thymeleaf_document is None:
            thymeleaf_document = _has_thymeleaf_attributes(root)
        if has_markers or thymeleaf_document:
            spans.extend(((start, start + len(opening)), (close, end)))
            unmasked_until = end
    return _blank_spans(source, spans)


def _markup_links(file: str, source: bytes, names: Mapping[str, str]) -> Iterator[_Link]:
    xml_thymeleaf = None
    if file.lower().endswith(".xhtml"):
        xml_thymeleaf, spans = _scan_xhtml(source)
        source = _blank_spans(source, spans)
    root = parse_loosely("html", source)
    markup = _prototype_markup(file, source, root, xml_thymeleaf=xml_thymeleaf)
    if markup is not source:
        source = markup
        root = parse_loosely("html", source)
    recovered: list[_Link] = []
    if root.has_error:
        masked = None
        for node in walk(root):
            if node.type == "raw_text" and node.parent.is_error and node.prev_named_sibling is not None:
                opening = node.prev_named_sibling
                tag = next((part for part in named(opening) if part.type == "tag_name"), None)
                if tag is not None and text(tag).lower() == "script":
                    if masked is None:
                        masked = bytearray(source)
                    recovered.extend(_tag_links(file, "script", list(_attributes(opening)), names))
                    recovered.extend(_recover_script(source, node, masked))
        if masked is not None:
            source = bytes(masked)
            root = parse_loosely("html", source)
        if root.has_error:
            root = _recover_tags(source, root)
    yield from recovered
    for node in walk(root):
        if node.type in {"start_tag", "self_closing_tag"}:
            tag = next((part for part in named(node) if part.type == "tag_name"), None)
            if tag is not None:
                yield from _tag_links(file, text(tag).lower(), list(_attributes(node)), names)
        elif node.type == "raw_text" and node.parent.type == "script_element":
            yield from _raw_thyme(source, node.start_byte, node.end_byte)


def _include_argument(source: str, at: int) -> int | None:
    for marker in ("@include", "#parse", "#include"):
        if source.startswith(marker, at):
            after = _spaces(source, at + len(marker))
            return _spaces(source, after + 1) if source.startswith("(", after) else None
    if source.startswith("<#include", at):
        return _spaces(source, at + len("<#include"))
    if source.startswith("{%", at):
        after = _spaces(source, at + 2)
        if source.startswith("include", after):
            return _spaces(source, after + len("include"))
    if source.startswith("<%@", at):
        after = _spaces(source, at + 3)
        if source.startswith("include", after) and source[after + 7:after + 8].isspace():
            field = _spaces(source, after + 7)
            if source.startswith("file", field):
                equals = _spaces(source, field + 4)
                if source.startswith("=", equals):
                    return _spaces(source, equals + 1)
    return None


def _directives(source: str) -> Iterator[_Link]:
    offsets = _byte_offsets(source)
    at = 0
    while at < len(source):
        if source.startswith("{{>", at):
            start = end = _spaces(source, at + 3)
            while end < len(source) and is_word(source[end], "_./-"):
                end += 1
            if end > start:
                yield _Link(_byte_at(offsets, at), source[start:end], fragment=True)
                at = end
                continue
        if source[at] in "@#<{" and (argument := _include_argument(source, at)) is not None:
            if (literal := _quoted(source, argument)) is not None:
                target, end = literal
                yield _Link(_byte_at(offsets, at), target, fragment=True)
                at = end
                continue
        at += 1


def _links(file: str, source: str, data: bytes, names: Mapping[str, str]) -> Iterator[_Link]:
    yield from sorted(_markup_links(file, data, names), key=lambda item: item.at)
    yield from _directives(source)


def _newlines(data: bytes) -> list[int]:
    return [at for at, byte in enumerate(data) if byte == 10]


def _request(repo: str, file: str, line: int, item: _Link) -> Call | Gap | None:
    def gap() -> Gap:
        return Gap("call", UNREAD_TEMPLATE, repo, file, line, detail="template URL")

    if item.bad or item.verb not in _VERBS:
        return gap()
    raw = item.target.strip()
    if raw.startswith(("#", "mailto:", "tel:", "data:", "javascript:")):
        return None
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return gap()
    path = parsed.path
    if "$" in path or any(ch in path for ch in "'+\"") or not (
        raw.startswith("/") or parsed.scheme in {"http", "https"} and parsed.netloc
    ):
        return gap()
    lower = path.lower()
    if "{" not in path and not lower.startswith(_API) and (
        lower.startswith(_STATIC_ROOTS) or posixpath.splitext(lower)[1] in _STATIC
    ):
        return None
    base = f"{parsed.scheme}://{parsed.netloc}" if parsed.netloc and parsed.scheme else SAME_ORIGIN
    if parsed.netloc and not parsed.scheme:
        return gap()
    return Call(repo, file, line, item.verb, address_segments(path), base)


def _template(path: str) -> bool:
    return path.lower().endswith(TEMPLATE_ENDINGS) and not is_test_file(path)


def _fragment_target(file: str, target: str, files: Mapping[str, str]) -> str | None:
    if target == "::":
        return file
    if not target or any(ch in target for ch in "${}*#"):
        return None
    name = target.lstrip("/")
    if file.endswith(".blade.php") and not name.endswith(".blade.php"):
        name = name.replace(".", "/") + ".blade.php"
    endings = ("", *TEMPLATE_ENDINGS) if not name.endswith(TEMPLATE_ENDINGS) else ("",)
    for end in endings:
        local = posixpath.normpath(posixpath.join(posixpath.dirname(file), name + end))
        if local in files:
            return local
    suffixes = tuple("/" + name + end for end in endings)
    hits = [path for path in files if path.endswith(suffixes) or any(path == name + end for end in endings)]
    return hits[0] if len(hits) == 1 else None


class ServerTemplateReader:
    name = "server-templates"
    version = _CACHE_VERSION
    side = "call"
    servers: tuple[str, ...] = ()

    def language(self, path: str) -> str | None:
        if _template(path):
            return "server-template"
        if path.lower().endswith(".php") and "routes" in path.lower().split("/")[:-1]:
            return "server-template-config"
        return None

    def count_sites(self, files: dict[str, str]) -> int:
        read = self.read("", files, MapConfig())
        return len({(call.file, call.line) for call in read.calls}) + len(read.gaps)

    def read(self, repo: str, files: dict[str, str], config: MapConfig) -> ReadResult:
        del config
        config_files = sorted(f for f in files if self.language(f) == "server-template-config")
        template_files = sorted(f for f in files if _template(f))
        names: dict[str, str] = {}
        for file in one_by_one(config_files):
            names.update(_route_names(files[file]))
        result = ReadResult()
        for file in one_by_one(template_files):
            text = files[file]
            data = text.encode("utf-8", "surrogateescape")
            newlines = _newlines(data)
            # Distinct expressions on a line can produce identical Gap rows.
            for item in dict.fromkeys(_links(file, text, data, names)):
                line = 1 + bisect_left(newlines, item.at)
                if item.fragment:
                    if item.bad or _fragment_target(file, item.target, files) is None:
                        result.gaps.append(Gap("call", UNREAD_TEMPLATE, repo, file, line, detail="template fragment"))
                elif found := _request(repo, file, line, item):
                    result.request(found)
        result.calls = list(dict.fromkeys(result.calls))
        return result


class ServerTemplateCallReader:
    name = "server-template-fragments"
    version = _CACHE_VERSION
    server = ""

    def __init__(self, servers: Servers | None = None) -> None:
        del servers

    def language(self, path: str) -> str | None:
        return "server-template" if _template(path) else None

    def imports_below(self, files: dict[str, str], folders: tuple[str, ...]) -> list[tuple[str, int, str]]:
        return [(fact.path, ref.line, ref.target[0]) for fact in self.read("", files) for ref in fact.refs
                if ref.target is not None and ref.target[0].startswith(folders)]

    def declared(self, files: dict[str, str]) -> list[FileFacts]:
        return [FileFacts(path, line_count=text.count("\n") + 1) for path, text in sorted(files.items())]

    def read(self, source: str, files: dict[str, str], beside: frozenset[str] = frozenset()) -> list[FileFacts]:
        del source
        facts = []
        for file, text in sorted(files.items()):
            refs = []
            data = text.encode("utf-8", "surrogateescape")
            newlines = _newlines(data)
            if file not in beside:
                for item in _links(file, text, data, {}):
                    if (item.fragment and not item.bad and (target := _fragment_target(file, item.target, files))
                            and target != file):
                        line = 1 + bisect_left(newlines, item.at)
                        refs.append(RefFact("imports", "", (target, ""), line, line, name=target))
            facts.append(FileFacts(file, refs=tuple(dict.fromkeys(refs)), line_count=len(newlines) + 1))
        return facts


def template_unread_counts(gaps: Iterable[Gap]) -> dict[str, int]:
    return dict(Counter(g.repo for g in gaps if g.reason == UNREAD_TEMPLATE))
