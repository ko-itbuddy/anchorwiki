"""Link client HTTP calls to server route handlers across repositories.

With a knowledge base (stores routes, links, gaps and the index of each source):
  uv run --extra map scripts/map.py --kb <dir> [--source <name> ...] [--dry-run] [--full]
  uv run scripts/map.py --kb <dir> --status
  uv run scripts/map.py --kb <dir> --gaps [--reason <code>] [--json]
Every registered code source is read at the latest commit of its branch; `--source` limits the
run to these sources and the servers their bindings name. Base URLs are tied to servers by
`binding` rows (scripts/record.py node --gap <id>). Reader settings live in the source:
  add_source.py --settings '{"map": {"prefix": "/ctx", "file_prefixes": {"routes/api.php": "/api"}}}'
The language servers of this machine are asked first (`uv run scripts/anc.py list`); parsing
answers only what they cannot. A source whose server is missing, fails or is not the pinned
version is not stored. Parsing in its place needs a reason in kb.toml:
  [fallback_ok]
  web = "<reason>"
`--servers off` asks no server at all.
Also stored: which function calls which inside each source, and which method stands for an
interface method. What did not change since the last run is not read again; `--full` reads it all.

Without one (a preview; writes nothing):
  uv run --extra map scripts/map.py --source <name>=<dir> [--source ...] [--config <file>] [--json]
A source with an `origin` remote is read from the pushed remote state, not from the folder.
A call is linked only when a binding ties its base URL to a server source (TOML):
  [sources.web.bindings]
  "environment.API_URL" = { server = "shop", prefix = "/api" }
  "/" = { server = "shop" }        # calls written as a bare absolute path
  [sources.shop]
  branch = "main"                  # default: the default branch of origin
  prefix = ""                      # context path; default: read from the source
  file_prefixes = { "routes/api.php" = "/api" }   # default: read from providers/bootstrap

Exit codes: 0 = done, 1 = parsers missing, a language server missing or failed, or a source that
was not read (its stored rows stay as they were), 2 = bad arguments or config, 4 = origin unreachable.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.call_graph.reader import READERS as CALL_READERS  # noqa: E402
from kagkit.adapters.lsp.catalog import pinned_versions  # noqa: E402
from kagkit.adapters.lsp.pool import LocalServers  # noqa: E402
from kagkit.adapters.route_map.commit_tree import CommitSourceTree  # noqa: E402
from kagkit.adapters.route_map.config_toml import load_config  # noqa: E402
from kagkit.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from kagkit.adapters.route_map.php_clients import PhpClientReader  # noqa: E402
from kagkit.adapters.route_map.python_clients import PythonClientReader  # noqa: E402
from kagkit.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from kagkit.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from kagkit.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from kagkit.adapters.route_map.syntax import MissingParsers, require_parsers  # noqa: E402
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.application.index_uc import source_status  # noqa: E402
from kagkit.application.map_kb_uc import draw_map  # noqa: E402
from kagkit.application.map_uc import RouteMap, build_route_map, server_problem  # noqa: E402
from kagkit.domain.route_map import Call, MapConfig, Route, show_path  # noqa: E402
from kagkit.domain.writer_rules import GAP, OPEN, attrs_of  # noqa: E402
from kagkit.ports.call_graph import CallReader  # noqa: E402
from kagkit.ports.lsp import Servers, ServerUse  # noqa: E402
from kagkit.ports.route_map import RouteMapReader  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    closes_snapshots,
    load_kb_context,
    make_evidence_adapters,
    make_vcs_by_kind,
    read_at_origin,
    report_refused,
)
from scripts.ddl import draw_tables_into_kb  # noqa: E402


def make_readers(servers: Servers | None = None) -> tuple[RouteMapReader, ...]:
    return TsCallReader(servers), SpringRouteReader(servers), LaravelRouteReader(servers), \
        SpringClientReader(servers), PhpClientReader(servers), PythonClientReader(servers)


def make_callers(servers: Servers | None = None) -> tuple[CallReader, ...]:
    return tuple(reader(servers) for reader in CALL_READERS)


# Commands that store relations of their own after the map did, each `(ctx, sources, dry_run, full)
# -> exit code`. One is called on every run, also when the map had nothing to read.
AFTER_DRAW: tuple[Callable[[KBContext, list[str], bool, bool], int], ...] = (draw_tables_into_kb,)


def make_servers(choice: str) -> Servers | None:
    """The language servers of this machine; None with `--servers off`."""
    return LocalServers() if choice == "auto" else None


def server_line(use: ServerUse) -> str:
    """What one language server did for one source."""
    name = f"{use.server}@{use.version}" if use.version else use.server
    done = f"answered {use.answered} of {use.asked} questions, {use.seconds:.1f} s" if use.state == "used" else use.reason
    return f"{use.source}: {name} {use.state}, {done}"


def _fact(item: Call | Route) -> dict[str, object]:
    data = asdict(item)
    data["path"] = show_path(item.path)
    data.pop("ordered", None)
    return data


def as_data(found: RouteMap, commits: dict[str, str]) -> dict[str, object]:
    return {
        "links": [{"call": _fact(x.call), "route": _fact(x.route)} for x in found.links],
        "gaps": [asdict(g) for g in found.gaps],
        "uncalled_routes": [_fact(r) for r in found.uncalled],
        "coverage": {
            "read_at_origin_commit": commits,
            "scanned": found.scanned,
            "not_read": [asdict(u) for u in found.unread],
            "sites": [{**asdict(h), "status": h.status} for h in found.health],
            "servers": [asdict(u) for u in found.servers],
        },
    }


def as_text(found: RouteMap, commits: dict[str, str]) -> str:
    lines = [f"links ({len(found.links)})"]
    for link in found.links:
        c, r = link.call, link.route
        lines.append(
            f"  {c.repo}:{c.file}:{c.line} {c.verb} {show_path(c.path)} [{c.base}]"
            f" -> {r.repo}:{r.file}:{r.line} {r.handler}" + (f" ({r.handler_at})" if r.handler_at else "")
        )
    lines.append(f"gaps ({len(found.gaps)})")
    for g in found.gaps:
        request = " ".join(part for part in (g.verb, g.path) if part)
        more = f" candidates: {', '.join(g.candidates)}" if g.candidates else ""
        lines.append(
            f"  [{g.reason}] {g.side} {g.repo}:{g.file}:{g.line}"
            + (f" {request}" if request else "")
            + (f" ({g.detail})" if g.detail else "")
            + more
        )
    lines.append(f"uncalled routes ({len(found.uncalled)})")
    for r in found.uncalled:
        lines.append(f"  {r.repo}:{r.file}:{r.line} {r.verb} {show_path(r.path)} {r.handler}")
    lines.append("coverage")
    for repo, counts in found.scanned.items():
        unread = [u for u in found.unread if u.repo == repo]
        failed = [u for u in unread if u.reason.startswith("parse_error")]
        lines.append(
            f"  {repo}: files read {sum(counts.values())}"
            f" ({', '.join(f'{k} {v}' for k, v in sorted(counts.items())) or 'none'}),"
            f" skipped {len(unread) - len(failed)}, failed to parse {len(failed)}"
            + (f", origin commit {commits[repo][:10]}" if repo in commits else ", local folder")
        )
        for reason, count in sorted(Counter(u.reason for u in unread).items()):
            names = sorted(u.file for u in unread if u.reason == reason)
            more = f" (+{count - 5} more, see --json)" if count > 5 else ""
            lines.append(f"    not read {count} [{reason}] {', '.join(names[:5])}{more}")
        for h in found.health:
            if h.repo == repo:
                lines.append(f"    {h.side} sites: text search {h.sites}, parsed {h.found} ({h.status})")
    lines.append("language servers")
    lines += [f"  {server_line(u)}" for u in found.servers]
    return "\n".join(lines)


def kb_main(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.config:
        parser.error("--config is for the preview; in a KB, bindings are `binding` rows")
    if any("=" in name for name in args.source):
        parser.error("with --kb, --source takes the name of a registered source")
    if args.status and args.gaps or args.reason and not args.gaps:
        parser.error("choose one of --status and --gaps; --reason goes with --gaps")
    if args.json and not args.gaps:
        parser.error("with --kb, --json goes with --gaps")
    reads_only = args.status or args.gaps
    if not reads_only:
        try:
            require_parsers()
        except MissingParsers as error:
            print(f"FAIL map {error}", file=sys.stderr)
            return 1
    try:
        ctx = load_kb_context(args.kb, sources="skip" if args.gaps else "read")
    except (OSError, ValueError, KeyError) as error:
        print(f"FAIL map {error}", file=sys.stderr)
        return 1
    if args.gaps:
        return print_gaps(ctx, args.reason, args.json)
    if args.status:
        return print_status(ctx)
    return draw_into_kb(ctx, args.source, args.dry_run, args.servers, args.full)


def _pairs(items: dict[str, object]) -> str:
    return " ".join(f"{k}={v}" for k, v in items.items()) or "none"


def print_status(ctx: KBContext) -> int:
    """One line per code source; exit 1 when a source is not indexed or cannot be read."""
    statuses = source_status(
        ctx.codec.read(str(ctx.dump_dir)), ctx.pack, make_vcs_by_kind()["code"], ctx.fs, str(ctx.kb_dir)
    )
    for s in statuses:
        print(
            f"{s.source}: branch {s.branch}, latest {s.tip[:7] or '?'}, indexed {s.indexed[:7] or 'never'}"
            f" | method {_pairs(s.methods)} | coverage {_pairs(s.coverage)}"
            f" | read by {' '.join(f'{k}@{v}' for k, v in s.analyzers.items()) or 'none'}"
            f" | links {s.links} | calls {s.calls} | open gaps {_pairs(s.open_gaps)}"
        )
        if s.parsed:
            print(f"  read by parsing without its language server: {ctx.cfg.fallback_ok.get(s.source, 'no reason given')}")
        if note := s.problem or s.lag:
            print(f"  {note}")
    if not statuses:
        print("no code source is registered")
    return 1 if any(s.problem for s in statuses) else 0


def print_gaps(ctx: KBContext, reason: str | None, as_json: bool) -> int:
    rows = ctx.codec.read(str(ctx.dump_dir))
    if reason and reason not in ctx.pack.gap_reasons:
        print(f"FAIL map unknown reason {reason!r}; known: {', '.join(ctx.pack.gap_reasons)}", file=sys.stderr)
        return 2
    first = {e["row_key"]: e for e in rows.table("evidence") if int(e["seq"]) == 1}
    gaps = []
    for node in rows.table("node"):
        if node["type"] != GAP or (attrs := attrs_of(node))["state"] != OPEN or reason not in (None, attrs["reason"]):
            continue
        proof = first.get(f"node:{node['id']}")
        where = json.loads(proof["locator_json"]) if proof else {}
        at = f"{proof['source']}:{where.get('path')}:{where.get('line')}" if proof else "?"
        closer = ctx.pack.gap_reasons.get(attrs["reason"], "tool")
        gaps.append({"id": node["id"], "at": at, "closed_by": closer, **attrs})
    if as_json:
        print(json.dumps(gaps, ensure_ascii=False, indent=2))
        return 0
    print(f"open gaps ({len(gaps)})")
    for g in gaps:
        request = " ".join(str(g[k]) for k in ("method", "path", "base", "raw") if g.get(k))
        candidates = ", ".join(json.loads(g["candidates"])) if g.get("candidates") else ""
        print(
            f"  [{g['reason']}] {g['at']} {request} (needs {g['rel']}, closed by {g['closed_by']}, waits {g['waits']})"
            + (f" candidates: {candidates}" if candidates else "")
        )
        print(f"    --gap '{g['id']}'")
    return 0


def draw_into_kb(ctx: KBContext, only: list[str], dry_run: bool, choice: str, full: bool) -> int:
    vcs = make_vcs_by_kind()["code"]
    servers = make_servers(choice)
    try:
        done = draw_map(
            ctx.fs, ctx.codec, ctx.pack, vcs, make_evidence_adapters(ctx.kb_dir)["code"],
            lambda pinned: CommitSourceTree(vcs, pinned), make_readers(servers),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), only=only,
            fallback_ok=ctx.cfg.fallback_ok, servers=servers, pinned=pinned_versions(),
            callers=make_callers(servers), full=full, dry_run=dry_run,
        )
    finally:
        if servers is not None:
            servers.close()
    for use in done.found.servers:
        print(f"language server {server_line(use)}")
    for name, why in done.failed.items():
        print(f"FAIL map {name}: {why}; its stored rows were left as they are", file=sys.stderr)
    for h in done.found.health:
        if h.status == "low":
            print(f"WARN map {h.repo}: text search finds {h.sites} {h.side} sites, parsed {h.found}", file=sys.stderr)
    for name, c in done.inside.items():
        print(f"calls inside {name}: {c.certain} certain, {c.uncertain} uncertain, {c.outside} to names it does not define")
    if done.unchanged:
        what = "nothing was read" if not done.found.read_by else "their calls were not read again"
        print(f"unchanged since the last run, {what}: {', '.join(done.unchanged)}")
    written = done.written
    for error in written.errors:
        print(f"FAIL map {error}", file=sys.stderr)
    if not written.ok:
        return 1
    not_read = sum(u.reason.startswith("parse_error") for u in done.found.unread)
    print(
        f"{'ok' if not done.failed else 'FAIL'} map{' (dry run, nothing written)' if dry_run else ''}"
        f" calls={done.calls} routes={written.routes} links={written.links} open_gaps={written.gaps}"
        f" function_calls={written.calls} overrides={written.overrides}"
        f" uncalled_routes={len(done.found.uncalled)} files_failed_to_parse={not_read}"
        f" deleted={len(written.deleted)} lowered={len(written.lowered)} contradicted={len(written.contradicted)}"
        f" refused={len(written.refused)}"
    )
    for label, items in (("lowered", written.lowered), ("contradicted", written.contradicted)):
        for item in items:
            print(f"  {label} {item}")
    code = report_refused(written.refused)
    for step in AFTER_DRAW:
        code = max(code, step(ctx, only, dry_run, full))
    if dry_run:
        return 1 if done.failed else code
    print_status(ctx)
    print(f"next: uv run scripts/build.py --kb {ctx.kb_dir}")
    return 1 if done.failed else code


@closes_snapshots("map")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Map client HTTP calls to server routes.")
    parser.add_argument("--kb", help="KB directory; without it the map is only printed")
    parser.add_argument("--source", action="append", default=[], metavar="NAME[=DIR]")
    parser.add_argument("--config", help="TOML file binding base URLs to server sources")
    parser.add_argument("--json", action="store_true", help="print JSON (preview and --gaps)")
    parser.add_argument("--servers", choices=["auto", "off"], default="auto",
                        help="auto: ask the language servers first; off: parse only (a KB then needs [fallback_ok])")
    parser.add_argument("--full", action="store_true", help="with --kb: read unchanged sources again")
    parser.add_argument("--dry-run", action="store_true", help="with --kb: report the changes, write nothing")
    parser.add_argument("--status", action="store_true", help="with --kb: what is indexed and linked")
    parser.add_argument("--gaps", action="store_true", help="with --kb: list the open gaps")
    parser.add_argument("--reason", help="with --gaps: only this reason code")
    args = parser.parse_args(argv)
    if args.kb:
        return kb_main(parser, args)
    if args.dry_run or args.full or args.status or args.gaps or args.reason:
        parser.error("--dry-run, --full, --status, --gaps and --reason need --kb")
    if not args.source:
        parser.error("give --kb DIR, or --source NAME=DIR for a preview")

    sources: dict[str, str] = {}
    for item in args.source:
        name, _, folder = item.partition("=")
        if not name or not folder or not Path(folder).is_dir():
            parser.error(f"--source needs NAME=DIR with an existing directory: {item}")
        if name in sources:
            parser.error(f"duplicate source name: {name}")
        sources[name] = folder
    try:
        config = load_config(args.config) if args.config else MapConfig()
    except (OSError, ValueError) as error:
        parser.error(f"config: {error}")
    if unknown := sorted(config.servers() - set(sources)):
        parser.error(f"config: bindings name servers that are not a --source: {', '.join(unknown)}")
    try:
        require_parsers()
    except MissingParsers as error:
        print(f"FAIL map {error}", file=sys.stderr)
        return 1

    commits: dict[str, str] = {}
    readable: list[tuple[str, str]] = []
    for name, folder in sources.items():
        path, commit = read_at_origin(name, folder, config.source(name).branch or None)
        if commit:
            commits[name] = commit
        readable.append((name, path))

    servers = make_servers(args.servers)
    try:
        found = build_route_map(readable, LocalSourceTree(), make_readers(servers), config, servers)
    finally:
        if servers is not None:
            servers.close()
    if args.json:
        print(json.dumps(as_data(found, commits), ensure_ascii=False, indent=2))
    else:
        print(as_text(found, commits))
    code = 0
    pinned = pinned_versions()
    for use in found.servers if servers is not None else ():
        if problem := server_problem(use, pinned):
            code = 1
            print(f"FAIL map {use.source}: {problem} (--servers off accepts parsing only)", file=sys.stderr)
    for h in found.health:
        if h.status != "ok":
            level = "FAIL" if h.status == "empty" else "WARN"
            code = 1 if h.status == "empty" else code
            print(f"{level} map {h.repo}: text search finds {h.sites} {h.side} sites, parsed {h.found}",
                  file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
