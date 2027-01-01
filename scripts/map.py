"""Link client HTTP calls to server route handlers across repositories.

With a knowledge base (stores routes, links, gaps and the index of each source):
  uv run --extra map scripts/map.py --kb <dir> [--source <name> ...] [--full]
  uv run --extra map scripts/map.py --kb <dir> --dry-run [--source <name> ...] [--json]
  uv run --extra map --extra ddl scripts/map.py --kb <dir> --follow <table.column> [--follow ...] [--dry-run]
  uv run scripts/map.py --kb <dir> --status
  uv run scripts/map.py --kb <dir> --gaps [--reason <code>] [--json]
  uv run scripts/map.py --kb <dir> --gaps --fillable [--limit 20] [--after <gap id>] [--source <name>]
Every registered code source is read at the latest commit of its branch; `--source` limits the
run to these sources and the servers their bindings name. Base URLs are tied to servers by
`binding` rows (scripts/record.py node --gap <id>). Reader settings live in the source:
  add_source.py --settings '{"map": {"prefix": "/ctx", "file_prefixes": {"routes/api.php": "/api"}}}'
The language servers of this machine are asked first (`uv run scripts/gye.py list`); parsing
answers only what they cannot. A source whose server is missing, fails or is not the pinned
version is not stored. Parsing in its place needs a reason in kb.toml:
  [fallback_ok]
  web = "<reason>"
`--servers off` asks no server at all.
When OWASP Noir is installed, it adds the APIs of frameworks that Gungye Wiki does not read. They are
marked and never certain. GUNGYE_WIKI_NOIR=off leaves it out; what it found before stays until it runs again.
`--gaps --fillable` prints JSON: the open gaps a model may fill, uncertain calls among them, a
batch at a time; `next` goes into --after. Each has the row to complete for scripts/record.py.
Also stored: which function calls which inside each source, and which method stands for an
interface method. `--dry-run` writes nothing and lists what would vanish, with the reason; `--json`
gives the whole list. What did not change since the last run is not read again; `--full` reads it all.
`--follow` adds a column to `[values] follow` in kb.toml: from then on the map also stores which function uses or sets its value in an SQL
text, and what becomes of an empty one. The items of the requests and answers it may pass are stored too.
The id of such an item (`field.…`), given beside the column, adds which functions use or set it, as the language servers tell. Take an entry
out of that list, and the next run takes these relations away.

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
import contextlib
import json
import os
import sys
import time
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import asdict, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("map", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.cache.roblox_asset_cache import RobloxAssetCache  # noqa: E402
from gungye_wiki.adapters.cache.unity_asset_cache import UnityAssetCache  # noqa: E402
from gungye_wiki.adapters.call_graph.reader import READERS as CALL_READERS  # noqa: E402
from gungye_wiki.adapters.libraries.registry import known  # noqa: E402
from gungye_wiki.adapters.libraries.scan import ImportScan  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import pinned_versions  # noqa: E402
from gungye_wiki.adapters.lsp.pool import LocalServers  # noqa: E402
from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree  # noqa: E402
from gungye_wiki.adapters.route_map.config_toml import load_config  # noqa: E402
from gungye_wiki.adapters.route_map.noir import find_noir  # noqa: E402
from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.html_forms import HtmlFormReader  # noqa: E402
from gungye_wiki.adapters.route_map.server_templates import ServerTemplateReader, template_unread_counts  # noqa: E402
from gungye_wiki.adapters.route_map.fastapi_routes import FastApiRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.native_screens import NativeScreenReader  # noqa: E402
from gungye_wiki.adapters.route_map.nest_routes import NestRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.php_clients import PhpClientReader  # noqa: E402
from gungye_wiki.adapters.route_map.python_clients import PythonClientReader  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.domain.code_files import counted, language_without_reader  # noqa: E402
from gungye_wiki.adapters.route_map.spring_clients import SpringClientReader  # noqa: E402
from gungye_wiki.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from gungye_wiki.adapters.route_map.syntax import MissingParsers, require_parsers  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.adapters.slow_files import telling_slow_files  # noqa: E402
from gungye_wiki.adapters.vcs.trust import in_powershell, quoted  # noqa: E402
from gungye_wiki.application.sources import own_sources, resolve_source  # noqa: E402
from gungye_wiki.application.base_uc import offered_prefixes  # noqa: E402
from gungye_wiki.adapters.follow_list import write_follow  # noqa: E402
from gungye_wiki.application.db_kb_uc import code_sources  # noqa: E402
from gungye_wiki.application.gap_uc import fillable_gaps, load_open_calls, offered_places  # noqa: E402
from gungye_wiki.application.screen_gaps_uc import open_screens  # noqa: E402
from gungye_wiki.domain.keyword_choice import Limits  # noqa: E402
from gungye_wiki.domain.not_seen import NOT_UTF8  # noqa: E402
from gungye_wiki.domain.relation_values import MOVE, VALUES_OF_RELATIONS  # noqa: E402
from gungye_wiki.domain.redaction import mask_values  # noqa: E402
from gungye_wiki.domain.libraries import Libraries  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.application.index_uc import source_status  # noqa: E402
from gungye_wiki.application.keywords_uc import waiting_line  # noqa: E402
from gungye_wiki.application.map_kb_uc import NOT_READ, SUBMODULE, DrawOutcome, draw_map  # noqa: E402
from gungye_wiki.application.map_uc import RouteMap, build_route_map, server_problem  # noqa: E402
from gungye_wiki.adapters.route_map.copied_values import ValueFiles, compare  # noqa: E402
from gungye_wiki.adapters.route_map.middleware_chain import middleware  # noqa: E402
from gungye_wiki.adapters.route_map.service_waits import waiting_calls  # noqa: E402
from gungye_wiki.application.map_write_uc import MapOutcome, Vanishing  # noqa: E402
from gungye_wiki.domain.earlier_answers import answered_before  # noqa: E402
from gungye_wiki.domain.route_map import Call, Gap, MapConfig, Route, Unread, Use, show_path  # noqa: E402
from gungye_wiki.domain.told import one_line, told  # noqa: E402
from gungye_wiki.domain.writer_rules import GAP, OPEN, attrs_of  # noqa: E402
from gungye_wiki.ports.call_graph import CallReader  # noqa: E402
from gungye_wiki.ports.lsp import Servers, ServerUse  # noqa: E402
from gungye_wiki.ports.route_map import Readings, RouteMapReader  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    add_kb_option,
    closes_snapshots,
    drawn_again_now,
    load_kb_context,
    make_evidence_adapters,
    named_row,
    make_readings,
    make_vcs_by_kind,
    read_at_origin,
    report_refused,
)
from scripts._fields import draw_fields_into_kb  # noqa: E402
from scripts._screens import draw_screens_into_kb  # noqa: E402
from scripts.ddl import draw_tables_into_kb, tell_renamed  # noqa: E402

_NAMED = 10  # files that were not read, in one run
_GENERATED = "taken for a generated file: a line over 5,000 characters, or made by webpack"
_SAID = {"generated_file": _GENERATED, "not_utf8": NOT_UTF8}  # why a file is not read, for the reasons that the run names
SHOWN = 20  # items of a preview; the rest is counted


def make_readers(servers: Servers | None = None) -> tuple[RouteMapReader, ...]:
    return TsCallReader(servers), SpringRouteReader(servers), LaravelRouteReader(servers), \
        FastApiRouteReader(servers), \
        NestRouteReader(servers), \
        ExpressRouteReader(servers), \
        NativeScreenReader(servers), \
        SpringClientReader(servers), PhpClientReader(servers), PythonClientReader(servers), \
        HtmlFormReader(server_templates=True), ServerTemplateReader()


def make_callers(servers: Servers | None = None) -> tuple[CallReader, ...]:
    return tuple(reader(servers) for reader in CALL_READERS)


# Commands that store relations of their own after the map did, each `(ctx, sources, dry_run, full)
# -> exit code`. One is called on every run, also when the map had nothing to read.
AFTER_DRAW: tuple[Callable[..., int], ...] = (draw_tables_into_kb, draw_screens_into_kb)


def make_servers(choice: str, readings: Readings | None = None, full: bool = False) -> Servers | None:
    """The language servers of this machine; None with `--servers off`."""
    return LocalServers(store=readings, fresh=full) if choice == "auto" else None


def server_line(use: ServerUse) -> str:
    """What one language server did for one source."""
    name = f"{use.server}@{use.version}" if use.version else use.server
    done = f"answered {use.answered} of {use.asked} questions, {use.seconds:.1f} s" if use.state == "used" else use.reason
    if use.state == "used" and use.reason:
        done += f"; {use.reason}"  # what it did not read
    return f"{use.source}: {name} {use.state}, {done}"


def _fact(item: Call | Route) -> dict[str, object]:
    data = asdict(item)
    data["path"] = show_path(item.path)
    data.pop("ordered", None)
    for key in ("column", "waits"):
        if data.get(key) is None:
            data.pop(key, None)
    return _said_only(data)


def _said_only(data: dict[str, object]) -> dict[str, object]:
    """Without the name of a program that is not ours, when none read it."""
    if not data.get("read_by"):
        data.pop("read_by", None)
    return data


def _extras(
    found: RouteMap, repo: str, files: Mapping[str, str], calls: list[Call], routes: Sequence[Route],
    *, relations: frozenset[str] | None = None,
) -> Sequence[Route]:
    guarded = list(routes)
    if relations is None or "guards" in relations:
        guarded, gaps = middleware(routes, files)
        found.gaps.extend(gaps)
    calls[:] = waiting_calls(calls, files)
    for left, right, same in compare(files) if relations is None or "joined" in relations else ():
        found.copied.append((repo, left.path, left.line, right.path, right.line, same))
        if not same:
            found.gaps.append(Gap("route", "copied-values-drift", repo, left.path, left.line,
                                  detail="값 목록이 달라짐", candidates=(right.path,), rel="joined"))
    for call in calls if relations is None or "requests" in relations else ():
        try:
            url = urlsplit(call.base)
            host = url.hostname if url.scheme in {"http", "https"} and not url.username and not url.password else None
        except ValueError:
            continue
        if host:
            found.uses.append(Use("requests", repo, call.file, call.line, call.line_end, call.function,
                                  call.function_lines, "external_system", repo, host, {"kind": "http"}, call.column, call.waits))
    return guarded


def as_data(found: RouteMap, commits: dict[str, str]) -> dict[str, object]:
    return {
        "links": [{"call": _fact(x.call), "route": _fact(x.route)} for x in found.links],
        "gaps": [_said_only(asdict(g)) for g in found.gaps],
        "external_systems": [asdict(use) for use in found.uses if use.type == "external_system"],
        "uncalled_routes": [_fact(r) for r in found.uncalled],
        "coverage": {
            "read_at_origin_commit": commits,
            "scanned": found.scanned,
            "not_read": [asdict(u) for u in found.unread],
            "sites": [{**asdict(h), "status": h.status} for h in found.health],
            "servers": [asdict(u) for u in found.servers],
            **({"programs": program_lines(found)} if found.programs else {}),
            **({"server_template_links_not_read": unread} if (unread := template_unread_counts(found.gaps)) else {}),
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
    systems = [use for use in found.uses if use.type == "external_system"]
    if systems:
        lines.append(f"external systems ({len(systems)})")
        lines.extend(f"  {use.repo}:{use.file}:{use.line} -> {use.name}" for use in systems)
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
    lines += [line for repo, found_in in found.libraries.items() for line in library_lines(repo, found_in)]
    lines += program_lines(found)
    lines += _template_notices(found)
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
    return "\n".join(told(one_line(line)) for line in lines)  # a path in the code can hold a line end and a grade


def kb_main(parser: argparse.ArgumentParser, args: argparse.Namespace) -> int:
    if args.config:
        parser.error("--config is for the preview; in a KB, bindings are `binding` rows")
    if any("=" in name for name in args.source):
        parser.error("with --kb, --source takes the name of a registered source")
    if args.status and args.gaps or args.reason and not args.gaps:
        parser.error("choose one of --status and --gaps; --reason goes with --gaps")
    if (args.limit is not None or args.after) and not args.fillable or args.fillable and not args.gaps:
        parser.error("--fillable goes with --gaps, --limit and --after go with --fillable")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit starts at 1")
    if args.source and args.gaps and not args.fillable:
        parser.error("with --gaps, --source needs --fillable")
    if args.json and not (args.gaps or args.dry_run and not args.status):
        parser.error("with --kb, --json goes with --gaps or --dry-run")
    reads_only = args.status or args.gaps
    if args.follow and (reads_only or args.source):
        parser.error("--follow does not go with --status, --gaps or --source: every source is read for the value")
    if not reads_only:
        try:
            require_parsers()
        except MissingParsers as error:
            print(one_line(f"FAIL map {error}"), file=sys.stderr)
            return 1
    try:
        ctx = load_kb_context(args.kb, sources="skip" if args.gaps and not args.fillable else "read")
    except (OSError, ValueError, KeyError) as error:
        print(one_line(f"FAIL map {error}"), file=sys.stderr)
        return 1
    if args.fillable:
        after = named_row(ctx, args.after) if args.after else args.after
        return 0 if after is None else print_fillable(ctx, args.reason, args.source, args.limit or 20, after)
    if args.gaps:
        return print_gaps(ctx, args.reason, args.json, args.gap)
    if args.status:
        return print_status(ctx)
    if args.follow:
        with_them = follow_columns(ctx, args.follow, args.dry_run)
        if with_them is None:
            return 1
        ctx = with_them
    if not args.json:
        code = draw_into_kb(ctx, args.source, args.dry_run, args.servers, args.full)
        if not (code or args.dry_run) and (line := waiting_line(_rows(ctx), Limits())):
            print(mask_values(line))
        return code
    previews: list[dict[str, object]] = []
    with contextlib.redirect_stdout(sys.stderr):
        code = draw_into_kb(ctx, args.source, args.dry_run, args.servers, args.full, preview=previews)
    print(json.dumps(previews[0] if previews else {"vanishing": None, "not_read": None}, ensure_ascii=False, indent=2))
    return code


def follow_columns(ctx: KBContext, asked: Sequence[str], dry_run: bool) -> KBContext | None:
    """The context with these columns in its list, which `kb.toml` has as well unless it is a dry run. None: said why not."""
    if ctx.cfg.codec not in VALUES_OF_RELATIONS:
        print(one_line(f"FAIL map {MOVE}"), file=sys.stderr)
        return None
    found = list(ctx.cfg.follow)
    with ctx.codec.look(str(ctx.dump_dir), "node") as look:
        for name in asked:
            known = look.find("node", id=name) or look.find("node", label=name)
            ids = sorted({str(n["id"]) for n in known if n["type"] in ("column", "field")})
            if len(ids) != 1:
                why = "is more than one column or item, take the id of one: " + ", ".join(ids) if ids else (
                    "is no column or item that is stored; write a column as table.column, after a run of map.py that has read its table")
                print(one_line(f"FAIL map {name!r} {why}"), file=sys.stderr)
                return None
            found += [i for i in ids if i not in found]
    if not dry_run and tuple(found) != ctx.cfg.follow:
        try:
            write_follow(ctx.kb_dir, found)
        except (OSError, ValueError) as error:
            print(one_line(f"FAIL map {error}"), file=sys.stderr)
            return None
    return replace(ctx, cfg=replace(ctx.cfg, follow=tuple(found)))


def _rows(ctx: KBContext) -> Rows:
    """The rows of the KB as they are stored now."""
    with ctx.codec.look(str(ctx.dump_dir)) as look:
        return look.everything()


def left_unread(unread: Iterable[Unread]) -> list[Unread]:
    """Files whose items stay as they are, because nobody could look into them."""
    files = {(u.repo, u.file): u for u in unread if u.reason in NOT_READ or u.reason.startswith("parse_error")}
    return [files[at] for at in sorted(files)]  # several readers may have tried one file


def print_vanishing(items: Sequence[Vanishing], files: Sequence[Unread]) -> None:
    own = [v for v in items if v.reviewed or not v.goes_with]
    if own:
        print(f"would vanish: {len(own)}")
    for v in own[:SHOWN]:
        mark = "reviewed, would stay as heuristic: " if v.stays else "reviewed: " if v.reviewed else ""
        print(one_line(f"  {mark}{v.kind} {v.name} ({v.file}): {v.reason}"))
    if len(own) > SHOWN:
        print(f"  and {len(own) - SHOWN} more (--json lists all)")
    if with_them := len(items) - len(own):
        print(f"  relations that go with them: {with_them}")
    if files:
        print(f"could not be read, their items stay: {len(files)}")
    for u in files[:SHOWN]:
        print(one_line(f"  {u.repo}:{u.file}: {u.reason}"))
    if len(files) > SHOWN:
        print(f"  and {len(files) - SHOWN} more (--json lists all)")


def _pairs(items: Mapping[str, object]) -> str:
    return " ".join(f"{k}={v}" for k, v in items.items()) or "none"


def _unread_line(source: str, name: str, does: str, files: int, place: str) -> str:
    used = f"used in {files} file{'s' * (files != 1)}" if files else "declared (no file that was read imports it)"
    said = f"NOTE map {source}: {name}{f' ({does})' if does else ''} is {used}, and no reader knows it: what it does is missing from the map ({place})"
    return told(one_line(mask_values(said)))


def library_lines(source: str, found: Libraries) -> list[str]:
    """What a source uses that is not read; nothing when nothing is missing and everything was looked at."""
    lines = [_unread_line(source, m.name, m.does, m.files, f"{m.path}:{m.line}") for m in found.missing]
    rest = []
    if found.unknown:
        rest.append(f"{found.unknown} other declared librar{'ies are' if found.unknown != 1 else 'y is'} not on the list of known ones")
    if found.not_read:
        more = f" and {len(found.not_read) - 3} more" if len(found.not_read) > 3 else ""
        rest.append(f"not read: {', '.join(found.not_read[:3])}{more}")
    return lines + ([told(one_line(f"  {source}: {'; '.join(rest)}"))] if rest else [])


def print_libraries(ctx: KBContext, done: DrawOutcome, only: list[str]) -> None:
    """From this reading; when nothing was read, from the open places that are stored."""
    if done.found.libraries:
        for source, found in done.found.libraries.items():
            if source not in done.failed:
                for line in library_lines(source, found):
                    print(line)
        if done.written.libraries_left_out:
            print('NOTE map these are not kept as open places: the pack of this KB does not know the reason. To have them, add to its '
                  'types.toml, under [gap_reasons]:\n  library-unread = "tool"\n  then run map.py again')
        return
    rows = _rows(ctx)
    first = {e["row_key"]: e for e in rows.table("evidence") if int(e["seq"]) == 1}
    for node in rows.table("node"):
        if node["type"] != GAP or (attrs := attrs_of(node))["state"] != OPEN or attrs["reason"] != "library-unread":
            continue
        if (proof := first.get(f"node:{node['id']}")) and (not only or proof["source"] in only):
            where = json.loads(proof["locator_json"])
            # A count of one stands for one file and for none: the place says which.
            files = int(attrs["waits"]) if str(where.get("path", "")).rsplit(".", 1)[-1] not in ("json", "toml", "xml") else 0
            name = str(attrs.get("raw", ""))
            does = next((one.does for one in known() if one.name == name), "")
            print(_unread_line(str(proof["source"]), name, does, files, f"{where.get('path')}:{where.get('line')}"))


def _other_languages(places: list[str], languages: dict[str, str]) -> str:
    more = f" and {len(places) - 5} more" if len(places) > 5 else ""
    return one_line(f"  code files in a language that is not read: {len(places)} ({counted(languages.values())}): {', '.join(places[:5])}{more}")


def print_status(ctx: KBContext) -> int:
    """One line per code source; exit 1 when a source is not indexed or cannot be read."""
    rows = _rows(ctx)
    statuses = source_status(
        rows, ctx.pack, make_vcs_by_kind()["code"], ctx.fs, str(ctx.kb_dir), own_reader=ctx.cfg.own_reader
    )
    for s in statuses:
        print(one_line(
            f"{s.source}: branch {s.branch}, latest {s.tip[:7] or '?'}, indexed {s.indexed[:7] or 'never'}"
            f" | method {_pairs(s.methods)} | coverage {_pairs(s.coverage)}"
            f" | read by {' '.join(f'{k}@{v}' for k, v in s.analyzers.items()) or 'none'}"
            f" | links {s.links} | calls {s.calls}{f' | components {s.components}' if s.components else ''} | drawn by {_pairs(s.drawn_by)} | open gaps {_pairs(s.open_gaps)}"
        ))
        for kind, places in sorted(s.excluded.items()):
            print(told(one_line(f"  excluded {kind}={len(places)}")))
            for place in sorted(places):
                print(told(one_line(f"    {s.source}:{place}")))
        if s.not_read:
            print(_other_languages(list(s.not_read), s.not_read))
        if s.parsed:
            print(one_line(f"  read by parsing without its language server: {ctx.cfg.fallback_ok.get(s.source, 'no reason given')}"))
        if s.own_reader:
            print(one_line(f"  read by a program of yours: {s.own_reader}"))
        if note := s.problem or s.lag:
            print(one_line(f"  {note}"))
    if not statuses:
        print("no code source is registered")
    else:
        drawn = {k: sum(s.drawn_by.get(k, 0) for s in statuses) for k in ("tool", "model", "person")}
        gaps, _ = fillable_gaps(rows, ctx.pack, load_open_calls(ctx.fs, str(ctx.kb_dir)), statuses)
        print(
            f"relations drawn by {_pairs(drawn)}, not reviewed {sum(s.unreviewed for s in statuses)}"
            f" | open {sum(sum(s.open_gaps.values()) for s in statuses)}, for a model {len(gaps)}"
        )
    return 1 if any(s.problem for s in statuses) else 0


WAITING_SHOWN = 5


def print_waiting(ctx: KBContext, only: list[str]) -> None:
    """One line for each address that nobody has tied to a server: without it a map without links looks finished."""
    rows = _rows(ctx)
    source = {e["row_key"]: e["source"] for e in rows.table("evidence") if int(e["seq"]) == 1}
    open_ones = [
        (int(attrs["waits"]), str(source.get(f"node:{node['id']}", "?")), str(attrs.get("base") or "?"))
        for node in rows.table("node")
        if node["type"] == GAP and (attrs := attrs_of(node))["state"] == OPEN and attrs["reason"] == "base-unbound"
    ]
    waiting = sorted((x for x in open_ones if not only or x[1] in only), key=lambda x: (-x[0], x[1:]))
    for count, name, base in waiting[:WAITING_SHOWN]:
        kind = ("table use", "database") if base.startswith("db:") else ("call", "server")
        print(f"WAIT map {told(one_line(name))}: {count} {kind[0]}{'s' * (count != 1)} {'wait' if count != 1 else 'waits'} for "
              f"{told(one_line(base))}: which {kind[1]} is it?")
    if len(waiting) > WAITING_SHOWN:
        print(f"WAIT map {len(waiting) - WAITING_SHOWN} more")
    if waiting:
        print(f"  to answer{in_powershell(str(ctx.kb_dir))}: uv run scripts/map.py --kb {quoted(str(ctx.kb_dir))} --gaps --reason base-unbound")


def _to_read_submodule(ctx: KBContext, rows: Rows, source: str, inner: str) -> str:
    """The command after which the calls of `source` into its submodule at `inner` can be linked."""
    places = {str(s["name"]): Path(resolve_source(s, str(ctx.kb_dir), ctx.fs).location).resolve() for s in own_sources(rows.table("source"))}
    if source not in places:
        return ""
    folder, name = places[source] / inner, f"{source}-{inner.replace('/', '-')}"
    if known := next((n for n, place in places.items() if place.is_relative_to(folder)), ""):
        return one_line(f"{known} is its source, but it was not read at the commit that {source} pins; run{in_powershell(str(ctx.kb_dir))}: "
                        f"uv run scripts/map.py --kb {quoted(str(ctx.kb_dir))}")
    return one_line(f"to link the calls into it, register it{in_powershell(name, str(folder), str(ctx.kb_dir))}: "
                    f"uv run scripts/add_source.py {quoted(name)} {quoted(str(folder))} --kind code --kb {quoted(str(ctx.kb_dir))}, then run map.py again")


def _tool_gap_hint(reason: str, kind: str) -> str:
    script = "ddl.py" if kind in ("ddl", "db", "table") else "map.py"
    if reason == "parse-error":
        return f"Fix the syntax or parser configuration at the cited file, then rerun {script}."
    if reason == "target-not-indexed":
        return f"Index the target source and rerun {script}."
    return f"Make the cited file or definition readable by its analyzer, then rerun {script}."


def print_gaps(ctx: KBContext, reason: str | None, as_json: bool, gap_id: str | None = None) -> int:
    rows = _rows(ctx)
    if reason and reason not in ctx.pack.gap_reasons:
        print(f"FAIL map unknown reason {reason!r}; known: {', '.join(ctx.pack.gap_reasons)}", file=sys.stderr)
        return 2
    keys = {f"node:{n['id']}" for n in rows.table("node") if n["type"] == GAP and gap_id in (None, n["id"])}
    proofs: dict[str, list[dict[str, Any]]] = {}
    for evidence in rows.table("evidence"):
        if evidence["row_key"] in keys:
            proofs.setdefault(evidence["row_key"], []).append(evidence)
    gaps, earlier = [], answered_before(rows)
    for node in rows.table("node"):
        if node["type"] != GAP or (attrs := attrs_of(node))["state"] != OPEN or reason not in (None, attrs["reason"]):
            continue
        if gap_id is not None and gap_id != node["id"]:
            continue
        ordered = sorted(proofs.get(f"node:{node['id']}", []), key=lambda e: int(e["seq"]))
        proof = ordered[0] if ordered else None
        places = []
        for e in ordered:
            where = json.loads(e["locator_json"])
            places.append(f"{e['source']}:{where.get('path')}:{where.get('line')}")
        at = places[0] if places else "?"
        closer = ctx.pack.gap_reasons.get(attrs["reason"], "tool")
        gaps.append({"id": node["id"], "at": at, "places": places, "closed_by": closer, **attrs,
                     **({"tool_only": True, "hint": _tool_gap_hint(attrs["reason"], attrs.get("kind", ""))} if closer == "tool" else {}),
                     **({"to_read_it": _to_read_submodule(ctx, rows, str(proof["source"]), attrs["raw"])} if proof and attrs.get("kind") == SUBMODULE else {}),
                     **({"answered_before": told_before} if (told_before := earlier(node["id"])) else {})})
    if gap_id is not None and not gaps:
        print(f"FAIL map no open gap {told(one_line(gap_id))}", file=sys.stderr)
        return 1
    if as_json:
        print(json.dumps(gaps, ensure_ascii=False, indent=2))
        return 0
    print(f"open gaps ({len(gaps)})")
    for g in gaps:
        request = " ".join(str(g[k]) for k in ("method", "path", "base", "raw") if g.get(k))
        candidates = ", ".join(json.loads(g["candidates"])) if g.get("candidates") else ""
        print(
            f"  [{g['reason']}] {told(one_line(g['at']))} {told(one_line(request))} (needs {g['rel']}, closed by {g['closed_by']}, waits {g['waits']})"
            + (f" candidates: {told(one_line(candidates))}" if candidates else "")
        )
        for place in g["places"][1:]:
            print(f"    {told(one_line(place))}")
        if g.get("answered_before"):
            print(f"    answered before: {told(one_line(', '.join(g['answered_before'])))}, which does not fit what is asked now")
        if g.get("tool_only"):
            print(f"    tool-only: {g.get('to_read_it') or g['hint']}")
        else:
            print(f"    --gap {quoted(g['id'])}{in_powershell(g['id'])}")
        if g.get("to_read_it") and not g.get("tool_only"):
            print(f"    {g['to_read_it']}")
    return 0


def print_fillable(ctx: KBContext, reason: str | None, only: list[str], limit: int, after: str) -> int:
    rows = _rows(ctx)
    known = {str(s["name"]) for s in own_sources(rows.table("source"))}
    if wrong := [x for x in only if x not in known] + ([reason] if reason and reason not in ctx.pack.gap_reasons else []):
        print(f"FAIL map unknown source or reason: {', '.join(wrong)}", file=sys.stderr)
        return 2
    statuses = source_status(rows, ctx.pack, make_vcs_by_kind()["code"], ctx.fs, str(ctx.kb_dir), own_reader=ctx.cfg.own_reader)
    gaps, skipped = fillable_gaps(rows, ctx.pack, load_open_calls(ctx.fs, str(ctx.kb_dir)), statuses)
    gaps = sorted([*gaps, *open_screens(rows, ctx.pack, skipped)], key=lambda g: str(g["id"]))
    if only:
        gaps = [g for g in gaps if g["at"].partition(":")[0] in only]
        skipped = {name: why for name, why in skipped.items() if name in only}
    gaps = [g for g in gaps if reason in (None, g["reason"])]
    rest = [g for g in gaps if g["id"] > after]
    batch = rest[:limit]
    for gap in batch:
        if gap["rel"] == "binding" and gap.get("base", "").startswith("db:"):
            gap["places"] = offered_places(rows, code_sources(rows, ctx.pack, ctx.fs, str(ctx.kb_dir)), gap["candidates"])
        elif gap["rel"] == "binding":
            client = gap["at"].partition(":")[0]
            gap["prefixes"] = offered_prefixes(ctx.fs, rows, str(ctx.kb_dir), client, gap.get("base", ""))
    more = {"open": len(gaps), "next": batch[-1]["id"] if len(rest) > limit else None, "not_listed": skipped}
    lines = ",\n".join(json.dumps(g, ensure_ascii=False) for g in batch)  # one gap a line: short to read
    print(f'{{"gaps": [\n{lines}\n], {json.dumps(more, ensure_ascii=False)[1:]}')
    return 0


def program_lines(found: RouteMap) -> list[str]:
    """What Noir did with each source. Its problem is said, and that it found none is no proof."""
    lines = []
    for name, read in found.programs.items():
        said = f"{read.program} read {name}: {len(read.routes)} APIs, and {len(read.gaps)} more whose address is open"
        if read.known:
            said += f", {read.known} left out that Gungye Wiki reads itself"
        if read.left_out:
            said += f", {read.left_out} left out that are no HTTP API or have no place in the code"
        lines.append(said + (". None is certain: it also lists what the server never registers, and a prefix from the environment may be missing"
                             if read.routes or read.gaps else ". That does not show that there is none"))
        if read.not_read:
            lines.append(f"WARN map {name}: {read.program} could not read all of it: {read.not_read}. APIs may be missing from the map")
    left = Counter(route.repo for route in found.routes if route.left)
    lines += [f"NOTE map {name}: OWASP Noir did not {'read all of it' if name in found.programs else 'run'} this time: {count} APIs that it found before "
              "were not looked at again; their stored rows were left as they are" for name, count in left.items()]
    return [told(one_line(mask_values(line))) for line in lines]


def _template_notices(found: RouteMap) -> list[str]:
    return [one_line(f"{repo}: server template links not read: {n}")
            for repo, n in sorted(template_unread_counts(found.gaps).items())]


def _tell_run(done: DrawOutcome) -> None:
    """What the run did with each source, before what it wrote."""
    for use in done.found.servers:
        if (use.source, use.language) in done.found.not_started:
            continue  # it was not started: its earlier answers still hold
        print(one_line(f"language server {server_line(use)}"))
    active_uses = [u for u in done.found.servers if (u.source, u.language) not in done.found.not_started]
    if active_uses:
        used_n = sum(1 for u in active_uses if u.state == "used")
        unavailable_n = len(active_uses) - used_n
        fallback_n = sum(1 for u in active_uses if u.state != "used" and u.source not in done.failed)
        print(f"servers: used={used_n} unavailable={unavailable_n} fallback={fallback_n}")
    for name, parts in sorted(done.timings.items()):
        print(one_line(f"timing {name}: server_start={parts.get('server_start', 0.0):.2f}s query={parts.get('query', 0.0):.2f}s write={parts.get('write', 0.0):.2f}s"))
    for line in program_lines(done.found):
        print(line, file=sys.stderr if line.startswith("WARN") else sys.stdout)
    for line in _template_notices(done.found):
        print(line)
    for item in done.found.unread:
        if item.reason.startswith(("U01_", "U02_", "U03_", "U04_", "U05_")):
            print(one_line(f"WARN map {item.repo}: {item.file}:{item.span[0] or 1} {item.reason}"), file=sys.stderr)
    for name, why in done.failed.items():
        print(one_line(f"FAIL map {name}: {why}; its stored rows were left as they are"), file=sys.stderr)
    for h in done.found.health:
        if h.status == "low":
            print(one_line(f"WARN map {h.repo}: text search finds {h.sites} {h.side} sites, parsed {h.found}"), file=sys.stderr)
    for name, c in done.inside.items():
        print(f"calls inside {one_line(name)}: {c.certain} certain, {c.uncertain} uncertain ({c.choice} with candidates), {c.outside} to names it does not define, "
              f"{c.by_server + c.by_receiver} to a library ({c.by_server} by the language server, {c.by_receiver} by the type they are called on)")
        if c.components_linked or c.components_open or c.components_outside:
            print(f"components inside {one_line(name)}: {c.components_linked} linked, {c.components_open} open, {c.components_outside} of libraries")
        for path, lost in sorted(c.unaccounted.items()):
            print(one_line(f"WARN map {name}: {path}: {lost} calls read but not accounted for; this is a mistake of this program"), file=sys.stderr)
    if done.unchanged:
        what = "nothing was read" if not done.found.read_by else "their calls were not read again"
        print(f"unchanged since the last run, {what}: {one_line(', '.join(done.unchanged))}")
    for name, readers in done.found.reused.items():
        print(f"same files and tools as last time in {one_line(name)}, not read again: {' '.join(readers)}")


def _tell_left_out(written: MapOutcome) -> None:
    """What the pack of this KB cannot hold, and what to add to it."""
    if written.relations_left_out:
        print(f"NOTE map {len(written.relations_left_out)} relation(s) were left out, the other rows were stored: "
              "the pack of this KB does not join their two types")
        for said in written.relations_left_out[:_NAMED]:
            print(one_line(f"  {said}"))
        if len(written.relations_left_out) > _NAMED:
            print(f"  and {len(written.relations_left_out) - _NAMED} more")
    if written.schedules_left_out:
        print(f"NOTE map {written.schedules_left_out} scheduled start(s) (@Scheduled) were left out: the pack of this KB does not know "
              "them. To have them, add to its types.toml:\n"
              '  [types.schedule]\n  label_ko = "예약 시각"\n  fields = { when = "text", setting = "text?" }\n  writer = "tool"\n'
              '  [rels.runs_at]\n  label_ko = "정해진 시각에 시작"\n  src = ["function"]\n  dst = ["schedule"]\n  writer = "tool"\n'
              '  and "schedule" to node_types of [kinds.code] in its evidence.toml; then run map.py again')
    if written.components_left_out:
        print(f"NOTE map {written.components_left_out} use(s) of a component (<X/>) were left out: the pack of this KB does not know "
              "the relation. To have them, add to its types.toml:\n"
              '  [rels.uses_component]\n  label_ko = "컴포넌트 사용"\n  src = ["function", "class", "module"]\n'
              '  dst = ["function", "class"]\n  writer = "tool"\n'
              '  and component-unresolved = "tool" under its [gap_reasons]; then run map.py again')


def draw_into_kb(
    ctx: KBContext, only: list[str], dry_run: bool, choice: str, full: bool, last: bool = True,
    leave: Mapping[str, str] | None = None, failed: list[tuple[str, str]] | None = None,
    preview: list[dict[str, object]] | None = None,
) -> int:
    """`preview` receives the whole list of a dry run. `last`: no other step follows, so the state and the next command are printed. `leave`: sources not to
    open, with the reason. `failed` receives (source or "", why) of what went wrong."""
    failed = [] if failed is None else failed
    vcs = make_vcs_by_kind()["code"]
    readings = make_readings(ctx.cfg, ctx.kb_dir)
    assets = None if ctx.cfg.cache == "null" else RobloxAssetCache(default_cache_dir())
    unity_assets = None if ctx.cfg.cache == "null" else UnityAssetCache(default_cache_dir())
    servers = make_servers(choice, readings, full)
    try:
        done = draw_map(
            ctx.fs, ctx.codec, ctx.pack, ctx.check_rows, vcs, make_evidence_adapters(ctx.kb_dir)["code"],
            lambda pinned: CommitSourceTree(vcs, pinned, assets, unity_assets), make_readers(servers),
            kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), only=only,
            fallback_ok=ctx.cfg.fallback_ok, servers=servers, pinned=pinned_versions(),
            source_bindings=ctx.cfg.source_bindings,
            callers=make_callers(servers), full=full, dry_run=dry_run,
            readings=readings, leave=leave, scan=ImportScan(), program=find_noir(),
            timer=time.monotonic,
            extras=lambda *args: _extras(*args, relations=frozenset(ctx.pack.rels)),
            extra_files=ValueFiles() if "joined" in ctx.pack.rels else None,
        )
    finally:
        if servers is not None:
            servers.close()
    failed += done.failed.items()
    failed += [("", error) for error in done.written.errors]
    failed += [(r.source, r.format()) for r in done.written.refused]
    _tell_run(done)
    written = done.written
    for error in written.errors:
        print(one_line(f"FAIL map {error}"), file=sys.stderr)
    if not written.ok:
        return 1
    other = {f"{u.repo}:{u.file}": language for u in done.found.unread if (language := language_without_reader(u.file))}
    not_read = [u for u in done.found.unread if u.reason.startswith("parse_error")]
    print(
        f"{'ok' if not done.failed else 'FAIL'} map{' (dry run, nothing written)' if dry_run else ''}"
        f" calls={done.calls} routes={written.routes} links={written.links} open_gaps={written.gaps}"
        f" function_calls={written.calls} overrides={written.overrides}"
        f" uncalled_routes={len(done.found.uncalled)} files_failed_to_parse={len(not_read)} files_in_other_languages={len(other)}"
        f" deleted={len(written.deleted)} lowered={len(written.lowered)} contradicted={len(written.contradicted)}"
        f" refused={len(written.refused)}"
        f"{f' renamed={len(written.renamed)}' if written.renamed else ''}"
    )
    if done.open_gaps_by_source:
        per_source = " ".join(f"{name}={count}" for name, count in done.open_gaps_by_source.items())
        print(one_line(f"open gaps by source: {per_source} (total={sum(done.open_gaps_by_source.values())})"))
    if written.without_comment:
        print(f"  {len(written.without_comment)} reviewed definitions keep the words that were reviewed; the comment in the code is added"
              " when their code changes")
    for key in written.reworded:
        print(one_line(f"  the comment in the code has changed, review it again: {key}"))
    tell_renamed(written.renamed, written.unclear, written.again, str(ctx.kb_dir))
    _tell_left_out(written)
    passed_over = [u for u in left_unread(done.found.unread) if u in not_read or u.reason in _SAID]
    for item in passed_over[:_NAMED]:
        why = _SAID.get(item.reason) or item.reason.removeprefix("parse_error: ")
        print(one_line(f"  not read {item.repo}:{item.file}: {why}"))
    if len(passed_over) > _NAMED:
        print(f"  not read: {len(passed_over) - _NAMED} more, {len(passed_over)} in all")
    if other and dry_run:
        print(_other_languages(list(other), other))
    for label, items in (("lowered", written.lowered), ("contradicted", written.contradicted)):
        for named in items:
            print(one_line(f"  {label} {named}"))
    if dry_run:
        files = left_unread(done.found.unread)
        print_vanishing(written.vanishing, files)
        if preview is not None:
            preview.append({"vanishing": [asdict(v) for v in written.vanishing], "not_read": [asdict(u) for u in files]})
    code = report_refused(written.refused)
    for step in AFTER_DRAW:
        code = max(code, step(ctx, only, dry_run, full, leave, failed))
    servers = make_servers(choice, readings, full)  # a server starts only when it is asked
    try:
        code = max(code, draw_fields_into_kb(ctx, dry_run, full, servers, pinned_versions(), leave, failed))
    finally:
        if servers is not None:
            servers.close()
    for name, kind, was, now in written.fallen:
        print(one_line(f"WARN map {name}: {kind} fell from {was} to {now} since the last map"))
    print_libraries(ctx, done, only)
    if not dry_run:
        print_waiting(ctx, only)
    if dry_run or not last:
        return 1 if done.failed else code
    print_status(ctx)
    for line in drawn_again_now(ctx):
        print(f"WARN map {line}")
    print(f"next{in_powershell(str(ctx.kb_dir))}: uv run scripts/build.py --kb {quoted(str(ctx.kb_dir))}")
    return 1 if done.failed else code


@closes_snapshots("map")
@telling_slow_files("map")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Map client HTTP calls to server routes.")
    add_kb_option(parser, preview=True, what="KB folder, or a name on your list; without it the map is only printed", reads=True)
    parser.add_argument("--source", action="append", default=[], metavar="NAME[=DIR]")
    parser.add_argument("--config", help="TOML file binding base URLs to server sources")
    parser.add_argument("--json", action="store_true", help="print JSON (preview and --gaps)")
    parser.add_argument("--servers", choices=["auto", "off"], default="auto",
                        help="auto: ask the language servers first; off: parse only (a KB then needs [fallback_ok])")
    parser.add_argument("--full", action="store_true", help="with --kb: read unchanged sources again")
    parser.add_argument("--dry-run", action="store_true", help="with --kb: report the changes, write nothing")
    parser.add_argument("--follow", action="append", default=[], metavar="TABLE.COLUMN",
                        help="with --kb: store what the code does with this value, also when it is empty; takes the id of an item of a body too")
    parser.add_argument("--status", action="store_true", help="with --kb: what is indexed and linked")
    parser.add_argument("--gaps", action="store_true", help="with --kb: list the open gaps")
    parser.add_argument("--gap", metavar="ID", help="with --kb: show all locations of one open gap")
    parser.add_argument("--fillable", action="store_true", help="with --gaps: JSON of those a model may fill")
    parser.add_argument("--limit", type=int, help="with --fillable: gaps in one batch (default 20)")
    parser.add_argument("--after", default="", metavar="GAP_ID", help="with --fillable: go on after this gap")
    parser.add_argument("--reason", help="with --gaps: only this reason code")
    args = parser.parse_args(argv)
    if args.gap is not None:
        if args.fillable:
            parser.error("--gap cannot be combined with --fillable")
        args.gaps = True
    if args.kb:
        return kb_main(parser, args)
    if args.dry_run or args.full or args.status or args.gaps or args.reason or args.fillable or args.follow:
        parser.error("--dry-run, --full, --follow, --status, --gaps and --reason need --kb")
    if not args.source:
        parser.error("give --kb DIR, or --source NAME=DIR for a preview")

    sources: dict[str, str] = {}
    for item in args.source:
        name, _, folder = item.partition("=")
        if not name or not folder or not os.path.isdir(folder):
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
        print(one_line(f"FAIL map {error}"), file=sys.stderr)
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
        found = build_route_map(readable, LocalSourceTree(), make_readers(servers), config, servers, scan=ImportScan(),
                                program=find_noir(), timer=time.monotonic, extras=_extras, extra_files=ValueFiles())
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
