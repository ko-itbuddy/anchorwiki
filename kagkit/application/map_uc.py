"""Draw the map: read every source, then join client calls to server routes. Writes nothing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from kagkit.domain.route_map import Gap, Link, MapConfig, Route, Unread, join
from kagkit.ports.route_map import RouteMapReader, SourceTree


@dataclass
class Health:
    """What a plain text search expects against what the parser found."""

    repo: str
    side: str  # call | route
    sites: int
    found: int

    @property
    def status(self) -> str:
        if self.sites and not self.found:
            return "empty"
        return "low" if self.found * 2 < self.sites else "ok"


@dataclass
class RouteMap:
    links: list[Link] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    uncalled: list[Route] = field(default_factory=list)
    scanned: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> language -> files read
    unread: list[Unread] = field(default_factory=list)  # skipped, and failed to parse
    health: list[Health] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=dict)  # repo -> calls read, joined or not
    read_by: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> reader -> files read


def build_route_map(
    sources: Sequence[tuple[str, str]],
    tree: SourceTree,
    readers: tuple[RouteMapReader, ...],
    config: MapConfig,
) -> RouteMap:
    result = RouteMap()
    calls, routes = [], []
    for repo, root in sources:
        loaded = tree.load(repo, root, readers)
        result.unread += loaded.unread
        failed: set[str] = set()
        sites = {"call": 0, "route": 0}
        found = {"call": 0, "route": 0}
        for reader in readers:
            wanted = {f: t for f, t in loaded.files.items() if reader.language(f) is not None}
            read = reader.read(repo, wanted, config)
            calls += read.calls
            routes += read.routes
            result.read_by.setdefault(repo, {})[reader.name] = len(wanted) - len({u.file for u in read.unread})
            unjoined = sum(g.side == "call" for g in read.gaps)
            result.calls[repo] = result.calls.get(repo, 0) + len(read.calls) + unjoined
            result.gaps += read.gaps
            result.unread += read.unread
            failed.update(u.file for u in read.unread)
            sites[reader.side] += reader.count_sites(wanted)
            facts = read.calls if reader.side == "call" else read.routes
            found[reader.side] += len({(x.file, x.line) for x in facts})
            found[reader.side] += sum(g.side == reader.side for g in read.gaps)
        result.health += [Health(repo, side, sites[side], found[side]) for side in sites if sites[side]]
        counts = result.scanned.setdefault(repo, {})
        for name, language in loaded.languages.items():
            if name not in failed:
                counts[language] = counts.get(language, 0) + 1
    result.routes = routes
    result.links, call_gaps, result.uncalled = join(calls, routes, config)
    result.gaps = sorted(result.gaps + call_gaps, key=lambda g: (g.side, g.repo, g.file, g.line, g.reason))
    return result
