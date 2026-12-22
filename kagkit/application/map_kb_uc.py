"""Draw the map of the sources registered in a KB: plan, read, translate, write.

A source is stored only when it was read. One that could not be read, where a text search finds
sites the reader did not, or that was read by parsing without a reason in `kb.toml` (its language
server is missing, failed or was not asked), keeps its stored rows and gets no new index.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from kagkit.application.code_rows import resolve_source
from kagkit.application.index_uc import SERVER
from kagkit.application.map_uc import RouteMap, build_route_map, server_problem
from kagkit.application.map_write_uc import MapOutcome, write_map
from kagkit.domain.code_map import CallKey, CodeMap, CodePlace, MapGap, MapLink, MapRoute, SourceIndex
from kagkit.domain.model import Rows, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.route_map import Binding, Gap, MapConfig, Route, SourceConfig, show_path
from kagkit.domain.writer_rules import attrs_of
from kagkit.ports.lsp import Servers, ServerUse
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS
from kagkit.ports.route_map import RouteMapReader, SourceTree

Pinned = Mapping[str, tuple[Source, str]]  # source name -> (source, the one commit this run reads)

_MAX_CANDIDATES = 20
_KIND_OF_SIDE = {"call": "requests", "route": "routes"}
# Files a reader wanted and could not have; other skipped files are left out on purpose.
_NOT_READ = frozenset({"not_utf8", "too_large", "unreadable_file", "sensitive_name"})
# Reader reason -> gap reason of the pack. Every other call reason is `url-dynamic`, every other
# route reason `path-not-literal`.
_ROUTE_REASONS = {
    "handler_unresolved": "handler-unresolved",
    "not_a_controller": "handler-unresolved",
    "openapi_spec_not_read": "parse-error",
}


@dataclass(frozen=True)
class MapPlan:
    sources: dict[str, tuple[Source, str]]
    config: MapConfig
    reviewed: frozenset[tuple[str, str]]  # (client, base) of the bindings that passed review
    failed: dict[str, str]  # source -> why it cannot be read


@dataclass(frozen=True)
class Translated:
    map: CodeMap
    failed: dict[str, str]
    calls: int = 0
    accounted: int = 0  # calls that ended as a link or in a gap

    @property
    def balanced(self) -> bool:
        return self.calls == self.accounted


@dataclass(frozen=True)
class DrawOutcome:
    written: MapOutcome
    failed: dict[str, str] = field(default_factory=dict)
    found: RouteMap = field(default_factory=RouteMap)
    calls: int = 0


def _source_config(src: Source, bindings: dict[str, Binding]) -> SourceConfig:
    """Reader settings of one source: `{"map": {"prefix": "...", "file_prefixes": {...}}}`."""
    raw = src.settings.get("map", {})
    prefix, files = (raw.get("prefix"), raw.get("file_prefixes", {})) if isinstance(raw, dict) else (0, 0)
    if not (prefix is None or isinstance(prefix, str)) or not isinstance(files, dict):
        raise ValueError(f"source {src.name!r}: settings 'map' takes a text 'prefix' and a table 'file_prefixes'")
    return SourceConfig(bindings, prefix, {str(k): str(v) for k, v in files.items()})


def plan_map(
    rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str, only: Sequence[str] = ()
) -> MapPlan:
    """The code sources to read, each at one commit, and the bindings stored in the KB.

    `only` limits the run to these sources and the servers their bindings name.
    """
    registered: dict[str, Source] = {}
    for raw in rows.table("source"):
        kind = pack.evidence_kinds.get(raw["kind"])
        if kind is not None and kind.adapter == "code":
            registered[str(raw["name"])] = resolve_source(raw, kb_dir, fs)
    if unknown := sorted(set(only) - set(registered)):
        raise ValueError(f"no registered code source: {', '.join(unknown)}")
    if not registered:
        raise ValueError("empty input: no code source is registered")

    bindings: dict[str, dict[str, Binding]] = {}
    reviewed: set[tuple[str, str]] = set()
    for node in rows.table("node"):
        if node["type"] != "binding":
            continue
        attrs = attrs_of(node)
        client, base = str(attrs["client"]), str(attrs["base"])
        bindings.setdefault(client, {})[base] = Binding(str(attrs["server"]), str(attrs.get("prefix") or ""))
        if node["confidence"] == "confirmed":
            reviewed.add((client, base))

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
        try:
            sources[name] = (src, vcs.head(src))
        except (RuntimeError, OSError) as exc:
            failed[name] = f"cannot read its latest commit ({exc})"
    return MapPlan(sources, MapConfig(sources=configs), frozenset(reviewed), failed)


class _Translator:
    def __init__(
        self,
        found: RouteMap,
        plan: MapPlan,
        readers: Sequence[RouteMapReader],
        fallback_ok: Mapping[str, str],
        pinned: Mapping[str, str],
    ) -> None:
        self.found, self.plan, self.readers = found, plan, readers
        self.failed = dict(plan.failed)
        self.coverage: dict[str, dict[str, str]] = {}
        self.methods: dict[str, dict[str, str]] = {}
        self.unread: dict[str, dict[str, str]] = {name: {} for name in plan.sources}  # file -> reason
        for item in found.unread:
            if item.reason in _NOT_READ or item.reason.startswith("parse_error"):
                self.unread[item.repo][item.file] = item.reason
        for health in found.health:
            if health.status == "empty":
                self.failed[health.repo] = f"text search finds {health.sites} {health.side} sites, none was read"
        self.uses: dict[str, list[ServerUse]] = {name: [] for name in plan.sources}
        for use in found.servers:
            self.uses[use.source].append(use)
        for name in plan.sources:
            self._cover(name)
            uses = self.uses[name]
            # Rows of a server in another version are its rows, not the parser's: no reason covers them.
            other = [server_problem(u, pinned) for u in uses if u.state == "used"]
            if any(other):
                self.failed.setdefault(name, "; ".join(filter(None, other)))
            if {"parse", "mixed"} & set(self.methods[name].values()) and not fallback_ok.get(name):
                why = "; ".join(server_problem(u, {}) for u in uses if u.state != "used")
                self.failed.setdefault(
                    name,
                    f"{why or 'no language server reads its framework, only parsing'}; to accept parsing instead, "
                    f'give a reason in kb.toml: [fallback_ok] {name} = "<why>"',
                )

    def _sides(self, file: str) -> set[str]:
        return {r.side for r in self.readers if r.language(file) is not None}

    def _cover(self, name: str) -> None:
        low = {h.side for h in self.found.health if h.repo == name and h.status == "low"}
        unread = {side for file in self.unread[name] for side in self._sides(file)}
        gaps = {g.side for g in self.found.gaps if g.repo == name}
        read = self.found.read_by.get(name, {})
        seen = {
            "call": "call" in unread or any(read.get(r.name) for r in self.readers if r.side == "call"),
            # Server code without one recognised route may use a framework that is not read.
            "route": "route" in gaps or any(r.repo == name for r in self.found.routes),
        }
        lost = {r.side for r in self.readers for u in self.uses[name] if u.state != "used" and u.language in r.servers}
        incomplete = {
            "call": low | unread | lost | ({"call"} if "import" in gaps else set()), "route": low | unread | lost | gaps,
        }
        self.coverage[name], self.methods[name] = {}, {}
        for side, kind in _KIND_OF_SIDE.items():
            partial = side in incomplete[side]
            self.coverage[name][kind] = "none" if not seen[side] else "partial" if partial else "full"
            self.methods[name][kind] = self._method(name, side, seen[side])

    def _method(self, name: str, side: str, seen: bool) -> str:
        ways: set[str] = set()
        for reader in (r for r in self.readers if r.side == side):
            states = {u.state for u in self.uses[name] if u.language in reader.servers}
            ways |= {"server" if state == "used" else "parse" for state in states}
            if not states and self.found.read_by.get(name, {}).get(reader.name) and self._found_any(name, reader):
                ways.add("parse")
        if ways == {"server", "parse"}:
            return "mixed"
        return "parse" if "parse" in ways else "server" if ways and seen else "none"

    def _found_any(self, name: str, reader: RouteMapReader) -> bool:
        facts = [*self.found.routes, *(g for g in self.found.gaps if g.side == "route")]
        return reader.side == "call" or any(f.repo == name and reader.language(f.file) for f in facts)

    def _tool(self, file: str, side: str) -> str:
        return next((f"{r.name}@{r.version}" for r in self.readers if r.side == side and r.language(file)), "")

    @staticmethod
    def _place(repo: str, file: str, function: str = "", lines: tuple[int, int] = (1, 1)) -> CodePlace:
        return CodePlace(repo, file, function, *(lines if function else (1, 1)))

    def _stored(self, candidates: Iterable[str]) -> tuple[str, ...]:
        """Without the routes of failed sources (`source:file:line`): nothing found there is stored."""
        return tuple(c for c in candidates if c.partition(":")[0] not in self.failed)[:_MAX_CANDIDATES]

    def _call_gap(self, gap: Gap, reason: str, raw: str = "") -> MapGap:
        return MapGap(
            at=self._place(gap.repo, gap.file, gap.function, gap.function_lines),
            line=gap.line,
            line_end=max(gap.line, gap.line_end),
            kind="http",
            reason=reason,
            rel="requests",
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
                caller=self._place(call.repo, call.file, call.function, call.function_lines),
                line=call.line,
                line_end=max(call.line, call.line_end),
                server=route.repo,
                method=route.verb,
                template=show_path(route.path),
                exact=(call.repo, call.base) in self.plan.reviewed,
            ))
        for gap in self.found.gaps:
            if gap.side != "call" or gap.repo in self.failed:
                continue
            if gap.reason == "unbound_base":
                unbound.setdefault((gap.repo, gap.base), []).append(gap)
            elif gap.reason in ("no_route", "verb_mismatch"):
                server = gap.detail
                known = server not in self.failed and self.coverage.get(server, {}).get("routes") == "full"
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
                per_source=True,
            ))
        return links, gaps

    def _route_gap(self, repo: str, file: str, line: int, reason: str, **more: object) -> MapGap:
        given: dict[str, object] = {"kind": "route", "rel": "route", "line_end": line, **more}
        return MapGap(at=self._place(repo, file), line=line, reason=reason, tool=self._tool(file, "route"), **given)

    def _routes(self) -> tuple[list[MapRoute], list[MapGap]]:
        routes: list[MapRoute] = []
        gaps: list[MapGap] = []
        same: dict[tuple[str, str, str], list[Route]] = {}
        for route in self.found.routes:
            if route.repo not in self.failed:
                same.setdefault((route.repo, route.verb, show_path(route.path)), []).append(route)
        for (repo, verb, template), declared in same.items():
            first, key = declared[0], CallKey(verb, template)
            start, end = first.lines if first.lines[0] else (first.line, first.line)
            if len(declared) > 1:
                where = tuple(f"{r.repo}:{r.file}:{r.line}" for r in declared[:_MAX_CANDIDATES])
                gaps.append(self._route_gap(repo, first.file, start, "route-ambiguous", line_end=end, key=key, candidates=where))
                continue
            handler = None
            if first.handler_file:
                handler = CodePlace(repo, first.handler_file, first.handler, *first.handler_lines)
            routes.append(MapRoute(repo, verb, template, first.file, start, end, handler))
            if handler is None and first.handler != "closure":
                gaps.append(self._route_gap(
                    repo, first.file, start, "handler-unresolved", line_end=end, key=key, raw=first.handler,
                    rel="routes", route=f"{verb} {template}",
                ))
        clients: dict[str, list[Gap]] = {}
        for gap in self.found.gaps:
            if gap.side != "route" or gap.repo in self.failed:
                continue
            if gap.reason == "client_interface_not_read":
                clients.setdefault(gap.repo, []).append(gap)
                continue
            reason = _ROUTE_REASONS.get(gap.reason, "path-not-literal")
            key = CallKey(gap.verb, gap.path)
            gaps.append(self._route_gap(gap.repo, gap.file, gap.line, reason, key=key, raw=gap.detail))
        for repo, items in clients.items():
            gaps.append(self._route_gap(
                repo, items[0].file, items[0].line, "no-analyzer", kind="http-client", rel="requests",
                waits=len(items), per_source=True,
            ))
        return routes, gaps

    def _files(self) -> Iterable[MapGap]:
        """One gap per source and kind for the files that could not be read."""
        for name, files in self.unread.items():
            if name in self.failed:
                continue
            for side, kind in _KIND_OF_SIDE.items():
                # A sensitive file is never opened, not even to cite it.
                lost = sorted(f for f, why in files.items() if side in self._sides(f) and why != "sensitive_name")
                if lost:
                    yield MapGap(
                        self._place(name, lost[0]), 1, 1, f"files-{side}", "parse-error",
                        "requests" if kind == "requests" else "route",
                        waits=len(lost), tool=self._tool(lost[0], side), per_source=True,
                    )

    def _servers(self) -> Iterable[MapGap]:
        """One gap per source and language server that should have read it and did not."""
        for name, uses in self.uses.items():
            for use in uses if name not in self.failed else ():
                reader = next(r for r in self.readers if use.language in r.servers)
                file = self.found.first_file.get(name, {}).get(reader.name)
                if use.state != "used" and file:
                    yield MapGap(
                        self._place(name, file), 1, 1, f"server-{use.language}", "no-analyzer",
                        "requests" if reader.side == "call" else "route",
                        raw=f"{use.server} {use.state}", tool=self._tool(file, reader.side), per_source=True,
                    )

    def _analyzers(self, name: str) -> dict[str, str]:
        read = self.found.read_by.get(name, {})
        found = {r.name: r.version if read.get(r.name) else "" for r in self.readers}
        found |= {f"{SERVER}{server}": "" for r in self.readers for server in r.servers}
        return found | {f"{SERVER}{u.server}": u.version for u in self.uses[name] if u.state == "used"}

    def translate(self) -> Translated:
        links, call_gaps = self._calls()
        routes, route_gaps = self._routes()
        gaps = [*call_gaps, *route_gaps, *self._files(), *self._servers()]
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
            )
            for name in read
        )
        calls = sum(self.found.calls.get(name, 0) for name in read)
        accounted = len(links) + sum(g.waits for g in gaps if g.kind == "http")
        return Translated(CodeMap(indexes, tuple(routes), tuple(links), tuple(gaps)), self.failed, calls, accounted)


def translate(
    found: RouteMap,
    plan: MapPlan,
    readers: Sequence[RouteMapReader],
    fallback_ok: Mapping[str, str],
    pinned: Mapping[str, str] | None = None,
) -> Translated:
    """Turn what the readers found into the rows' input; nothing of a failed source is in it."""
    return _Translator(found, plan, readers, fallback_ok, pinned or {}).translate()


def draw_map(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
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
    dry_run: bool = False,
) -> DrawOutcome:
    try:
        plan = plan_map(codec.read(dump_dir), pack, vcs, fs, kb_dir, only)
    except ValueError as exc:
        return DrawOutcome(MapOutcome(ok=False, errors=(str(exc),)))
    found = build_route_map([(name, "") for name in plan.sources], tree_at(plan.sources), readers, plan.config, servers)
    drawn = translate(found, plan, readers, fallback_ok or {}, pinned)
    if not drawn.balanced:
        error = f"{drawn.calls} calls were read, but {drawn.accounted} are linked or listed as gaps; nothing was written"
        return DrawOutcome(MapOutcome(ok=False, errors=(error,)), drawn.failed, found, drawn.calls)
    if not drawn.map.indexes:
        return DrawOutcome(MapOutcome(ok=False), drawn.failed, found)
    written = write_map(
        fs, codec, pack, vcs, adapter, drawn.map, kb_dir=kb_dir, dump_dir=dump_dir, dry_run=dry_run
    )
    return DrawOutcome(written, drawn.failed, found, drawn.calls)
