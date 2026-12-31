"""What the readers of server-to-server calls share: from (verb, URL, base) to a call or a gap.

A server has no page it was loaded from, so a bare `/path` without a known base is a gap here.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import TypeVar
from urllib.parse import urljoin

from gungye_wiki.adapters.route_map.ts_values import OPAQUE, Unreadable, Value, assemble, lit, literal_text
from gungye_wiki.domain.route_map import SAME_ORIGIN, Call, Gap, Lines
from gungye_wiki.domain.signs import is_word
from gungye_wiki.ports.lsp import LanguageServer, ServerFailed, Servers

ABSOLUTE = ("http://", "https://")
_Read = TypeVar("_Read")
VERBS = ("get", "post", "put", "patch", "delete", "head", "options")


@dataclass(frozen=True)
class Spot:
    """The statement of a call and the function around it."""

    repo: str
    file: str
    line: int
    line_end: int
    function: str
    function_lines: Lines
    column: int | None = None


def holes(text: str, opening: str = "{") -> Iterator[tuple[int, int, str]]:
    """(start, end, what stands inside) of every `{..}` with no other bracket in it."""
    end = 0
    while (close := text.find("}", end)) >= 0:
        begin, end = end, close + 1
        inside = text.rfind("{", begin, close) + 1
        if inside and inside - len(opening) >= begin and text.startswith(opening, inside - len(opening)):
            yield inside - len(opening), end, text[inside:close]


def settings_in(text: str) -> Iterator[tuple[int, int, str, str | None]]:
    """(start, end, name, default) of every `${name}` and `${name:default}` with no other one in it."""
    for start, end, inside in holes(text, "${"):
        name, colon, default = inside.partition(":")
        if name and "$" not in inside:
            yield start, end, name, default if colon else None


def variables(value: Value) -> Value:
    """`{id}` of a URL template as a runtime value."""
    found: list = []
    for part in value:
        if part[0] != "lit":
            found.append(part)
            continue
        end = 0
        for start, after, name in holes(part[1]):
            if "/" not in name:
                found += [("lit", part[1][end:start]), ("value", name or "{}")]
                end = after
        found.append(("lit", part[1][end:]))
    return tuple(p for p in found if p != ("lit", ""))


def placeholders(text: str) -> Value:
    """`${orders.url}/v1` of a Spring setting: the key stands for its value."""
    if "#{" in text:
        return OPAQUE
    found: list = []
    end = 0
    for start, after, name, _ in settings_in(text):
        found += [("lit", text[end:start]), ("name", name.strip())]
        end = after
    found.append(("lit", text[end:]))
    if any("${" in p[1] for p in found if p[0] == "lit"):
        return OPAQUE
    return tuple(p for p in found if p != ("lit", ""))


def joined(base: Value, url: Value, default: str | None = None) -> Value:
    """`url` resolved against `base` the way browsers do (RFC 3986), as Guzzle and `urljoin` do.

    That drops the last segment of the base, or its whole path for `/x`. `default` is the
    value the source itself gives a setting; without it the result is not certain.
    """
    head = url[0][1] if url and url[0][0] == "lit" else ""
    scheme, colon, _ = head.partition("://")
    if colon and scheme[:1].isalpha() and is_word(scheme, "_+.-"):
        return url
    text = literal_text(base)
    if text is not None:
        if not head and url:
            return (*lit(urljoin(text, ".")), *url)
        return (*lit(urljoin(text, head)), *url[1:])
    if len(base) != 1 or base[0][0] != "name" or default is None or not default.startswith(ABSOLUTE):
        return OPAQUE
    path = default.split("//", 1)[1].partition("/")[2]
    if head.startswith("/"):
        return (*base, *url) if not path else OPAQUE
    return (*base, ("lit", "/"), *url) if not path or path.endswith("/") else OPAQUE


def slashed(*parts: Value) -> Value:
    """A base and paths, with one slash between them."""
    found: Value = ()
    for part in parts:
        if not part:
            continue
        if found and not (part[0][0] == "lit" and part[0][1].startswith("/")):
            found += lit("/")
        elif found and found[-1][0] == "lit" and found[-1][1].endswith("/"):
            found = (*found[:-1], ("lit", found[-1][1].rstrip("/")))
        found += part
    return found


def finished(spot: Spot, verb: str, url: Value, base: Value | None = None) -> Call | Gap:
    """`base` None means that the client has none."""
    where = (spot.repo, spot.file, spot.line)
    try:
        if not verb:
            raise Unreadable("dynamic_verb")
        if len(url) > 1 and url[0][0] == "lit" and url[0][1] in ABSOLUTE and url[1][0] == "name" \
                and (len(url) == 2 or (url[2][0] == "lit" and url[2][1].startswith("/"))):
            url = url[1:]  # "http://" + host setting + "/path": the setting names the server
        if base is not None and len(base) > 1 and base[0][0] == "name" and url and url[0][0] == "lit" \
                and "//" not in url[0][1]:
            url, base = slashed(base, url), None  # a setting and a path behind it
        front, path = assemble(url, base, None)
        if front == SAME_ORIGIN:
            raise Unreadable("non_literal_base", "no base URL")
    except Unreadable as error:
        return Gap("call", error.reason, *where, verb, "", error.detail, line_end=spot.line_end,
                   function=spot.function, function_lines=spot.function_lines)
    return Call(*where, verb, path, front, spot.function, "", spot.line_end, spot.function_lines, column=spot.column)


def with_server(
    servers: Servers | None, repo: str, language: str, files: dict[str, str],
    read: Callable[[LanguageServer | None], _Read],
) -> _Read:
    """`read` with the language server; without one when it is missing or stops on the way."""
    server = servers.open(repo, language, files) if servers is not None else None
    if servers is None or server is None:
        return read(None)
    try:
        return read(server)
    except ServerFailed:
        return read(None)  # nothing of a failed server is kept
    finally:
        servers.done(server)
