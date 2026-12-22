"""Draw the map: read every source, then join client calls to server routes. Writes nothing."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from kagkit.domain.route_map import Gap, Link, MapConfig, Route, Unread, join
from kagkit.ports.lsp import Servers, ServerUse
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
    read_by: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> reader -> code files read
    first_file: dict[str, dict[str, str]] = field(default_factory=dict)  # repo -> reader -> one of them
    servers: list[ServerUse] = field(default_factory=list)  # every language server that was needed


def server_problem(use: ServerUse, pinned: Mapping[str, str]) -> str:
    """Why the answers of this server cannot be counted on; "" when they can."""
    if use.state != "used":
        return f"{use.language} language server {use.state}: {use.reason}"
    wanted = pinned.get(use.server, use.version)
    if use.version != wanted:
        have = use.version or "of an unknown version"
        return f"{use.server} language server is {have}, pinned {wanted}; run `anc install {use.server} --yes`"
    return ""


def build_route_map(
    sources: Sequence[tuple[str, str]],
    tree: SourceTree,
    readers: tuple[RouteMapReader, ...],
    config: MapConfig,
    servers: Servers | None = None,
) -> RouteMap:
    """`servers` is what the readers ask; it is given here only for its account of the run."""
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
            lost = {u.file for u in read.unread}
            code = sorted(f for f in wanted if f not in lost and not str(reader.language(f)).endswith("-config"))
            result.read_by.setdefault(repo, {})[reader.name] = len(code)
            if code:
                result.first_file.setdefault(repo, {})[reader.name] = code[0]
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
    result.servers = servers.uses() if servers is not None else []
    asked = {(use.source, use.language) for use in result.servers}
    for repo, counts in result.read_by.items():
        for reader in readers:
            if counts.get(reader.name) and reader.servers and (repo, reader.servers[0]) not in asked:
                language = reader.servers[0]
                result.servers.append(ServerUse(repo, language, language, "", "off", "it was not asked"))
    result.routes = routes
    result.links, call_gaps, result.uncalled = join(calls, routes, config)
    result.gaps = sorted(result.gaps + call_gaps, key=lambda g: (g.side, g.repo, g.file, g.line, g.reason))
    return result
