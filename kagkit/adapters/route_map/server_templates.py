"""Read HTTP URLs and named includes in server-rendered templates."""

from __future__ import annotations

import html
import posixpath
import re
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

from kagkit.domain.code_facts import FileFacts, RefFact
from kagkit.domain.code_map import is_test_file
from kagkit.domain.route_map import SAME_ORIGIN, Call, Gap, MapConfig, address_segments
from kagkit.ports.lsp import Servers
from kagkit.ports.route_map import ReadResult

TEMPLATE_ENDINGS = (".html", ".htm", ".vm", ".blade.php", ".ftl", ".ftlh", ".jsp", ".twig", ".mustache", ".hbs")
UNREAD_TEMPLATE = "server_template_unread"
_STATIC = frozenset({
    ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico",
    ".woff", ".woff2", ".ttf", ".eot",
})
_STATIC_ROOTS = ("/css/", "/js/", "/images/", "/img/", "/assets/", "/static/", "/webjars/")
_API = ("/api/", "/graphql/", "/rest/")
_VERBS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"})
_TAG_NAME = re.compile(r"</?([a-z][\w:-]*)(?=[\s/>])", re.I)
_SPACE = re.compile(r"\s*")
_ATTR = re.compile(r"""([^\s<>=/"']+)(?:\s*=\s*("[^"]*"|'[^']*'|"[^"<\r\n]*|'[^'<\r\n]*|[^\s<>]+))?""")
_SCRIPT_CLOSE = re.compile(r"</script(?=[\s>])", re.I)
_LINK_ATTRS = frozenset({"action", "href", "src", "onclick", "replace", "insert", "include"})
_FRAGMENT_ATTRS = frozenset({"th:replace", "th:insert", "th:include"})
_METHOD_ATTRS = frozenset({"data-th-method", "th:method", "method"})
_CONTEXT_PATHS = ("${pageContext.request.contextPath}", "${request.contextPath}")
_LITERAL = r'''"([^"\r\n]*)"|'([^'\r\n]*)\x27'''
_QUOTED_INCLUDE = re.compile(
    r"(?:@include\s*\(|\{%\s*include|<#include|#(?:parse|include)\s*\(|<%@\s*include\s+file\s*=)"
    rf"\s*(?:{_LITERAL})"
)
_PARTIAL_INCLUDE = re.compile(r"\{\{>\s*([\w./-]+)")
_HELPER = re.compile(rf"\b(route|url|path|asset)\s*\(\s*(?:{_LITERAL})")
_ROUTE_TOKENS = re.compile(r"""'(?:[^'\\]|\\[\s\S])*'|"(?:[^"\\]|\\[\s\S])*"|(;|\bRoute::)""", re.I)
_ROUTE = re.compile(rf"(get|post|put|patch|delete|options)\s*\(\s*(?:{_LITERAL})", re.I)
_ROUTE_NAME = re.compile(rf"->name\(\s*(?:{_LITERAL})", re.I)


@dataclass(frozen=True)
class _Link:
    at: int
    target: str
    verb: str = "GET"
    fragment: bool = False
    bad: bool = False


def _route_names(source: str) -> Iterator[tuple[str, str]]:
    start = None
    for boundary in _ROUTE_TOKENS.finditer(source):
        if boundary[1] is None:
            continue
        if start is not None:
            yield from _route_name(source, start, boundary.start())
        start = boundary.end() if boundary[0] != ";" else None
    if start is not None:
        yield from _route_name(source, start, len(source))


def _route_name(source: str, start: int, end: int) -> Iterator[tuple[str, str]]:
    if (route := _ROUTE.match(source, start, end)) and (name := _ROUTE_NAME.search(source, route.end(), end)):
        yield name[1] or name[2] or "", "/" + (route[2] or route[3] or "").lstrip("/")


_APPEND = re.compile(r"""\s*\+\s*(?:\$\{[^{}]+\}|\*\{[^{}]+\}|(['"])(.*?)\1)""")
_TRAILING_SPACE = re.compile(r"\s*\Z")


def _thyme_target(expression: str) -> str:
    source = expression.split("(", 1)[0].strip()
    if not source.startswith(("'", '"')):
        return re.sub(r"\$\{[^{}]+\}", "{}", source) if source.startswith("/") else source
    end = source.find(source[0], 1)
    if end < 0:
        return ""
    parts = [source[1:end]]
    at = end + 1
    while not _TRAILING_SPACE.match(source, at):
        match = _APPEND.match(source, at)
        if match is None:
            return ""
        parts.append(match[2] if match[1] else "{}")
        at = match.end()
    return "".join(parts)


def _thyme_link(inner: str, at: int, verb: str, fragment: bool) -> _Link:
    if fragment:
        name, separator, _ = inner.partition("::")
        target = name.strip().strip("\"'") or ("::" if separator else "")
    else:
        target = _thyme_target(inner)
    return _Link(at, target, verb, fragment, not target or target.startswith(("${", "*{", "#{")))


_THYME_START = re.compile(r"[@~]\{")


def _thyme(raw: str, offset: int, verb: str = "GET") -> Iterator[_Link]:
    at = 0
    while match := _THYME_START.search(raw, at):
        start = match.start()
        at = match.end()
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
                        yield _thyme_link(raw[opened + 2:at], offset + opened, verb, raw[opened] == "~")
            at += 1
        for frame in frames:
            if frame is not None:
                opened, _ = frame
                yield _Link(offset + opened, "", verb, raw[opened] == "~", True)
        for opened, end in closed:
            yield _thyme_link(raw[opened + 2:end], offset + opened, verb, raw[opened] == "~")


def _tag_attrs(source: str, at: int) -> tuple[list[tuple[str, str, int]], int]:
    attrs = []
    while at < len(source):
        if space := _SPACE.match(source, at):
            at = space.end()
        if at == len(source) or source[at] in "<>":
            break
        match = _ATTR.match(source, at)
        if match is None:
            at += 1
            continue
        key, value = match.groups()
        at = match.end()
        if value is None:
            continue
        offset = match.start(2)
        if value.startswith(("\"", "'")):
            value = value[1:-1] if len(value) > 1 and value[-1] == value[0] else value[1:]
            offset += 1
        attrs.append((key.lower(), value, offset))
    return attrs, at + 1 if source[at:at + 1] == ">" else at


def _tag_links(file: str, tag: str, attrs: list[tuple[str, str, int]], names: Mapping[str, str]) -> Iterator[_Link]:
    method = next((html.unescape(value).strip().upper() for key, value, _ in attrs if key in _METHOD_ATTRS), "GET")
    jsp = file.endswith(".jsp")
    for key, value, at in attrs:
        key = key.removeprefix("data-") if key.startswith("data-th-") else key
        if key.startswith("th-"):
            key = "th:" + key[3:]
        if key.removeprefix("th:") not in _LINK_ATTRS and not (jsp and tag == "c:url" and key == "value"):
            continue
        raw = html.unescape(value)
        verb = method if key.endswith("action") else "GET"
        if key.startswith("th:"):
            if found := list(_thyme(raw, at, verb)):
                yield from found
            elif key in _FRAGMENT_ATTRS:
                target = raw.split("::", 1)[0].strip()
                yield _Link(at, target, fragment=True, bad=not target or "${" in target)
            else:
                yield _Link(at, "", verb, bad=True)
        elif not file.endswith((".html", ".htm")):
            if jsp and key in {"action", "href", "src", "value"}:
                for prefix in _CONTEXT_PATHS:
                    raw = raw.removeprefix(prefix)
                if raw.startswith("${") or key == "value":
                    yield _Link(at, raw, bad=not raw.startswith("/"))
                    continue
            yield from _plain_link(file, key, raw, at, verb, names)


def _plain_link(file: str, key: str, raw: str, at: int, verb: str, names: Mapping[str, str]) -> Iterator[_Link]:
    absolute = raw.startswith(("/", "http://", "https://"))
    if "$" in raw or "{{" in raw or "{!!" in raw:
        if helper := _HELPER.search(raw):
            name, target = helper[1], helper[2] or helper[3] or ""
            if name in {"route", "path"}:
                target = names.get(target, "")
            if name != "asset":
                yield _Link(at, target, verb, bad=not target)
        elif not absolute:
            yield _Link(at, "", verb, bad=True)
        else:
            target = re.sub(r"\$?\{\{[^{}]*\}\}|\$\{[^{}]*\}|\$!?[\w.]+", "{}", raw)
            yield _Link(at, target, verb)
    elif absolute and key in {"href", "src", "action"} and not (file.endswith(".blade.php") and key == "action"):
        yield _Link(at, raw, verb)


def _markup_links(file: str, source: str, names: Mapping[str, str]) -> Iterator[_Link]:
    at, body, script = 0, 0, False
    script_close_possible = True
    while (start := source.find("<", at)) >= 0:
        tag = _TAG_NAME.match(source, start)
        if tag is None:
            # Keep script text before non-tag uses of '<', such as a comparison.
            at = start + 1
            continue
        if script:
            yield from _thyme(source[body:start], body)
        attrs, at = _tag_attrs(source, tag.end())
        tag_name = tag[1].lower()
        yield from _tag_links(file, tag_name, attrs, names)
        script = tag_name == "script" and source[start + 1] != "/"
        body = at
        if script and script_close_possible:
            closing = _SCRIPT_CLOSE.search(source, body)
            if closing is None:
                script_close_possible = False
            else:
                yield from _thyme(source[body:closing.start()], body)
                end = source.find(">", closing.end())
                at = end + 1 if end >= 0 else len(source)
                script = False
    if script:
        yield from _thyme(source[body:], body)


def _links(file: str, source: str, names: Mapping[str, str]) -> Iterator[_Link]:
    yield from _markup_links(file, source, names)
    for directive in _QUOTED_INCLUDE.finditer(source):
        yield _Link(directive.start(), directive[1] or directive[2] or "", fragment=True)
    for partial in _PARTIAL_INCLUDE.finditer(source):
        yield _Link(partial.start(), partial[1], fragment=True)


def _newlines(text: str) -> list[int]:
    return [match.start() for match in re.finditer("\n", text)]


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
    version = "4"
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
        names = dict(pair for file, data in files.items()
                     if self.language(file) == "server-template-config" for pair in _route_names(data))
        result = ReadResult()
        for file, text in sorted(files.items()):
            if not _template(file):
                continue
            newlines = _newlines(text)
            # Distinct expressions on a line can produce identical Gap rows.
            for item in dict.fromkeys(_links(file, text, names)):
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
    version = "4"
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
            newlines = _newlines(text)
            if file not in beside:
                for item in _links(file, text, {}):
                    if (item.fragment and not item.bad and (target := _fragment_target(file, item.target, files))
                            and target != file):
                        line = 1 + bisect_left(newlines, item.at)
                        refs.append(RefFact("imports", "", (target, ""), line, line, name=target))
            facts.append(FileFacts(file, refs=tuple(dict.fromkeys(refs)), line_count=len(newlines) + 1))
        return facts


def template_unread_counts(gaps: Iterable[Gap]) -> dict[str, int]:
    return dict(Counter(g.repo for g in gaps if g.reason == UNREAD_TEMPLATE))
