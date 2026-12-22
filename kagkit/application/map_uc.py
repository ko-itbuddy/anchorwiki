"""Draw the map: read every source, then join client calls to server routes. Writes nothing."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from kagkit.domain.route_map import Gap, Link, MapConfig, Route, Unread, join
from kagkit.ports.route_map import RouteMapReader, SourceTree


@dataclass
class RouteMap:
    links: list[Link] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    uncalled: list[Route] = field(default_factory=list)
    scanned: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> language -> files
    unread: list[Unread] = field(default_factory=list)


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
        for reader in readers:
            wanted = {f: t for f, t in loaded.files.items() if reader.language(f) is not None}
            read = reader.read(repo, wanted, config)
            calls += read.calls
            routes += read.routes
            result.gaps += read.gaps
            result.unread += read.unread
            failed.update(u.file for u in read.unread)
        counts = result.scanned.setdefault(repo, {})
        for name, language in loaded.languages.items():
            if name not in failed:
                counts[language] = counts.get(language, 0) + 1
    result.links, call_gaps, result.uncalled = join(calls, routes)
    result.gaps = sorted(result.gaps + call_gaps, key=lambda g: (g.side, g.repo, g.file, g.line, g.reason))
    return result
