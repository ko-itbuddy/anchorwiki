"""Draw the map of the sources registered in a KB: plan, read, translate, write.

A source is stored only when it was read. One that could not be read, where a text search finds
sites the reader did not, or that was read by parsing without a reason in `kb.toml` (its language
server is missing, failed or was not asked), keeps its stored rows and gets no new index.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import suppress
from dataclasses import dataclass, field, replace

from kagkit.application.base_uc import Requests, save_requests
from kagkit.application.gap_uc import OpenCalls, save_open_calls
from kagkit.application.index_uc import SERVER, indexed_tree, up_to_date
from kagkit.application.left_rows import routes_before, rows_of_program
from kagkit.application.map_uc import ExtraMap, RouteMap, Submodules, build_route_map, server_problem
from kagkit.application.readings_uc import Shelf
from kagkit.application.map_write_uc import MapOutcome, holds_components, holds_schedules, stored_counts, write_map
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.code_files import NOT_READ, language_without_reader
from kagkit.domain.code_facts import USES_COMPONENT, FileFacts, RefFact
from kagkit.domain.code_map import (
    CallKey, CodeMap, CodePlace, MapCall, MapGap, MapLink, MapRoute, MapScreen, MapUse, OpenCall, SourceIndex,
    exclusion_entries, is_test_file,
)
from kagkit.domain.libraries import Libraries
from kagkit.domain.model import Change, Rows, Source, canonical_json
from kagkit.domain.node_id import evidence_by_key
from kagkit.domain.pack_schema import Pack
from kagkit.domain.qualified_name import around as above, last, without_types
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.signatures import one_per_name, stores
from kagkit.domain.table_access import EITHER
from kagkit.domain.refuted import without_refuted
from kagkit.domain.route_map import SCREEN, Binding, Gap, MapConfig, Nameless, Route, SourceConfig, show_path
from kagkit.domain.writer_rules import BEFORE, CALLER_UNKNOWN, MAX_CANDIDATES, attrs_of
from kagkit.ports.call_graph import CallReader
from kagkit.ports.lsp import Servers, ServerUse
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, RowChecker, VersionControl, WorkspaceFS
from kagkit.ports.route_map import NOIR, LibraryScan, Readings, RouteMapReader, RouteProgram, SourceTree, Wants

from kagkit.application.gateway import apply_gateway_changes

Pinned = Mapping[str, tuple[Source, str]]  # source name -> (source, the one commit this run reads)

_KIND_OF_SIDE = {"call": "requests", "route": "routes"}
# What a library does -> the relation or node type that its open place stands for.
_REL_OF_LIBRARY = {"routes": "route", "http": "requests", "db": EITHER, "queue": "publishes", "schedule": "schedule"}
_CALLS = "calls"
_CALLER = "caller"  # the kind of the gap of a call of which nobody knows what starts it
SUBMODULE = "submodule"  # the kind of the gap of a submodule that is used and not read
_COMPONENTS = "components"  # the kind of the gap of the open uses of components
_OTHER_PLACE = "no such name in this source"  # reason of the call readers: a library's call, not a missing one
# No definition can be offered for these: a parameter or a field was found, or the class of the
# receiver is known and shows no such member.
_NOTHING_TO_OFFER = ("not a function of this source", "its class shows no such member")
_LEADS_OUT = ("requests", _CALLS, "overrides", USES_COMPONENT, "imports")
_REL_OF_FACT = {"calls": "calls", "implements": "overrides", USES_COMPONENT: USES_COMPONENT, "imports": "imports"}
# Reader reason -> gap reason of the pack. Every other call reason is `url-dynamic`, every other
# route reason `path-not-literal`.
_ROUTE_REASONS = {
    "handler_unresolved": "handler-unresolved",
    "middleware-unresolved": "handler-unresolved",
    "copied-values-drift": "handler-unresolved",
    "not_a_controller": "handler-unresolved",
    "openapi_spec_not_read": "parse-error",
}


@dataclass(frozen=True)
class MapPlan:
    sources: dict[str, tuple[Source, str]]
    config: MapConfig
    reviewed: frozenset[tuple[str, str]]  # (client, base) of the bindings that passed review
    failed: dict[str, str]  # source -> why it cannot be read
    submodules: dict[str, Submodules] = field(default_factory=dict)  # only of sources that have one


@dataclass
class CallCount:
    """What became of the calls written in one source."""

    certain: int = 0
    uncertain: int = 0  # the name exists here, but which one is meant was not decided
    outside: int = 0  # names this source does not define
    by_server: int = 0  # the language server found the definition outside this source
    by_receiver: int = 0  # the type it is called on belongs to a library
    choice: int = 0  # of the uncertain ones, those with candidates a model may choose from
    repeated: int = 0  # certain, but the function calls itself; no relation is stored
    read: int = 0  # all calls that were read; the first five add up to it
    unaccounted: dict[str, int] = field(default_factory=dict)  # file -> calls that were read and are nowhere
    # The uses of components (`<X/>`), apart from the calls:
    components_linked: int = 0  # places
    components_open: int = 0  # which component is meant was not decided
    components_outside: int = 0  # of libraries


@dataclass(frozen=True)
class Translated:
    map: CodeMap
    failed: dict[str, str]
    calls: int = 0
    accounted: int = 0  # calls that ended as a link or in a gap
    inside: dict[str, CallCount] = field(default_factory=dict)  # source -> its own calls

    @property
    def balanced(self) -> bool:
        return self.calls == self.accounted


@dataclass(frozen=True)
class DrawOutcome:
    written: MapOutcome
    failed: dict[str, str] = field(default_factory=dict)
    found: RouteMap = field(default_factory=RouteMap)
    calls: int = 0
    inside: dict[str, CallCount] = field(default_factory=dict)
    unchanged: tuple[str, ...] = ()  # sources whose calls (all of it, when nothing was read) were kept
    timings: dict[str, dict[str, float]] = field(default_factory=dict)  # source -> {"server_start": s, "query": s, "write": s}
    open_gaps_by_source: dict[str, int] = field(default_factory=dict)


def _source_config(src: Source, bindings: dict[str, Binding]) -> SourceConfig:
    """Reader settings of one source: `{"map": {"prefix": "...", "file_prefixes": {...}}}`."""
    raw = src.settings.get("map", {})
    prefix, files = (raw.get("prefix"), raw.get("file_prefixes", {})) if isinstance(raw, dict) else (0, 0)
    if not (prefix is None or isinstance(prefix, str)) or not isinstance(files, dict):
        raise ValueError(f"source {src.name!r}: settings 'map' takes a text 'prefix' and a table 'file_prefixes'")
    return SourceConfig(bindings, prefix, {str(k): str(v) for k, v in files.items()})


def plan_map(
    rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, only: Sequence[str] = (),
    leave: Mapping[str, str] | None = None,
    source_bindings: Mapping[str, Mapping[str, Binding]] | None = None,
) -> MapPlan:
    """The code sources to read, each at one commit, and the bindings stored in the KB.

    `only` limits the run to these sources, the servers their bindings name and the submodules in them; those
    in `leave` fail with the reason given there.
    """
    registered: dict[str, Source] = {}
    for raw in own_sources(rows.table("source")):
        kind = pack.evidence_kinds.get(raw["kind"])
        if kind is not None and kind.adapter == "code":
            registered[str(raw["name"])] = resolve_source(raw, kb_dir, fs)
    if unknown := sorted(set(only) - set(registered)):
        raise ValueError(f"no registered code source: {', '.join(unknown)}")
    if not registered:
        raise ValueError("empty input: no code source is registered")

    bindings: dict[str, dict[str, Binding]] = {}
    reviewed: set[tuple[str, str]] = set()
    for node in without_refuted(rows).table("node"):
        if node["type"] != "binding":
            continue
        attrs = attrs_of(node)
        client, base = str(attrs["client"]), str(attrs["base"])
        bindings.setdefault(client, {})[base] = Binding(str(attrs["server"]), str(attrs.get("prefix") or ""))
        if node["confidence"] == "confirmed":
            reviewed.add((client, base))

    for client, entries in (source_bindings or {}).items():
        for base, binding in entries.items():
            previous = bindings.setdefault(client, {}).get(base)
            if previous != binding:
                reviewed.discard((client, base))
            bindings[client][base] = binding

    wanted, queue = set(only), list(only)
    while queue:
        for binding in bindings.get(queue.pop(), {}).values():
            if binding.server in registered and binding.server not in wanted:
                wanted.add(binding.server)
                queue.append(binding.server)

    sources: dict[str, tuple[Source, str]] = {}
    failed: dict[str, str] = {}
    configs: dict[str, SourceConfig] = {}
    for name, src in sorted(registered.items()):
        if only and name not in wanted:
            continue
        configs[name] = _source_config(src, bindings.get(name, {}))
        if name in (leave or {}):
            failed[name] = (leave or {})[name]
            continue
        try:
            sources[name] = (src, vcs.head(src))
        except (RuntimeError, OSError) as exc:
            failed[name] = f"cannot read its latest commit ({exc})"
    pinned = {name: found for name, at in sources.items() if (found := vcs.submodules(*at))}
    commits = {commit for found in pinned.values() for commit in found.values()}
    for name in sorted(set(registered) - set(sources) - set(failed) - set(leave or {})) if commits else ():
        with suppress(RuntimeError, OSError):  # `only` did not ask for it
            if (commit := vcs.head(registered[name])) in commits:
                sources[name], configs[name] = (registered[name], commit), _source_config(registered[name], bindings.get(name, {}))
    submodules = {name: _submodules(found, sources, vcs) for name, found in pinned.items()}
    return MapPlan(sources, MapConfig(sources=configs), frozenset(reviewed), failed, submodules)


def _submodules(pinned: Mapping[str, str], sources: Pinned, vcs: VersionControl) -> Submodules:
    """`pinned`: folder -> commit. A source is the submodule when it is read at that very commit, whatever its name."""
    read: dict[str, str] = {}
    for folder, commit in sorted(pinned.items()):
        for name, (src, at) in sorted(sources.items()):
            if at == commit:
                read.setdefault("/".join(filter(None, (folder, vcs.prefix(src)))), name)
    here = {at for _, at in sources.values()}
    return Submodules(read, tuple(sorted(folder for folder, commit in pinned.items() if commit not in here)))


class _Translator:
    def __init__(
        self,
        found: RouteMap,
        plan: MapPlan,
        readers: Sequence[RouteMapReader],
        fallback_ok: Mapping[str, str],
        pinned: Mapping[str, str],
        callers: Sequence[CallReader] = (),
        inputs: Mapping[str, Mapping[str, str]] | None = None,
        leads_to: Mapping[str, set[str]] | None = None,
    ) -> None:
        self.found, self.plan, self.readers = found, plan, readers
        self.callers, self.inputs = callers, inputs or {}
        self.inside: dict[str, CallCount] = {}
        self.defined: dict[tuple[str, str], tuple[CodePlace, ...]] = {}
        self.unplaced: set[str] = set()
        self.declared: dict[tuple[str, str], tuple[CodePlace, ...]] = {}
        self.called: dict[str, tuple[list[MapCall], list[MapGap]]] = {}
        self.nameless = {(one.repo, *one.at): one for one in found.nameless}
        self.open_calls: dict[str, list[OpenCall]] = {}
        self.failed = dict(plan.failed)
        self.coverage: dict[str, dict[str, str]] = {}
        self.methods: dict[str, dict[str, str]] = {}
        self.unread: dict[str, dict[str, str]] = {name: {} for name in plan.sources}  # file -> reason
        self.broken = {(item.repo, item.file, *item.span) for item in found.unread if item.span[0]}
        for item in found.unread:
            if not item.span[0] and (item.reason in NOT_READ or item.reason.startswith("parse_error")):
                self.unread[item.repo][item.file] = item.reason
        for health in found.health:
            if health.status == "empty":
                self.failed[health.repo] = f"text search finds {health.sites} {health.side} sites, none was read"
        self.other_code = {item.repo for item in found.unread if language_without_reader(item.file)}  # sources with code that no reader understands
        self.uses: dict[str, list[ServerUse]] = {name: [] for name in plan.sources}
        for use in found.servers:
            self.uses[use.source].append(use)
        for name in plan.sources:
            self._cover(name)
            if name in found.facts:
                self._cover_calls(name)
            uses = self.uses[name]
            # Rows of a server in another version are its rows, not the parser's: no reason covers them.
            other = [server_problem(u, pinned) for u in uses if u.state == "used"]
            if any(other):
                self.failed.setdefault(name, "; ".join(filter(None, other)))
            if {"parse", "mixed"} & set(self.methods[name].values()):
                uncovered = [u for u in uses if u.state != "used" and not _fallback_reason(fallback_ok, name, u.language)]
                no_server_ok = bool(fallback_ok.get(name))
                if uncovered or (not uses and not no_server_ok):
                    why = "; ".join(server_problem(u, {}) for u in uncovered)
                    missing_key = f"{name}.{uncovered[0].language}" if len(uses) > 1 and uncovered else name
                    self.failed.setdefault(
                        name,
                        f"{why or 'no language server reads its framework, only parsing'}; to accept parsing instead, "
                        f'give a reason in kb.toml: [fallback_ok] "{missing_key}" = "<why>"' if "." in missing_key else
                        f"{why or 'no language server reads its framework, only parsing'}; to accept parsing instead, "
                        f'give a reason in kb.toml: [fallback_ok] {missing_key} = "<why>"',
                    )
        self._hold(leads_to or {})

    def _sides(self, file: str) -> set[str]:
        return {r.side for r in self.readers if r.language(file) is not None}

    def _cover(self, name: str) -> None:
        low = {h.side for h in self.found.health if h.repo == name and h.status == "low"}
        broken = {file for repo, file, _, _ in self.broken if repo == name}
        unread = {side for file in self.unread[name].keys() | broken for side in self._sides(file)}
        gaps = {g.side for g in self.found.gaps if g.repo == name}
        read = self.found.read_by.get(name, {})
        seen = {
            "call": "call" in unread or any(read.get(r.name) for r in self.readers if r.side == "call"),
            # Server code without one recognised route may use a framework that is not read.
            "route": "route" in gaps or any(r.repo == name for r in self.found.routes),
        }
        other = {r.side for r in self.readers} if name in self.other_code else set()
        lost = other | {r.side for r in self.readers for u in self.uses[name] if u.state != "used" and u.language in r.servers}
        incomplete = {
            "call": low | unread | lost | ({"call"} if "import" in gaps else set()), "route": low | unread | lost | gaps,
        }
        missed = {m.does for m in self.found.libraries.get(name, Libraries()).missing}
        incomplete["call"] |= {"call"} if "http" in missed else set()
        incomplete["route"] |= {"route"} if "routes" in missed else set()
        incomplete["route"] |= {"route"} if name in self.found.programs or name in self.found.left else set()
        # The screens of an app say nothing of a server in the same source.
        incomplete["route"] |= set() if any(r.repo == name and r.verb != SCREEN for r in self.found.routes) else {"route"}
        self.coverage[name], self.methods[name] = {}, {}
        for side, kind in _KIND_OF_SIDE.items():
            partial = side in incomplete[side]
            self.coverage[name][kind] = "none" if not seen[side] else "partial" if partial else "full"
            self.methods[name][kind] = self._method(name, side, seen[side])

    def _method(self, name: str, side: str, seen: bool) -> str:
        ways: set[str] = set()
        for reader in (r for r in self.readers if r.side == side and r.servers):
            states = {u.state for u in self.uses[name] if u.language in reader.servers}
            ways |= {"server" if state == "used" else "parse" for state in states}
            if not states and self.found.read_by.get(name, {}).get(reader.name) and self._found_any(name, reader):
                ways.add("parse")
        if ways == {"server", "parse"}:
            return "mixed"
        return "parse" if "parse" in ways else "server" if ways and seen else "none"

    def _cover_calls(self, name: str) -> None:
        facts = self.found.facts[name]
        self.called[name] = self._inside(name)
        ways = {
            "server" if u.state == "used" else "parse"
            for r in self.callers for u in self.uses[name] if u.language == r.server and self._read(name, r)
        }
        seen = any(f.refs or f.symbols for files in facts.values() for f in files)
        broken = any(f.error or f.broken for files in facts.values() for f in files)
        partial = name in self.other_code or broken or "parse" in ways or bool(self.inside[name].uncertain)
        self.coverage[name][_CALLS] = "partial" if partial else "full" if seen else "none"
        self.methods[name][_CALLS] = "mixed" if len(ways) == 2 else next(iter(ways), "none")

    def _read(self, name: str, reader: CallReader) -> int:
        return self.found.read_by.get(name, {}).get(reader.name, 0) or any(
            u.language == reader.server and u.state != "used" for u in self.uses[name])

    def _define(
        self, name: str, facts: Sequence[FileFacts], into: dict[tuple[str, str], tuple[CodePlace, ...]]
    ) -> dict[tuple[str, str], CodePlace]:
        """The definitions of these files by (path, name), also noted per file in `into`."""
        places: dict[tuple[str, str], CodePlace] = {}
        for item in facts:
            for s in one_per_name(item.symbols):  # a name defined twice (overloads) is one place
                places.setdefault((item.path, s.qualname), CodePlace(
                    name, item.path, s.qualname, s.line, s.line_end, "function" if s.kind == "method" else s.kind, s.doc, s.signature))
        by_file: dict[str, list[CodePlace]] = {f.path: [] for f in facts}
        for (path, _), place in places.items():
            by_file[path].append(place)
        into.update({(name, path): tuple(found) for path, found in by_file.items()})
        return places

    def _file(self, name: str, path: str) -> tuple[str, str]:
        """(source, path in it) of a file as the source `name` finds it: in a submodule it is a file of another source."""
        read = self.plan.submodules.get(name, Submodules()).read
        folder = max((f for f in read if path.startswith(f"{f}/")), key=len, default="")
        return (read[folder], path[len(folder) + 1:]) if folder else (name, path)

    def _in_submodules(self, name: str) -> dict[tuple[str, str], CodePlace]:
        """The definitions that the source finds in its submodules, by (path in this source, name)."""
        found = {}
        for at, place in self._define(name, [f for f in self.found.beside.get(name, ()) if not f.error], {}).items():
            source, path = self._file(name, place.path)
            found[at] = replace(place, source=source, path=path)
        return found

    def _place_of(self, one: Nameless) -> CodePlace | None:
        """The function without a name as a definition."""
        return self._definition(one.repo, one.file, one.name, one.lines) if one.named else CodePlace(one.repo, one.file, one.name, *one.lines)

    def _handler_around(self, name: str, path: str, ref: RefFact) -> CodePlace | None:
        """The innermost function around a call that is given to a route and has no name in the code."""
        found = next((one for at in reversed(ref.nameless) if (one := self.nameless.get((name, path, *at)))), None)
        return self._place_of(found) if found else None

    def _written_in(self, repo: str, file: str, function: str, function_lines: tuple[int, int], first: int, last: int) -> CodePlace:
        """The definition around a request or a message; outside all of them the only handler without a name that holds its lines."""
        holds = [one for one in self.found.nameless if not function and (one.repo, one.file) == (repo, file) and one.lines[0] <= first and last <= one.lines[1]]
        return (self._place_of(holds[0]) if len(holds) == 1 else None) or self._place(repo, file, function, function_lines)

    def _inside(self, name: str) -> tuple[list[MapCall], list[MapGap]]:
        """The calls and implementations of one source, and gaps for the unresolved ones."""
        count = self.inside[name] = CallCount()
        facts = [f for files in self.found.facts[name].values() for f in files if not f.error]
        places = self._define(name, facts, self.defined) | self._in_submodules(name)

        named: dict[str, list[CodePlace]] = {}
        for (_, qualname), place in sorted(places.items()):
            named.setdefault(last(qualname), []).append(place)

        def around(path: str, qualname: str) -> CodePlace:
            """The definition a statement is in; an anonymous class or an object has no place of its own."""
            while qualname and (path, qualname) not in places:
                qualname = above(qualname)
            return places[(path, qualname)] if qualname else self._place(name, path)

        calls: list[MapCall] = []
        gaps: list[MapGap] = []
        unsure: list[tuple[str, int, int]] = []
        choices: dict[tuple[CodePlace, int, int, str], list[OpenCall]] = {}
        lost: list[tuple[str, int, int]] = []  # open uses of components
        for reader, item in [(r, f) for r in self.callers for f in self.found.facts[name].get(r.name, ()) if not f.error]:
            count.read += item.calls_read
            count.by_server += item.outside_by_server
            count.by_receiver += item.outside_by_receiver
            count.components_outside += item.components_outside
            if item.unaccounted:
                count.unaccounted[item.path] = count.unaccounted.get(item.path, 0) + item.unaccounted
            for ref in item.refs:
                target = places.get(ref.target) if ref.target else None
                component = ref.rel == USES_COMPONENT
                if (component or ref.rel == "imports") and ref.target and not ref.target[1]:  # a component or asset that is a whole file
                    target = self._place(*self._file(name, ref.target[0]))
                if component and target is None:
                    if ref.target is None and ref.reason == _OTHER_PLACE:
                        count.components_outside += 1
                    else:  # no model is asked about these
                        count.components_open += 1
                        lost.append((item.path, ref.line, ref.line_end))
                    continue
                if target is None:
                    if ref.target is None and ref.reason == _OTHER_PLACE:
                        count.outside += 1
                    else:
                        count.uncertain += 1
                        unsure.append((item.path, ref.line, ref.line_end))
                        if ref.reason not in _NOTHING_TO_OFFER:
                            at = self._handler_around(name, item.path, ref) or around(item.path, ref.from_qualname)
                            among = [places[t] for t in ref.among if t in places] if ref.among else [
                                p for p in named.get(ref.name, ()) if reader.language(p.path) is not None]
                            if not is_test_file(item.path):
                                among = [p for p in among if not is_test_file(p.path)]
                            if any(p.source != name for p in among):
                                among = []  # a relation into another source is drawn when it is certain, never by choice
                            choices.setdefault((at, ref.line, ref.line_end, ref.name), []).append(OpenCall(
                                at, ref.line, ref.line_end, ref.name, tuple(p for p in among if p != at),
                                tool=f"{reader.name}@{reader.version}"))
                    continue
                handler = self._handler_around(name, item.path, ref)
                source = handler or around(item.path, ref.from_qualname)
                count.certain += ref.rel == _CALLS and ref.exact
                count.uncertain += ref.rel == _CALLS and not ref.exact
                count.components_linked += component
                if source == target:  # a component that shows itself is repeated in the same way
                    count.repeated += not component and ref.exact
                    continue
                candidates = tuple(places[t].node_id for t in ref.among if t in places)
                calls.append(MapCall(_REL_OF_FACT[ref.rel], source, target, ref.line, ref.line_end, ref.name,
                                     ref.exact, ref.copy, candidates))
                if ref.rel == _CALLS and ref.nameless and not source.qualname and not is_test_file(item.path):  # who runs the tests starts a test
                    gaps.append(MapGap(source, ref.line, ref.line_end, _CALLER, CALLER_UNKNOWN, _CALLS, raw=ref.name, candidates=(target.node_id,),
                                       tool=f"{reader.name}@{reader.version}"))
        # Two calls of one name in one statement cannot be told apart later: nobody is asked about them.
        self.open_calls[name] = [c[0] for c in choices.values() if len(c) == 1 and c[0].candidates]
        count.choice = len(self.open_calls[name])
        readers = " ".join(sorted(f"{r.name}@{r.version}" for r in self.callers if self.found.read_by[name].get(r.name)))
        for open_places, kind, reason, rel in (
            (unsure, _CALLS, "call-unresolved", _CALLS), (lost, _COMPONENTS, "component-unresolved", USES_COMPONENT)
        ):
            if open_places:
                path, line, line_end = min(open_places)
                gaps.append(MapGap(
                    self._place(name, path), line, line_end, kind, reason, rel, waits=len(open_places), tool=readers,
                    per_source=True, places=tuple(sorted(open_places)),
                ))
        calls.sort(key=lambda c: (c.src.path, c.line, c.line_end, c.rel, c.src.qualname, c.dst.path, c.dst.qualname))
        return calls, gaps

    def _found_any(self, name: str, reader: RouteMapReader) -> bool:
        places = [(r.repo, r.file) for r in self.found.routes if not r.read_by]
        places += [(g.repo, g.file) for g in self.found.gaps if g.side == "route" and not g.read_by]
        return reader.side == "call" or any(repo == name and reader.language(file) for repo, file in places)

    def _tool(self, file: str, side: str) -> str:
        return next((f"{r.name}@{r.version}" for r in self.readers if r.side == side and r.language(file)), "")

    def _definition(self, repo: str, file: str, function: str, lines: tuple[int, int]) -> CodePlace | None:
        """The definition that a reader means by a name without types: the only one of that name, else the one whose lines
        hold the line. None: there are several and no line tells which."""
        given = CodePlace(repo, file, function, *(lines if function else (1, 1)))
        known = self.defined.get((repo, file)) or self.declared.get((repo, file), ())
        found = [p for p in known if function and without_types(p.qualname) == function]
        if function and not found:  # a reader that does not know what stands around the class
            found = [p for p in known if without_types(p.qualname).endswith(f".{function}") and p.line <= lines[0] <= p.line_end]
        if len(found) > 1:
            found = [p for p in found if p.line <= lines[0] <= p.line_end]
            if len(found) != 1:
                self.unplaced.add(f"several definitions are named `{function}` in {repo}:{file} and line {lines[0]} is in none"
                                  " of them; what was read there is not tied to one")
                return None
        if not found or found[0].qualname == function:
            return given
        return replace(given, qualname=found[0].qualname)

    def _place(self, repo: str, file: str, function: str = "", lines: tuple[int, int] = (1, 1)) -> CodePlace:
        """The definition, or the file when there is no telling which one is meant."""
        return self._definition(repo, file, function, lines) or CodePlace(repo, file, "", 1, 1)

    def _stored(self, candidates: Iterable[str]) -> tuple[str, ...]:
        """Without the routes of failed sources (`source:file:line`): nothing found there is stored."""
        return tuple(c for c in candidates if c.partition(":")[0] not in self.failed)[:MAX_CANDIDATES]

    def _hold(self, leads_to: Mapping[str, set[str]]) -> None:
        """Links into a source that was not read would be lost: their own source stays as it is too."""
        held = True
        while held:
            held = False
            for name in self.plan.sources:
                lost = sorted(leads_to.get(name, set()) & set(self.failed))
                if lost and name not in self.failed:
                    self.failed[name] = f"its stored calls lead to {', '.join(lost)}, which could not be read"
                    held = True

    def _call_gap(self, gap: Gap, reason: str, raw: str = "") -> MapGap:
        return MapGap(
            at=self._written_in(gap.repo, gap.file, gap.function, gap.function_lines, gap.line, max(gap.line, gap.line_end)),
            line=gap.line,
            line_end=max(gap.line, gap.line_end),
            kind="message" if gap.rel else "screen" if gap.verb == SCREEN else "http",
            reason=reason,
            rel=gap.rel or "requests",
            key=CallKey(gap.verb, gap.path, gap.base),
            raw=raw,
            candidates=self._stored(gap.candidates),
            tool=self._tool(gap.file, "call"),
        )

    def _calls(self) -> tuple[list[MapLink], list[MapGap]]:
        links: list[MapLink] = []
        gaps: list[MapGap] = []
        unbound: dict[tuple[str, str], list[Gap]] = {}
        for link in self.found.links:
            call, route = link.call, link.route
            if call.repo in self.failed:
                continue
            if route.repo in self.failed:
                missing = Gap(
                    "call", "", call.repo, call.file, call.line, call.verb, show_path(route.path), base=call.base,
                    line_end=call.line_end, function=call.function, function_lines=call.function_lines,
                )
                gaps.append(self._call_gap(missing, "target-not-indexed", route.repo))
                continue
            links.append(MapLink(
                caller=self._written_in(call.repo, call.file, call.function, call.function_lines, call.line, max(call.line, call.line_end)),
                line=call.line,
                line_end=max(call.line, call.line_end),
                server=route.repo,
                method=route.verb,
                template=show_path(route.path),
                exact=route.verb == SCREEN or (not route.read_by and (call.repo, call.base) in self.plan.reviewed),
                said=call.said,
            ))
        for gap in self.found.gaps:
            if gap.side != "call" or gap.repo in self.failed:
                continue
            if gap.reason == "unbound_base":
                unbound.setdefault((gap.repo, gap.base), []).append(gap)
            elif gap.rel:
                gaps.append(self._call_gap(gap, "queue-dynamic", gap.detail))
            elif gap.reason == "native_module":  # like a request to a server that is not read
                gaps.append(replace(self._call_gap(gap, "target-not-indexed", gap.detail), kind="native"))
            elif gap.reason in ("no_route", "verb_mismatch"):
                server = gap.detail
                known = server not in self.failed and self._routes_known(server, gap.verb)
                gaps.append(self._call_gap(gap, "no-route" if known else "target-not-indexed", server))
            else:
                reason = "route-ambiguous" if gap.reason == "ambiguous_route" else "url-dynamic"
                gaps.append(self._call_gap(gap, reason, gap.detail))
        for (repo, base), items in unbound.items():
            candidates = dict.fromkeys(c for item in items for c in item.candidates)
            gaps.append(replace(
                self._call_gap(items[0], "base-unbound"),
                at=self._place(repo, items[0].file),
                rel="binding",
                key=CallKey(base=base),
                candidates=self._stored(candidates),
                waits=len(items),
                places=tuple((g.file, g.line, max(g.line, g.line_end)) for g in items),
                per_source=True,
            ))
        return links, gaps

    def _routes_known(self, server: str, verb: str) -> bool:
        """Whether an address without a route is missing there, and not only unread."""
        if verb == SCREEN:
            return not any(g.repo == server and g.side == "route" and g.verb == SCREEN for g in self.found.gaps)
        return self.coverage.get(server, {}).get("routes") == "full"

    def _route_gap(
        self, repo: str, file: str, line: int, reason: str, *, key: CallKey, line_end: int | None = None,
        candidates: tuple[str, ...] = (), raw: str = "", rel: str = "route", route: str = "", read_by: str = "",
    ) -> MapGap:
        return MapGap(
            at=self._place(repo, file), line=line, line_end=line if line_end is None else line_end, kind="route", reason=reason,
            rel=rel, key=key, raw=raw, candidates=candidates, route=route, tool=read_by or self._tool(file, "route"))

    def _routes(self) -> tuple[list[MapRoute], list[MapGap]]:
        routes: list[MapRoute] = []
        gaps: list[MapGap] = []
        same: dict[tuple[str, str, str], list[Route]] = {}
        for route in self.found.routes:
            if route.repo not in self.failed and not route.left:
                same.setdefault((route.repo, route.verb, show_path(route.path)), []).append(route)
        for (repo, verb, template), declared in same.items():
            first, key = declared[0], CallKey(verb, template)
            start, end = first.lines if first.lines[0] else (first.line, first.line)
            if len(declared) > 1:
                where = tuple(f"{r.repo}:{r.file}:{r.line}" for r in declared[:MAX_CANDIDATES])
                gaps.append(self._route_gap(repo, first.file, start, "route-ambiguous", line_end=end, key=key, candidates=where, read_by=first.read_by))
                continue
            handler = None
            if first.handler_file:
                handler = self._definition(repo, first.handler_file, first.handler, first.handler_lines)
            before = [self._place_of(self.nameless[repo, *at]) for at in first.nameless]
            if first.handler == "closure" and before:
                handler = before.pop()
            for one in first.before:
                place = self._definition(repo, one.file, one.name, one.lines) if one.file else None
                before.append(place)
                if place is None:
                    gaps.append(self._route_gap(
                        repo, first.file, start, "handler-unresolved", line_end=end, key=key, raw=one.name,
                        rel="routes", route=f"{verb} {template}", read_by=first.read_by))
            routes.append(MapRoute(repo, verb, template, first.file, start, end, handler,
                                   exact=not first.read_by, environment=first.environment, settings=first.settings, read_by=first.read_by,
                                   before=tuple(place for place in before if place is not None and place != handler)))
            if handler is None and first.handler != "closure":
                gaps.append(self._route_gap(
                    repo, first.file, start, "handler-unresolved", line_end=end, key=key, raw=first.handler,
                    rel="routes", route=f"{verb} {template}", read_by=first.read_by,
                ))
        for gap in self.found.gaps:
            if gap.side != "route" or gap.repo in self.failed:
                continue
            reason = _ROUTE_REASONS.get(gap.reason, "path-not-literal")
            key = CallKey(gap.verb, gap.path)
            gaps.append(self._route_gap(gap.repo, gap.file, gap.line, reason, key=key, raw=gap.detail, read_by=gap.read_by,
                                        rel=gap.rel or "route", candidates=gap.candidates))
        return routes, gaps

    def _files(self) -> Iterable[MapGap]:
        """One gap per source and kind for the files that could not be read; a file is told once for its addresses, and once for the calls in it."""
        located = {(name, file) for name, file, _, _ in self.broken}
        for name, file, start, end in sorted(self.broken):
            if name in self.failed:
                continue
            sides = self._sides(file)
            side = next((side for side in _KIND_OF_SIDE if side in sides), "")
            if side:
                yield MapGap(
                    self._place(name, file), start, end, f"files-{side}", "parse-error",
                    "requests" if side == "call" else "route", tool=self._tool(file, side))
            if not sides or any(c.language(file) is not None for c in self.callers):
                yield MapGap(self._place(name, file), start, end, "files-calls", "parse-error", _CALLS)
        for name, files in self.unread.items():
            if name in self.failed:
                continue
            files = {path: why for path, why in files.items() if (name, path) not in located}
            told: set[str] = set()
            for side, kind in _KIND_OF_SIDE.items():
                # A sensitive file is never opened, not even to cite it.
                lost = sorted(f for f, why in files.items() if side in self._sides(f) and why != "sensitive_name" and f not in told)
                told.update(lost)
                if lost:
                    yield MapGap(
                        self._place(name, lost[0]), 1, 1, f"files-{side}", "parse-error",
                        "requests" if kind == "requests" else "route",
                        waits=len(lost), tool=self._tool(lost[0], side), per_source=True,
                        places=tuple((path, 1, 1) for path in lost),
                    )
            lost = sorted(f for f, why in files.items() if why != "sensitive_name" and (
                not self._sides(f) or any(c.language(f) is not None for c in self.callers)))
            if lost:  # who calls a function may stand in one of them
                yield MapGap(
                    self._place(name, lost[0]), 1, 1, "files-calls", "parse-error", _CALLS, waits=len(lost), per_source=True,
                    places=tuple((path, 1, 1) for path in lost),
                )

    def _servers(self) -> Iterable[MapGap]:
        """One gap per source and language server that should have read it and did not."""
        for name, uses in self.uses.items():
            for use in uses if name not in self.failed else ():
                if use.state == "used":
                    continue
                reader = next((r for r in self.readers if use.language in r.servers), None)
                caller = next((r for r in self.callers if use.language == r.server), None)
                files = self.found.first_file.get(name, {})
                file = files.get(reader.name, "") if reader else ""
                if not file and caller is not None and (file := files.get(caller.name, "")):
                    yield MapGap(
                        self._place(name, file), 1, 1, f"server-{use.language}", "no-analyzer", _CALLS,
                        raw=f"{use.server} {use.state}", tool=f"{caller.name}@{caller.version}", per_source=True,
                    )
                    continue
                if reader is not None and file:
                    yield MapGap(
                        self._place(name, file), 1, 1, f"server-{use.language}", "no-analyzer",
                        "requests" if reader.side == "call" else "route",
                        raw=f"{use.server} {use.state}", tool=self._tool(file, reader.side), per_source=True,
                    )

    def _into_submodules(self) -> Iterable[MapGap]:
        """One gap per source and submodule that it uses and that is not here: no source reads it, or that source failed."""
        waiting = {(name, folder): sorted(at) for name, found in self.found.into_unread.items() for folder, at in found.items()}
        for name, (calls, _) in self.called.items():
            for folder, source in self.plan.submodules.get(name, Submodules()).read.items():
                if source in self.failed and (lost := sorted((c.src.path, c.line) for c in calls if c.dst.source == source)):
                    waiting[name, folder] = lost
        for (name, folder), at in waiting.items():
            if name not in self.failed:
                path, line = at[0]
                yield MapGap(self._place(name, path), line, line, SUBMODULE, "target-not-indexed", _CALLS, raw=folder,
                             waits=len(at), per_source=True, places=tuple((p, n, n) for p, n in at))

    def _libraries(self) -> Iterable[MapGap]:
        """One gap per source and library that it uses and no reader reads."""
        for name, libraries in self.found.libraries.items():
            for item in libraries.missing if name not in self.failed else ():
                yield MapGap(
                    CodePlace(name, item.path, "", item.line, item.line), item.line, item.line, "library", "library-unread",
                    _REL_OF_LIBRARY[item.does], raw=item.name, waits=max(item.files, 1), per_source=True,
                    places=tuple((p, n, n) for p, n in item.places),
                )

    def _programs(self) -> Iterable[MapGap]:
        """One gap per source that a program which is not ours could not read to the end."""
        for name, read in self.found.programs.items():
            if read.not_read and name not in self.failed:
                yield MapGap(self._place(name, read.file), 1, 1, "program", "parse-error", "route", raw=read.program, tool=read.program, per_source=True)

    def _analyzers(self, name: str) -> dict[str, str]:
        read = self.found.read_by.get(name, {})
        found = {r.name: r.version if read.get(r.name) else "" for r in self.readers}
        by = {r.read_by.rpartition(" ")[2] for r in self.found.routes if r.repo == name and r.left}  # its version then
        found[NOIR] = self.found.programs[name].version if name in self.found.programs else max(by, default="")
        if name in self.found.facts:  # else what read the calls earlier stays listed, its servers too
            found |= {r.name: r.version if read.get(r.name) else "" for r in self.callers}
            found |= {f"{SERVER}{server}": "" for r in self.readers for server in r.servers}
            found |= {f"{SERVER}{r.server}": "" for r in self.callers}
        return found | {f"{SERVER}{u.server}": u.version for u in self.uses[name] if u.state == "used"}

    def _called_files(self, name: str) -> frozenset[str] | None:
        if name not in self.found.facts:
            return None
        return frozenset(f.path for files in self.found.facts[name].values() for f in files if not f.error)

    def _index_inputs(self, name: str) -> dict[str, str]:
        facts = self.found.facts.get(name, {})
        places = list(self.found.excluded.get(name, ()))
        places.extend(("receiver", f.path, line) for files in facts.values() for f in files for line in f.receiver_lines)
        given = {k: v for k, v in self.inputs.get(name, {}).items() if k != _CALLS or name in self.found.facts}
        return given | exclusion_entries(places)

    def translate(self) -> Translated:
        for name, facts in self.found.declared.items():  # first: routes and requests are named by these
            self._define(name, facts, self.declared)
        links, call_gaps = self._calls()
        routes, route_gaps = self._routes()
        gaps = [*call_gaps, *route_gaps, *self._files(), *self._servers(), *self._libraries(), *self._programs(), *self._into_submodules()]
        gaps += [g for name, (_, found) in self.called.items() if name not in self.failed for g in found]
        gaps.sort(key=lambda g: (g.at.source, g.at.path, g.line, g.kind, g.reason, g.key.method, g.key.path))
        read = [name for name in self.plan.sources if name not in self.failed]
        indexes = tuple(
            SourceIndex(
                source=name,
                commit=self.plan.sources[name][1],
                analyzers=self._analyzers(name),
                coverage=self.coverage[name],
                unread=frozenset(self.unread[name]),
                methods=self.methods[name],
                called=self._called_files(name),
                unaccounted=self.inside[name].unaccounted if name in self.inside else None,
                inputs=self._index_inputs(name),
            )
            for name in read
        )
        open_calls = tuple(c for name, found in self.open_calls.items() if name not in self.failed for c in found)
        uses = tuple(
            MapUse(u.rel, self._written_in(u.repo, u.file, u.function, u.function_lines, u.line, max(u.line, u.line_end)), u.line, max(u.line, u.line_end),
                   u.type, u.owner, u.name, u.attrs)
            for u in self.found.uses if u.repo not in self.failed
        )
        screens = tuple(
            MapScreen(s.repo, s.file, s.line, s.line_end, s.titles, s.buttons) for s in self.found.screens if s.repo not in self.failed
        )
        calls = sum(self.found.calls.get(name, 0) for name in read)
        accounted = len(links) + sum(g.waits for g in gaps if g.kind in ("http", "message", "screen", "native"))
        inside = tuple(c for name, (found, _) in self.called.items() if name not in self.failed
                       for c in found if c.dst.source not in self.failed)
        # The rows of a source that failed stay as they are, so nothing read of it is handed on.
        defined, declared = ({at: found for at, found in places.items() if at[0] not in self.failed} for places in (self.defined, self.declared))
        return Translated(
            CodeMap(indexes, tuple(routes), tuple(links), tuple(gaps), inside, uses, open_calls, screens, defined, tuple(sorted(self.unplaced)), declared,
                    {name: files for name, files in self.found.left.items() if name not in self.failed}),
            self.failed, calls, accounted,
            self.inside,
        )


def _fallback_reason(fallback_ok: Mapping[str, str], source: str, language: str = "") -> str:
    """Return a per-reader `[fallback_ok]` reason (`<source>.<language>`) or the source-level reason."""
    if language and (scoped := fallback_ok.get(f"{source}.{language}")):
        return scoped
    return fallback_ok.get(source, "")


def translate(
    found: RouteMap,
    plan: MapPlan,
    readers: Sequence[RouteMapReader],
    fallback_ok: Mapping[str, str],
    pinned: Mapping[str, str] | None = None,
    callers: Sequence[CallReader] = (),
    inputs: Mapping[str, Mapping[str, str]] | None = None,
    leads_to: Mapping[str, set[str]] | None = None,
) -> Translated:
    """Turn what the readers found into the rows' input; nothing of a failed source is in it.
    `leads_to`: source -> the others that its stored links lead to."""
    return _Translator(found, plan, readers, fallback_ok, pinned or {}, callers, inputs, leads_to).translate()


def stored_targets(rows: Rows) -> dict[str, set[str]]:
    """source -> the other sources that its stored requests, and its calls into submodules, lead to."""
    first = {str(e["row_key"]): str(e["source"]) for e in rows.table("evidence") if int(e["seq"]) == 1}
    found: dict[str, set[str]] = {}
    for edge in rows.table("edge"):
        ends = first.get(row_key_for_row("edge", edge)), first.get(f"node:{edge['dst']}")
        if edge["rel"] in _LEADS_OUT and all(ends) and ends[0] != ends[1]:
            found.setdefault(str(ends[0]), set()).add(str(ends[1]))
    return found


def _inputs(
    plan: MapPlan, trees: Mapping[str, str], readers: Sequence[RouteMapReader], callers: Sequence[CallReader],
    pinned: Mapping[str, str], pack: Pack, scan: LibraryScan | None = None, program: RouteProgram | None = None,
    extra: bool = False,
) -> dict[str, dict[str, str]]:
    """For each source a hash of everything besides its own files that its rows depend on.

    Requests and routes: the readers and servers, the content of every source of the run (a call
    is joined to another source's route), all bindings and settings. Calls: readers and servers, and
    the submodules of the source.
    """

    def digest(*parts: object) -> str:
        return hashlib.sha256(canonical_json(parts).encode("utf-8")).hexdigest()[:12]

    def tools(items: Iterable[tuple[str, str, Sequence[str]]]) -> list[list[str]]:
        return sorted([name, version, *(f"{s}@{pinned.get(s, '')}" for s in servers)] for name, version, servers in items)

    config = {
        name: [c.prefix, dict(c.file_prefixes), {b: [t.server, t.prefix, (name, b) in plan.reviewed] for b, t in c.bindings.items()}]
        for name, c in plan.config.sources.items()
    }
    routes = digest(tools((r.name, r.version, r.servers) for r in readers), dict(trees), config, *([] if holds_schedules(pack) else ["no schedules"]),
                    *([scan.version] if scan else []), *([[program.name, program.version]] if program else []),
                    *([["route-relations", sorted({"guards", "same_value", "references"} & pack.rels.keys())]] if extra else []))
    calls = ["receiver locations", tools((r.name, r.version, (r.server,)) for r in callers), *([] if holds_components(pack) else ["no components"]),
             *(["signatures"] if stores(pack) else [])]

    def of_submodules(name: str) -> list[object]:
        parts = plan.submodules.get(name)
        return [[[folder, part, trees.get(part, "")] for folder, part in parts.read.items()], parts.unread] if parts else []

    return {
        name: {"map": routes, **({_CALLS: digest(*calls, src.kind, *of_submodules(name))} if callers else {})}
        for name, (src, _) in plan.sources.items()
    }


def draw_map(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack, check_rows: RowChecker,
    vcs: VersionControl,
    adapter: EvidenceAdapter,
    tree_at: Callable[[Pinned], SourceTree],
    readers: tuple[RouteMapReader, ...],
    *,
    kb_dir: str,
    dump_dir: str,
    only: Sequence[str] = (),
    fallback_ok: Mapping[str, str] | None = None,
    servers: Servers | None = None,
    pinned: Mapping[str, str] | None = None,
    callers: tuple[CallReader, ...] = (),
    full: bool = False,
    dry_run: bool = False,
    readings: Readings | None = None,
    leave: Mapping[str, str] | None = None,
    scan: LibraryScan | None = None,
    program: RouteProgram | None = None,
    source_bindings: Mapping[str, Mapping[str, Binding]] | None = None,
    timer: Callable[[], float] | None = None,
    extras: ExtraMap | None = None,
    extra_files: Wants | None = None,
) -> DrawOutcome:
    """Read the sources and store their map. What is stored already and would come out the same is
    not read again: a source's calls, and everything when no source of the run changed (`full` reads all).
    `leave`: sources not to open, with the reason."""
    with codec.look(dump_dir) as look:
        rows = look.everything()
    try:
        plan = plan_map(rows, pack, vcs, fs, kb_dir, only, leave, source_bindings)
    except ValueError as exc:
        return DrawOutcome(MapOutcome(ok=False, errors=(str(exc),)))
    trees = {name: vcs.blob_sha(src, commit, "") for name, (src, commit) in plan.sources.items()}
    inputs = _inputs(plan, trees, readers, callers, pinned or {}, pack, scan, program, extras is not None)
    nested = {name: vcs.has_nested(src, commit) for name, (src, commit) in plan.sources.items()}
    # A source that cannot be read now is no change for the others: they were joined to what it held last.
    last = {n: tree for n in plan.failed if (tree := indexed_tree(rows, n))}
    before = _inputs(plan, {**trees, **last}, readers, callers, pinned or {}, pack, scan, program, extras is not None) if last else inputs
    same = {n for n in trees if not full and any(up_to_date(rows, n, trees[n], i[n], nested[n]) for i in (inputs, before))}
    if trees and same == set(trees):
        return DrawOutcome(stored_counts(rows), plan.failed, unchanged=tuple(sorted(same)))
    kept = {n for n in trees if not full and callers and up_to_date(rows, n, trees[n], {_CALLS: inputs[n][_CALLS]}, nested[n])}
    found = build_route_map(
        [(name, "") for name in plan.sources], tree_at(plan.sources), readers, plan.config, servers,
        callers, set(trees) - kept,
        Shelf(readings, pinned or {}, full) if readings is not None and servers is not None else None,
        scan, plan.submodules, program, routes_before(rows_of_program(rows, {n: vcs.list_files(*plan.sources[n]) for n in trees})),
        timer=timer, extras=extras, extra_files=extra_files,
    )
    found.servers = [use for use in found.servers if use.language]
    if program and any(read.problem for read in found.programs.values()):  # the next run is to ask it again
        without = _inputs(plan, trees, readers, callers, pinned or {}, pack, scan, extra=extras is not None)
        inputs = {n: without[n] if n in found.programs and found.programs[n].problem else given for n, given in inputs.items()}
    drawn = translate(found, plan, readers, fallback_ok or {}, pinned, callers, inputs, stored_targets(rows))
    if not drawn.balanced:
        error = f"{drawn.calls} calls were read, but {drawn.accounted} are linked or listed as gaps; nothing was written"
        return DrawOutcome(MapOutcome(ok=False, errors=(error,)), drawn.failed, found, drawn.calls)
    if not drawn.map.indexes:
        return DrawOutcome(MapOutcome(ok=False), drawn.failed, found)
    drawn = replace(drawn, map=_extra_map(drawn.map, found, pack))
    write_started = timer() if timer is not None else 0.0
    written = write_map(
        fs, codec, pack, check_rows, vcs, adapter, drawn.map, kb_dir=kb_dir, dump_dir=dump_dir, dry_run=dry_run
    )
    if written.ok and not written.refused and not dry_run and extras is not None:
        written = _store_route_extras(codec, dump_dir, pack, check_rows, found, drawn.map, written)
    write_s = round(max(0.0, timer() - write_started), 3) if timer is not None else 0.0
    timings = {name: {**parts, "write": write_s} for name, parts in found.timings.items()}
    gaps_by_source = dict(sorted(Counter(g.at.source for g in drawn.map.gaps).items()))
    if written.ok and not written.refused and not dry_run:
        by_source: dict[str, dict[str, OpenCall]] = {n: {} for n in found.facts if n not in drawn.failed}
        for key, call in written.open_calls.items():
            by_source[call.at.source][key] = call
        lists = {n: OpenCalls(plan.sources[n][1], trees[n], inputs[n][_CALLS], calls) for n, calls in by_source.items()}
        registered = [str(s["name"]) for s in own_sources(rows.table("source"))]
        save_open_calls(fs, kb_dir, lists, registered)
        save_requests(fs, kb_dir, {n: Requests(
            trees[n], tuple(c for c in found.requests if c.repo == n), tuple(p for p in found.prefixes if p.repo == n),
        ) for n in plan.sources if n not in drawn.failed}, registered)
    return DrawOutcome(written, drawn.failed, found, drawn.calls, drawn.inside, tuple(sorted(kept)), timings, gaps_by_source)


def _extra_map(mapped: CodeMap, found: RouteMap, pack: Pack) -> CodeMap:
    joined = {(link.call.repo, link.call.file, link.call.line) for link in found.links}
    uses = []
    for use in mapped.uses:
        if use.type == "external_system" or use.rel in {"publishes", "consumes"}:
            spec = pack.rels.get(use.rel)
            if use.type not in pack.node_types or spec is None or not spec.allows(use.src.kind if use.src.qualname else "module", use.type):
                continue
        if use.type != "external_system" or (use.src.source, use.src.path, use.line) not in joined:
            uses.append(use)
    extra = []
    indexed = {i.source for i in mapped.indexes}
    if "module" in pack.node_types and (spec := pack.rels.get("same_value")) and spec.allows("module", "module"):
        for repo, left, one, right, other, same in found.copied:
            if same and repo in indexed:
                extra.append(MapCall("same_value", CodePlace(repo, left, "", one, one), CodePlace(repo, right, "", other, other),
                                     one, one, copy=(left, one)))
    return replace(mapped, uses=tuple(uses), calls=(*mapped.calls, *extra))


def _route_changes(rows: Rows, pack: Pack, found: RouteMap, indexed: set[str]) -> list[Change]:
    proof = evidence_by_key(rows)
    reviewed = {r["row_key"] for r in rows.table("review")}
    nodes = {row["id"]: row for row in rows.table("node")}
    changes: list[Change] = []
    for edge in rows.table("edge"):
        if edge["rel"] not in {"routes", "requests"} or edge["origin"] != "extract":
            continue
        key = row_key_for_row("edge", edge)
        for evidence in proof.get(key, []):
            source = evidence["source"]
            if source not in indexed or evidence["seq"] != 1:
                continue
            at = json.loads(evidence["locator_json"])
            if edge["rel"] == "routes" and at.get(BEFORE) and (spec := pack.rels.get("guards")):
                start, end = nodes[edge["dst"]], nodes[edge["src"]]
                if spec.allows(start["type"], end["type"]):
                    guard = {**edge, "src": start["id"], "dst": end["id"], "rel": "guards"}
                    guard_key = row_key_for_row("edge", guard)
                    if rows.get("edge", (guard["src"], guard["rel"], guard["dst"])) is None:
                        changes.extend((Change("upsert", "edge", guard), Change("upsert", "evidence", {**evidence, "row_key": guard_key})))
            elif edge["rel"] == "requests" and key not in reviewed and edge["confidence"] != "confirmed" and (
                source, at.get("path"), at.get("line")
            ) in found.waits:
                value = found.waits[source, at["path"], at["line"]]
                if at.get("waits") != value:
                    changes.append(Change("upsert", "evidence", {**evidence, "locator_json": canonical_json({**at, "waits": value})}))
    return changes


def _store_route_extras(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, found: RouteMap, mapped: CodeMap, outcome: MapOutcome,
) -> MapOutcome:
    if "guards" not in pack.rels and not found.waits:
        return outcome
    with codec.look(dump_dir) as look:
        rows, mark = look.everything(), look.mark()
    changes = _route_changes(rows, pack, found, {index.source for index in mapped.indexes})
    if not changes:
        return outcome
    updated, result = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
    if not result.ok:
        return replace(outcome, ok=False, errors=(result.error,))
    with codec.change(dump_dir) as unit:
        unit.become(updated, of=mark)
        refused = unit.keep()
    return replace(outcome, refused=(*outcome.refused, *refused))
