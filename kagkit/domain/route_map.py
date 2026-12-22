"""Client calls, server routes and the rule that joins them. Nothing is guessed.

A path is a tuple of segments; `PARAM` stands for one whole path parameter. A link needs
the same verb and exactly one route; everything else becomes a gap with a reason code.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

PARAM = "{}"
ANY_VERB = "ANY"
Path = tuple[str, ...]


def split_path(text: str) -> Path:
    return tuple(part for part in text.split("/") if part)


def show_path(path: Path) -> str:
    return "/" + "/".join(path)


@dataclass(frozen=True)
class BaseUrl:
    prefix: str = ""
    source: str = ""  # only routes of this source may be linked; empty means any


@dataclass(frozen=True)
class SourceConfig:
    base_urls: Mapping[str, BaseUrl] = field(default_factory=dict)
    prefix: str = ""  # put in front of every route of the source (context path)
    file_prefixes: Mapping[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class MapConfig:
    base_urls: Mapping[str, BaseUrl] = field(default_factory=dict)
    sources: Mapping[str, SourceConfig] = field(default_factory=dict)

    def source(self, name: str) -> SourceConfig:
        return self.sources.get(name, SourceConfig())

    def base_url(self, source: str, key: str) -> BaseUrl | None:
        return self.source(source).base_urls.get(key, self.base_urls.get(key))


@dataclass(frozen=True)
class Call:
    repo: str
    file: str
    line: int
    verb: str
    path: Path
    only_source: str = ""


@dataclass(frozen=True)
class Route:
    repo: str
    file: str
    line: int
    verb: str
    path: Path
    handler: str


@dataclass(frozen=True)
class Gap:
    side: str  # call | route
    reason: str
    repo: str
    file: str
    line: int
    verb: str = ""
    path: str = ""
    detail: str = ""  # a name (variable, handler, candidates); never a source line


@dataclass(frozen=True)
class Link:
    call: Call
    route: Route


@dataclass(frozen=True)
class Unread:
    repo: str
    file: str
    reason: str


def _path_matches(call: Path, route: Path) -> bool:
    # A literal call segment may fill a route parameter, never the other way round.
    return len(call) == len(route) and all(r == PARAM or r == c for c, r in zip(call, route))


def join(calls: Sequence[Call], routes: Sequence[Route]) -> tuple[list[Link], list[Gap], list[Route]]:
    """Return the links, the calls that could not be joined and the routes nobody calls."""
    links: list[Link] = []
    gaps: list[Gap] = []
    reached: set[Route] = set()
    for call in calls:
        same_path = [
            route
            for route in routes
            if (not call.only_source or route.repo == call.only_source)
            and _path_matches(call.path, route.path)
        ]
        matches = [r for r in same_path if r.verb in (call.verb, ANY_VERB)]
        reached.update(matches)
        if len(matches) == 1:
            links.append(Link(call, matches[0]))
            continue
        if matches:
            reason, candidates = "ambiguous_route", matches
        else:
            reason, candidates = ("verb_mismatch" if same_path else "no_route"), same_path
        detail = ", ".join(f"{r.repo}:{r.file}:{r.line}" for r in candidates)
        gaps.append(
            Gap("call", reason, call.repo, call.file, call.line, call.verb, show_path(call.path), detail)
        )
    return links, gaps, [route for route in routes if route not in reached]
