"""CLI: uv run --extra map scripts/map.py --source <name>=<dir> [--source ...] [--config <file>] [--json]

Links client HTTP calls to server route handlers across repositories and lists what
could not be joined. Reads only; writes nothing into any knowledge base. A source with
an `origin` remote is read from the pushed remote state, not from the folder.

A call is linked only when a binding ties its base URL to a server source (TOML):
  [sources.web.bindings]
  "environment.API_URL" = { server = "shop", prefix = "/api" }
  "/" = { server = "shop" }        # calls written as a bare absolute path
  [sources.shop]
  branch = "main"                  # default: the default branch of origin
  prefix = ""                      # context path; default: read from the source
  file_prefixes = { "routes/api.php" = "/api" }   # default: read from providers/bootstrap

Exit codes: 0 = map printed, 1 = parsers missing, or a source has call or route sites
that produced no fact at all, 2 = bad arguments or config, 4 = origin unreachable.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.route_map.config_toml import load_config  # noqa: E402
from kagkit.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from kagkit.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from kagkit.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from kagkit.adapters.route_map.syntax import MissingParsers, require_parsers  # noqa: E402
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.application.map_uc import RouteMap, build_route_map  # noqa: E402
from kagkit.domain.route_map import Call, MapConfig, Route, show_path  # noqa: E402
from scripts._wiring import closes_snapshots, read_at_origin  # noqa: E402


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
    return "\n".join(lines)


@closes_snapshots("map")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Map client HTTP calls to server routes.")
    parser.add_argument("--source", action="append", required=True, metavar="NAME=DIR")
    parser.add_argument("--config", help="TOML file binding base URLs to server sources")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)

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

    readers = (TsCallReader(), SpringRouteReader(), LaravelRouteReader())
    found = build_route_map(readable, LocalSourceTree(), readers, config)
    if args.json:
        print(json.dumps(as_data(found, commits), ensure_ascii=False, indent=2))
    else:
        print(as_text(found, commits))
    code = 0
    for h in found.health:
        if h.status != "ok":
            level = "FAIL" if h.status == "empty" else "WARN"
            code = 1 if h.status == "empty" else code
            print(f"{level} map {h.repo}: text search finds {h.sites} {h.side} sites, parsed {h.found}",
                  file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
