"""Read HTTP URLs and named includes in server-rendered templates."""

from __future__ import annotations

import html
import posixpath
import re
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
_ATTR = re.compile(
    r"""(?P<key>(?:(?:data-)?th[:-])?(?:action|href|src|onclick|replace|insert|include))\s*=\s*
        (?:(?P<quote>["'])(?P<value>.*?)(?P=quote)(?=\s|/?>)|(?P<bad>[^\s<>]+))""",
    re.I | re.X | re.S,
)
_TAG = re.compile(r"""<[\w:]+(?:[^<>"']|"[^"<>]*"|'[^'<>]*')*>|<[\w:]+[^<>]*""", re.S)
_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.I | re.S)
_METHOD = re.compile(r"""\b(?:data-th-method|th:method|method)\s*=\s*(['"])(.*?)\1""", re.I | re.S)
_QUOTED_INCLUDE = re.compile(
    r"""(?:@include\s*\(|\{%\s*include|<#include|#(?:parse|include)\s*\(|<%@\s*include\s+file\s*=)"""
    r"""\s*(["'])([^\r\n]*?)\1"""
)
_PARTIAL_INCLUDE = re.compile(r"\{\{>\s*([\w./-]+)")
_HELPER = re.compile(r"""\b(route|url|path|asset)\s*\(\s*(['"])(.*?)\2""", re.S)
_JSP_URL = re.compile(r"""<c:url\b[^>]*\bvalue\s*=\s*(['"])(.*?)\1""", re.I)
_LARAVEL_ROUTE = re.compile(
    r"""\bRoute::(get|post|put|patch|delete|options)\s*\(\s*(['"])(.*?)\2[^;]*?->name\(\s*(['"])(.*?)\4""",
    re.I | re.S,
)


@dataclass(frozen=True)
class _Link:
    at: int
    target: str
    verb: str = "GET"
    fragment: bool = False
    bad: bool = False


def _braced(raw: str, start: int) -> tuple[str, int]:
    depth, quote, escaped = 1, "", False
    for at in range(start + 2, len(raw)):
        ch = raw[at]
        if escaped:
            escaped = False
        elif quote:
            if ch == "\\":
                escaped = True
            elif ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return raw[start + 2:at], at + 1
    return "", len(raw)


_APPEND = re.compile(r"""\s*\+\s*(?:\$\{[^{}]+\}|\*\{[^{}]+\}|(['"])(.*?)\1)""")


def _thyme_target(expression: str) -> str:
    source = expression.split("(", 1)[0].strip()
    if not source.startswith(("'", '"')):
        return re.sub(r"\$\{[^{}]+\}", "{}", source) if source.startswith("/") else source
    quote = source[0]
    end = source.find(quote, 1)
    if end < 0:
        return ""
    target = source[1:end]
    at = end + 1
    while source[at:].strip():
        match = _APPEND.match(source, at)
        if match is None:
            return ""
        target += match[2] if match[1] else "{}"
        at = match.end()
    return target


def _thyme(raw: str, at: int, verb: str = "GET") -> Iterator[_Link]:
    end = 0
    for match in re.finditer(r"[@~]\{", raw):
        if match.start() < end:
            continue
        inner, after = _braced(raw, match.start())
        fragment = match[0].startswith("~")
        if fragment:
            target, separator, _ = inner.partition("::")
            target = target.strip().strip("\"'") or ("::" if separator else "")
        else:
            target = _thyme_target(inner)
        if inner:
            end = after
        yield _Link(at + match.start(), target, verb, fragment, not target or target.startswith(("${", "*{", "#{")))


def _form_verb(tag: str) -> str:
    match = _METHOD.search(tag)
    return match[2].strip().upper() if match else "GET"


def _tag_links(file: str, tag: str, offset: int, names: Mapping[str, str]) -> Iterator[_Link]:
    for attr in _ATTR.finditer(tag):
        key = attr["key"].lower().replace("data-th-", "th:").replace("th-", "th:")
        if attr.start() and not tag[attr.start() - 1].isspace():
            continue
        raw = html.unescape(attr["value"] or attr["bad"] or "")
        at = offset + attr.start("value" if attr["value"] is not None else "bad")
        verb = _form_verb(tag) if key.endswith("action") else "GET"
        if key.startswith("th:"):
            if found := list(_thyme(raw, at, verb)):
                yield from found
            elif key in {"th:replace", "th:insert", "th:include"}:
                target = raw.split("::", 1)[0].strip()
                yield _Link(at, target, fragment=True, bad=not target or "${" in target)
            else:
                yield _Link(at, "", verb, bad=True)
        elif file.endswith((".html", ".htm")):
            continue
        elif "{{" in raw or "${" in raw or "$" in raw or "{!!" in raw:
            if helper := _HELPER.search(raw):
                name, target = helper[1], helper[3]
                if name in {"route", "path"}:
                    target = names.get(target, "")
                elif name == "asset":
                    continue
                yield _Link(at, target, verb, bad=not target)
            elif not raw.startswith(("/", "http://", "https://")):
                yield _Link(at, "", verb, bad=True)
            else:
                target = re.sub(r"\$?\{\{.*?\}\}|\$\{.*?\}|\$!?[\w.]+", "{}", raw)
                yield _Link(at, target, verb)
        elif key in {"href", "src", "action"} and not (file.endswith(".blade.php") and key == "action") and raw.startswith(
            ("/", "http://", "https://")
        ):
            yield _Link(at, raw, verb)


def _links(file: str, source: str, names: Mapping[str, str]) -> Iterator[_Link]:
    for tag in _TAG.finditer(source):
        yield from _tag_links(file, tag[0], tag.start(), names)
    for script in _SCRIPT.finditer(source):
        yield from _thyme(script[1], script.start(1))
    for pattern, group in ((_QUOTED_INCLUDE, 2), (_PARTIAL_INCLUDE, 1)):
        for directive in pattern.finditer(source):
            yield _Link(directive.start(), directive[group], fragment=True)
    for jsp in _JSP_URL.finditer(source):
        raw = re.sub(r"^\$\{(?:pageContext.request.contextPath|request.contextPath)\}", "", jsp[2])
        yield _Link(jsp.start(), raw, bad=not raw.startswith("/"))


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
    version = "2"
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
        names = {match[5]: "/" + match[3].lstrip("/") for file, data in files.items()
                 if self.language(file) == "server-template-config" for match in _LARAVEL_ROUTE.finditer(data)}
        result = ReadResult()
        for file, text in sorted(files.items()):
            if not _template(file):
                continue
            for item in _links(file, text, names):
                line = 1 + text.count("\n", 0, item.at)
                if item.fragment:
                    if item.bad or _fragment_target(file, item.target, files) is None:
                        result.gaps.append(Gap("call", UNREAD_TEMPLATE, repo, file, line, detail="template fragment"))
                elif found := _request(repo, file, line, item):
                    result.request(found)
        result.calls = list(dict.fromkeys(result.calls))
        result.gaps = list(dict.fromkeys(result.gaps))
        return result


class ServerTemplateCallReader:
    name = "server-template-fragments"
    version = "2"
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
            if file not in beside:
                for item in _links(file, text, {}):
                    if (item.fragment and not item.bad and (target := _fragment_target(file, item.target, files))
                            and target != file):
                        line = 1 + text.count("\n", 0, item.at)
                        refs.append(RefFact("imports", "", (target, ""), line, line, name=target))
            facts.append(FileFacts(file, refs=tuple(dict.fromkeys(refs)), line_count=text.count("\n") + 1))
        return facts


def template_unread_counts(gaps: Iterable[Gap]) -> dict[str, int]:
    return dict(Counter(g.repo for g in gaps if g.reason == UNREAD_TEMPLATE))
