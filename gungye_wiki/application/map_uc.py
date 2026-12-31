"""Draw the map: read every source, then join client calls to server routes. Writes nothing."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import TypeVar

from gungye_wiki.application.readings_uc import Shelf
from gungye_wiki.domain.code_facts import FileFacts
from gungye_wiki.domain.code_files import NOT_READ, first_code
from gungye_wiki.domain.libraries import Libraries
from gungye_wiki.domain.route_map import Call, Gap, Link, MapConfig, Nameless, Prefix, Route, Screen, Unread, Use, join
from gungye_wiki.ports.call_graph import CallReader
from gungye_wiki.ports.lsp import Servers, ServerUse
from gungye_wiki.ports.route_map import LibraryScan, ProgramRead, ReadResult, RouteMapReader, RouteProgram, SourceTree, Wants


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


@dataclass(frozen=True)
class Submodules:
    """The submodules in the folder of one source."""

    read: Mapping[str, str] = field(default_factory=dict)  # folder in the source -> the source that is read there
    unread: tuple[str, ...] = ()  # folders of which no source reads the commit that is pinned


@dataclass
class RouteMap:
    links: list[Link] = field(default_factory=list)
    gaps: list[Gap] = field(default_factory=list)
    uncalled: list[Route] = field(default_factory=list)
    scanned: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> language -> files read
    unread: list[Unread] = field(default_factory=list)  # skipped, and failed to parse
    health: list[Health] = field(default_factory=list)
    routes: list[Route] = field(default_factory=list)
    uses: list[Use] = field(default_factory=list)
    requests: list[Call] = field(default_factory=list)  # every call with a readable path, joined or not
    prefixes: list[Prefix] = field(default_factory=list)
    screens: list[Screen] = field(default_factory=list)
    nameless: list[Nameless] = field(default_factory=list)
    calls: dict[str, int] = field(default_factory=dict)  # repo -> calls read, joined or not
    read_by: dict[str, dict[str, int]] = field(default_factory=dict)  # repo -> reader -> code files read
    first_file: dict[str, dict[str, str]] = field(default_factory=dict)  # repo -> reader -> one of them
    facts: dict[str, dict[str, list[FileFacts]]] = field(default_factory=dict)  # repo -> call reader -> files
    beside: dict[str, list[FileFacts]] = field(default_factory=dict)  # repo -> definitions in the files of its submodules
    into_unread: dict[str, dict[str, set[tuple[str, int]]]] = field(default_factory=dict)  # repo -> unread submodule -> (file, line) of the imports
    declared: dict[str, list[FileFacts]] = field(default_factory=dict)  # repo whose calls are not read -> named files
    servers: list[ServerUse] = field(default_factory=list)  # every language server that was needed
    not_started: set[tuple[str, str]] = field(default_factory=set)  # (repo, language): only earlier answers were used
    reused: dict[str, list[str]] = field(default_factory=dict)  # repo -> readers whose last reading still holds
    libraries: dict[str, Libraries] = field(default_factory=dict)  # repo -> what it uses that no reader reads
    excluded: dict[str, list[tuple[str, str, int]]] = field(default_factory=dict)
    programs: dict[str, ProgramRead] = field(default_factory=dict)  # repo -> what a program that is not ours read of it
    left: dict[str, frozenset[str] | None] = field(default_factory=dict)  # repo with rows of it -> files it did not look at; None: all
    copied: list[tuple[str, str, int, str, int, bool]] = field(default_factory=list)
    timings: dict[str, dict[str, float]] = field(default_factory=dict)  # repo -> {"server_start": s, "query": s}


ExtraMap = Callable[[RouteMap, str, Mapping[str, str], list[Call], Sequence[Route]], Sequence[Route]]


def server_problem(use: ServerUse, pinned: Mapping[str, str]) -> str:
    """Why the answers of this server cannot be counted on; "" when they can."""
    if use.state != "used":
        return f"{use.language} language server {use.state}: {use.reason}"
    wanted = pinned.get(use.server, use.version)
    if use.version != wanted:
        have = use.version or "of an unknown version"
        return f"{use.server} language server is {have}, pinned {wanted}; run `gye install {use.server} --yes`"
    return ""


def _one_each(uses: Sequence[ServerUse]) -> list[ServerUse]:
    """One account per source and language: several readers may have started the same server.
    A failure counts, whatever another reader got from it."""
    found: dict[tuple[str, str], ServerUse] = {}
    for use in uses:
        before = found.setdefault((use.source, use.language), use)
        if before is use or before.state != "used":
            continue
        found[(use.source, use.language)] = use if use.state != "used" else replace(
            use, reason="; ".join(dict.fromkeys(part for u in (before, use) for part in u.reason.split("; ") if part)), asked=before.asked + use.asked, answered=before.answered + use.answered, seconds=before.seconds + use.seconds)
    return list(found.values())


T = TypeVar("T")


def _without_refused(
    servers: Servers | None, repo: str, files: dict[str, str], read: Callable[[dict[str, str]], T]
) -> tuple[T, dict[str, str]]:
    """What `read` finds, and the files left out of it because a server cannot take them."""
    def refused() -> dict[str, str]:
        known = servers.left_out(repo) if servers is not None else {}
        return {f: f"parse_error: {why}" for f in files  # a script of a .vue file has one more ending at the server
                for name, why in known.items() if name == f or name.startswith(f + ".")}

    gone = refused()  # by a reader before this one
    while True:
        found = read({f: t for f, t in files.items() if f not in gone})
        now = refused()
        if now.keys() == gone.keys():
            return found, gone
        gone = now


def _named_files(repo: str, calls: Sequence[Call], routes: Sequence[Route], gaps: Sequence[Gap], uses: Sequence[Use]) -> set[str]:
    """The files of this source in which a reading of routes and calls names something by its function."""
    named = {c.file for c in calls if c.repo == repo and c.function}
    named |= {r.handler_file for r in routes if r.repo == repo}
    named |= {g.file for g in gaps if g.repo == repo and g.function}
    return named | {u.file for u in uses if u.repo == repo and u.function}


def _read_calls(
    result: RouteMap, repo: str, files: Mapping[str, str], caller: CallReader, servers: Servers | None,
    shelf: Shelf | None, failed: set[str], of_submodules: Mapping[str, str],
) -> list[ServerUse]:
    """Put into `result` the calls of this source; return the servers that gave a reading taken from the shelf."""
    own = {f: t for f, t in files.items() if caller.language(f) is not None}
    beside = {f: t for f, t in of_submodules.items() if caller.language(f) is not None} if own else {}
    wanted = {**own, **beside}
    version = f"{caller.version} beside {sorted(beside)}" if beside else caller.version
    key = shelf.key(repo, caller.name, version, (caller.server,), wanted, None) if shelf else ""
    kept = shelf.take(repo, caller.name, key) if shelf else None
    if kept:
        facts = kept.found
        result.reused.setdefault(repo, []).append(caller.name)
    else:
        facts, gone = _without_refused(servers, repo, wanted, lambda files: caller.read(repo, files, frozenset(beside)) if files else [])
        facts = [*facts, *(FileFacts(file, error=why) for file, why in gone.items())]
    read, facts = facts, [f for f in facts if f.path not in beside]
    result.facts.setdefault(repo, {})[caller.name] = facts
    result.beside.setdefault(repo, []).extend(f for f in read if f.path in beside)
    code = sorted(f.path for f in facts if not f.error)
    result.read_by[repo][caller.name] = len(code)
    if shelf and servers is not None and not kept:
        shelf.keep(repo, caller.name, key, (caller.server,), read, 0, servers.uses(), code)
    if code:
        result.first_file.setdefault(repo, {})[caller.name] = code[0]
    for item in facts:
        for span in item.broken:
            gap = Unread(repo, item.path, "parse_error: syntax error", span)
            if gap not in result.unread:
                result.unread.append(gap)
        if item.error and item.path not in failed:
            result.unread.append(Unread(repo, item.path, item.error))
            failed.add(item.path)
    return list(kept.servers) if kept else []


def _files_of_submodules(tree: SourceTree, roots: Mapping[str, str], parts: Submodules, callers: tuple[CallReader, ...]) -> dict[str, str]:
    """The files that the source finds in its submodules, by their path in the source."""
    return {f"{folder}/{path}": text for folder, name in parts.read.items() for path, text in tree.load(name, roots[name], callers).files.items()}


def _imports_of_unread(result: RouteMap, repo: str, files: Mapping[str, str], caller: CallReader, folders: tuple[str, ...]) -> None:
    """Note in `result` where the source imports from a submodule that no source reads."""
    own = {f: t for f, t in files.items() if caller.language(f) is not None}
    for file, line, folder in caller.imports_below(own, folders) if own and folders else ():
        result.into_unread.setdefault(repo, {}).setdefault(folder, set()).add((file, line))


def _account_servers(result: RouteMap, servers: Servers | None, earlier: Sequence[ServerUse], needed: Sequence[tuple[str, str]]) -> None:
    """Which language servers the run used, and which of the needed ones it did not ask. `needed`: (reader, language)."""
    result.servers = _one_each([*servers.uses(), *earlier]) if servers is not None else []
    asked = {(use.source, use.language) for use in result.servers}
    if servers is not None:
        result.not_started = asked - {(use.source, use.language) for use in servers.uses()}
    for repo, counts in result.read_by.items():
        for name, language in needed:
            if counts.get(name) and (repo, language) not in asked:
                asked.add((repo, language))
                result.servers.append(ServerUse(repo, language, language, "", "off", "it was not asked"))


def _read_by_program(
    result: RouteMap, tree: SourceTree, program: RouteProgram, repo: str, root: str, ours: Sequence[Route],
) -> list[Route]:
    """The routes that no reader of ours has. A file in which one of them met a route is left to it, and so is the same address elsewhere."""
    loaded = tree.load(repo, root, (program,))
    if not first_code(loaded.files):
        return []
    read = result.programs[repo] = program.read(repo, loaded.files)
    read.not_given += tuple(u.file for u in loaded.unread if u.reason in NOT_READ and first_code([u.file]))
    files = {r.file for r in ours if r.repo == repo} | {g.file for g in result.gaps if g.repo == repo and g.side == "route"}
    known = {(r.verb, r.path) for r in ours if r.repo == repo}
    found = [r for r in read.routes if r.file not in files and (r.verb, r.path) not in known]
    gaps = [g for g in read.gaps if g.file not in files]
    read.known = len(read.routes) - len(found) + len(read.gaps) - len(gaps)
    read.routes, read.gaps = found, gaps
    result.gaps += gaps
    return found


def _left_from_before(result: RouteMap, repo: str, before: Mapping[str, Sequence[Route]], now: Sequence[Route]) -> list[Route]:
    """The routes that the program found in an earlier run, in the files that it did not look at this time."""
    read = result.programs.get(repo)
    if repo not in before or (read and not read.not_read):
        return []
    files = result.left[repo] = frozenset(read.not_given) if read and not read.problem else None
    known = {(r.verb, r.path) for r in now if r.repo == repo}
    return [r for r in before[repo] if (r.verb, r.path) not in known and (files is None or r.file in files)]


@dataclass
class _Sites:
    """Of one source: how many places of each side the plain text shows, and how many of them were read."""

    text: dict[str, int] = field(default_factory=lambda: {"call": 0, "route": 0})
    read: dict[str, int] = field(default_factory=lambda: {"call": 0, "route": 0})


def _read_routes(
    result: RouteMap, repo: str, files: Mapping[str, str], reader: RouteMapReader, config: MapConfig, servers: Servers | None,
    shelf: Shelf | None, failed: set[str], seen: _Sites,
) -> tuple[ReadResult, list[ServerUse]]:
    """Put into `result` what one reader finds in this source, all but its calls and routes: these are in the reading that is returned,
    with the servers that gave it when it was taken from the shelf."""
    wanted = {f: t for f, t in files.items() if reader.language(f) is not None}
    key = shelf.key(repo, reader.name, reader.version, reader.servers, wanted, config) if shelf else ""
    kept = shelf.take(repo, reader.name, key) if shelf else None
    if kept:
        read, sites = kept.found, kept.sites
        result.reused.setdefault(repo, []).append(reader.name)
    else:
        read, gone = _without_refused(servers, repo, wanted, lambda files: reader.read(repo, files, config))
        read.unread.extend(Unread(repo, file, why) for file, why in gone.items())
        sites = reader.count_sites({f: t for f, t in wanted.items() if f not in gone})
    result.uses += read.uses
    result.prefixes += read.prefixes
    result.screens += read.screens
    result.nameless += read.nameless
    result.excluded.setdefault(repo, []).extend(read.excluded)
    lost = {u.file for u in read.unread if not u.span[0]}
    code = sorted(f for f in wanted if f not in lost and not str(reader.language(f)).endswith("-config"))
    result.read_by.setdefault(repo, {})[reader.name] = len(code)
    if code:
        result.first_file.setdefault(repo, {})[reader.name] = code[0]
    unjoined = sum(g.side == "call" for g in read.gaps)
    result.calls[repo] = result.calls.get(repo, 0) + len(read.calls) + unjoined
    result.gaps += read.gaps
    result.unread += [u for u in read.unread if u not in result.unread]  # several readers may want one file
    failed.update(lost)
    if shelf and servers is not None and not kept:
        shelf.keep(repo, reader.name, key, reader.servers, read, sites, servers.uses(), code)
    facts = read.calls if reader.side == "call" else read.routes
    # Client setup and local methods match the name search but send no request.
    seen.text[reader.side] += sites - sum(kind in ("client-setup", "local-call") for kind, _, _ in read.excluded)
    # A name alone leaves a location to inspect, but does not prove the reader understood the client.
    seen.read[reader.side] += len({(x.file, x.line) for x in facts}) + sum(
        g.side == reader.side and g.reason != "unrecognized_site" for g in read.gaps)
    return read, list(kept.servers) if kept else []


def _leave_out_registered(result: RouteMap, repo: str, registered: Collection[tuple[str, int, str, str]]) -> None:
    """What one reader knows to be a route is no request whose client another one misses."""
    if not registered:
        return
    requests = [g for g in result.gaps if not (
        g.repo == repo and g.reason == "unknown_client" and (g.file, g.line, g.verb, g.detail) in registered)]
    result.calls[repo] -= len(result.gaps) - len(requests)
    result.gaps = requests


def _declare_named(result: RouteMap, repo: str, files: Mapping[str, str], callers: Sequence[CallReader], named: Collection[str]) -> None:
    """In a source whose calls are not read, what a reading names is called as its file says."""
    for caller in callers:
        wanted = {f: t for f, t in files.items() if f in named and caller.language(f) is not None}
        if wanted:
            result.declared.setdefault(repo, []).extend(caller.declared(wanted))


def build_route_map(
    sources: Sequence[tuple[str, str]],
    tree: SourceTree,
    readers: tuple[RouteMapReader, ...],
    config: MapConfig,
    servers: Servers | None = None,
    callers: tuple[CallReader, ...] = (),
    call_sources: Collection[str] = (),
    shelf: Shelf | None = None,
    scan: LibraryScan | None = None,
    submodules: Mapping[str, Submodules] | None = None,
    program: RouteProgram | None = None,
    before: Mapping[str, Sequence[Route]] | None = None,
    timer: Callable[[], float] | None = None,
    extras: ExtraMap | None = None,
    extra_files: Wants | None = None,
) -> RouteMap:
    """`servers` is what the readers ask; it is given here only for its account of the run.

    The calls of a source, inside it and into its `submodules`, are read by `callers`, for the sources named in `call_sources`.
    A reader whose files, settings and tools did not change is not asked again (`shelf`). `program` adds the routes that no reader finds;
    those it found `before` stay when it does not run whole.
    """
    result = RouteMap()
    calls: list[Call] = []
    routes: list[Route] = []
    earlier: list[ServerUse] = []  # servers that gave the readings taken from the shelf
    for repo, root in sources:
        started_at = timer() if timer is not None else 0.0
        uses_before = len(servers.uses()) if servers is not None else 0
        inside = callers if repo in call_sources else ()
        loaded = tree.load(repo, root, (*readers, *inside))
        result.unread += loaded.unread
        if scan:  # apart, so that a manifest does not count among the files that the readers read
            manifests = tree.load(repo, root, (scan,))
            result.libraries[repo] = scan.read({**loaded.files, **manifests.files})
        start_calls, start_routes = len(calls), len(routes)
        failed: set[str] = set()
        seen = _Sites()
        registered: set[tuple[str, int, str, str]] = set()
        for reader in readers:
            read, reused = _read_routes(result, repo, loaded.files, reader, config, servers, shelf, failed, seen)
            calls += read.calls
            routes += read.routes
            earlier += reused
            registered |= {(r.file, r.line, r.verb, r.holder) for r in read.registered}
        _leave_out_registered(result, repo, registered)
        if program:
            routes += _read_by_program(result, tree, program, repo, root, routes)
        routes += _left_from_before(result, repo, before or {}, routes)
        if extras is not None:
            extra = tree.load(repo, root, (extra_files,)) if extra_files is not None else None
            files = {**loaded.files, **extra.files} if extra is not None else loaded.files
            selected = calls[start_calls:]
            routes[start_routes:] = extras(result, repo, files, selected, routes[start_routes:])
            calls[start_calls:] = selected
        if repo not in call_sources:
            _declare_named(result, repo, loaded.files, callers, _named_files(repo, calls, routes, result.gaps, result.uses))
        parts = (submodules or {}).get(repo, Submodules())
        of_submodules = _files_of_submodules(tree, dict(sources), parts, inside) if inside else {}
        for caller in inside:  # after the routes of the same source: both ask the same running servers
            earlier += _read_calls(result, repo, loaded.files, caller, servers, shelf, failed, of_submodules)
            _imports_of_unread(result, repo, loaded.files, caller, parts.unread)
        result.health += [Health(repo, side, seen.text[side], seen.read[side]) for side in seen.text if seen.text[side]]
        counts = result.scanned.setdefault(repo, {})
        for name, language in loaded.languages.items():
            if name not in failed:
                counts[language] = counts.get(language, 0) + 1
        elapsed = max(0.0, timer() - started_at) if timer is not None else 0.0
        repo_uses = servers.uses()[uses_before:] if servers is not None else []
        server_s = sum(max(0.0, u.seconds) for u in repo_uses if u.source == repo)
        result.timings[repo] = {"server_start": round(min(server_s, elapsed), 3), "query": round(max(0.0, elapsed - server_s), 3)}
    needed = [(r.name, r.servers[0]) for r in readers if r.servers] + [(c.name, c.server) for c in callers]
    _account_servers(result, servers, earlier, needed)
    result.routes, result.requests = routes, calls
    result.links, call_gaps, result.uncalled = join(calls, routes, config)
    linked = {(c.repo, c.file, c.line, c.column) for c in (link.call for link in result.links)}
    result.uses = [u for u in result.uses if u.type != "external_system"
                   or (u.repo, u.file, u.line, u.column) not in linked]
    result.gaps = sorted(result.gaps + call_gaps, key=lambda g: (g.side, g.repo, g.file, g.line, g.reason))
    return result
