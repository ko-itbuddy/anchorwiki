"""A statement in a function without a name belongs to that function when a route is served by it."""

from __future__ import annotations

from dataclasses import replace

from gungye_wiki.adapters.route_map.express_routes import ExpressRouteReader
from gungye_wiki.adapters.route_map.laravel_routes import LaravelRouteReader
from gungye_wiki.domain.route_map import MapConfig
from gungye_wiki.domain.table_access import Spot, TableUse

VERSION = f"{ExpressRouteReader.version}+{LaravelRouteReader.version}"


def with_handlers(use: TableUse, files: dict[str, str], reader: ExpressRouteReader | LaravelRouteReader) -> TableUse:
    """`use` with the name that the map gives such a function (domain/nameless.py)."""
    spots = {x.spot for x in use.accesses} | {x.spot for x in use.unsure} | {x.spot for x in use.statements}
    if not any(spot.nameless for spot in spots):
        return use
    given = {one.at: one for one in reader.read("", {f: t for f, t in files.items() if reader.language(f)}, MapConfig()).nameless}

    def named(spot: Spot) -> Spot:
        one = next((given[at] for place in reversed(spot.nameless) if (at := (spot.file, *place)) in given), None)
        if one is not None:
            return replace(spot, qualname=one.name, kind="function", lines=one.lines, nameless=())
        return replace(spot, nameless=()) if spot.qualname else spot

    known = {spot: named(spot) for spot in spots}
    return replace(
        use, accesses=[replace(x, spot=known[x.spot]) for x in use.accesses], unsure=[replace(x, spot=known[x.spot]) for x in use.unsure],
        statements=[replace(x, spot=known[x.spot]) for x in use.statements])
