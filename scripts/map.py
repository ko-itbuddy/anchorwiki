"""CLI: uv run scripts/map.py --source <name>=<dir> [--source ...] [--config <file>] [--json]

Links client HTTP calls to server route handlers across repositories and lists what
could not be joined. Reads only; writes nothing into any knowledge base.

Config (TOML):
  [base_urls]                      # base-URL variable or origin -> path prefix
  API_BASE = "/api"
  "settings.SHOP_URL" = { prefix = "/api", source = "shop" }
  [sources.shop]
  prefix = ""                      # context path of every route of this source
  file_prefixes = { "routes/api.php" = "/api" }

Exit codes: 0 = map printed, 2 = bad arguments or config.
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
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.application.map_uc import RouteMap, build_route_map  # noqa: E402
from kagkit.domain.route_map import Call, MapConfig, Route, show_path  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def _fact(item: Call | Route) -> dict[str, object]:
    data = asdict(item)
    data["path"] = show_path(item.path)
    data.pop("only_source", None)
    return data


def as_data(found: RouteMap) -> dict[str, object]:
    return {
        "links": [{"call": _fact(x.call), "route": _fact(x.route)} for x in found.links],
        "gaps": [asdict(g) for g in found.gaps],
        "uncalled_routes": [_fact(r) for r in found.uncalled],
        "coverage": {"scanned": found.scanned, "not_read": [asdict(u) for u in found.unread]},
    }


def as_text(found: RouteMap) -> str:
    lines = [f"links ({len(found.links)})"]
    for link in found.links:
        c, r = link.call, link.route
        lines.append(
            f"  {c.repo}:{c.file}:{c.line} {c.verb} {show_path(c.path)}"
            f" -> {r.repo}:{r.file}:{r.line} {r.handler}"
        )
    lines.append(f"gaps ({len(found.gaps)})")
    for g in found.gaps:
        request = " ".join(part for part in (g.verb, g.path) if part)
        lines.append(
            f"  [{g.reason}] {g.side} {g.repo}:{g.file}:{g.line}"
            + (f" {request}" if request else "")
            + (f" ({g.detail})" if g.detail else "")
        )
    lines.append(f"uncalled routes ({len(found.uncalled)})")
    for r in found.uncalled:
        lines.append(f"  {r.repo}:{r.file}:{r.line} {r.verb} {show_path(r.path)} {r.handler}")
    lines.append("coverage")
    for repo, counts in found.scanned.items():
        summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "nothing"
        lines.append(f"  {repo}: scanned {summary}")
    for (repo, reason), count in sorted(Counter((u.repo, u.reason) for u in found.unread).items()):
        names = sorted(u.file for u in found.unread if (u.repo, u.reason) == (repo, reason))
        more = f" (+{count - 5} more, see --json)" if count > 5 else ""
        lines.append(f"  {repo}: not read {count} [{reason}] {', '.join(names[:5])}{more}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Map client HTTP calls to server routes.")
    parser.add_argument("--source", action="append", required=True, metavar="NAME=DIR")
    parser.add_argument("--config", help="TOML file mapping base URLs and prefixes")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)

    sources: list[tuple[str, str]] = []
    for item in args.source:
        name, _, folder = item.partition("=")
        if not name or not folder or not Path(folder).is_dir():
            parser.error(f"--source needs NAME=DIR with an existing directory: {item}")
        if name in dict(sources):
            parser.error(f"duplicate source name: {name}")
        sources.append((name, folder))
    try:
        config = load_config(args.config) if args.config else MapConfig()
    except (OSError, ValueError) as error:
        parser.error(f"config: {error}")

    readers = (TsCallReader(), SpringRouteReader(), LaravelRouteReader())
    found = build_route_map(sources, LocalSourceTree(), readers, config)
    print(json.dumps(as_data(found), ensure_ascii=False, indent=2) if args.json else as_text(found))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
