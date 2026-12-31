"""Base addresses: what the client's calls and the server's routes say about a binding.

A binding is a claim that a base address of a client stands for a path of a server. The calls that
wait for it can test that claim. `draw_map` keeps them, and the settings that put a path before the
routes of a server, in `<kb>/.state/requests.json` on this machine; the routes are rows of the KB.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.index_uc import INDEX
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.model import Locator, Rows, canonical_json
from gungye_wiki.domain.node_id import source_of
from gungye_wiki.domain.refuted import without_refuted
from gungye_wiki.domain.route_map import Call, Fit, Prefix, Route, fit_of, fitting_prefixes, split_path
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.protocols import EvidenceAdapter, VersionControl, WorkspaceFS

REQUESTS_REL = ".state/requests.json"
_FORMAT = 1
_FOR_A_PERSON = "needs a person: review.py add --by-person"
_OTHER_BASES = ("db:", "mq:")  # connections, not addresses of requests


@dataclass(frozen=True)
class Requests:
    """The requests a source sends and the prefixes it serves under, true for one content."""

    tree: str
    calls: tuple[Call, ...] = ()
    prefixes: tuple[Prefix, ...] = ()


def save_requests(fs: WorkspaceFS, kb_dir: str, read: Mapping[str, Requests], sources: Sequence[str]) -> None:
    """Replace what is kept of the sources in `read`; drop sources that are no longer registered."""
    kept = {n: x for n, x in load_requests(fs, kb_dir).items() if n in sources}
    data = {
        name: {
            "tree": item.tree,
            "calls": sorted([c.base, c.verb, "/".join(c.path), c.file, c.line] for c in item.calls),
            "prefixes": sorted([p.path, p.file, p.line] for p in item.prefixes),
        }
        for name, item in sorted({**kept, **read}.items())
    }
    fs.mkdir(fs.join_path(kb_dir, ".state"))
    fs.replace_text(fs.join_path(kb_dir, REQUESTS_REL), canonical_json({"format": _FORMAT, "sources": data}) + "\n")


def load_requests(fs: WorkspaceFS, kb_dir: str) -> dict[str, Requests]:
    """What this machine knows; nothing when the file is missing, broken or of another format."""
    try:
        data = json.loads(fs.read_text(fs.join_path(kb_dir, REQUESTS_REL)))
        if data["format"] != _FORMAT:
            return {}
        return {
            name: Requests(
                item["tree"],
                tuple(Call(name, file, int(line), verb, split_path(path), base) for base, verb, path, file, line in item["calls"]),
                tuple(Prefix(name, path, file, int(line)) for path, file, line in item["prefixes"]),
            )
            for name, item in data["sources"].items()
        }
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _usable(rows: Rows, known: Mapping[str, Requests]) -> dict[str, Requests]:
    """Those that belong to the stored map: bindings may have changed since, the files and routes not."""
    index = {attrs["source"]: attrs for n in rows.find("node", type=INDEX) if (attrs := attrs_of(n))}
    return {name: item for name, item in known.items() if name in index and index[name]["tree"] == item.tree}


def _routes(rows: Rows) -> dict[str, list[Route]]:
    found: dict[str, list[Route]] = {}
    for node in without_refuted(rows).table("node"):
        if node["type"] == "route":
            attrs, server = attrs_of(node), source_of(str(node["id"]))
            found.setdefault(server, []).append(Route(server, "", 0, attrs["method"], split_path(attrs["path"]), ""))
    return found


def binding_problem(
    fs: WorkspaceFS, rows: Rows, kb_dir: str, row: Mapping[str, Any] | None, by_person: bool = False, host: str = ""
) -> str:
    """Why this binding cannot be confirmed; "" when it can, or when the row is no binding of an address.

    A model's review is enough only when every call fits and no other address fits as many. A person
    can also decide a tie or a partial fit, but not for an address when another one fits more calls.
    `host` says why nothing shows that the host in the address is this server: that needs a person too.
    """
    if row is None or row.get("type") != "binding":
        return ""
    attrs = attrs_of(dict(row))
    client, base, server, prefix = (str(attrs.get(k) or "") for k in ("client", "base", "server", "prefix"))
    unknown_host = f"{host}, or it {_FOR_A_PERSON}" if host and not by_person else ""
    if base.startswith(_OTHER_BASES):
        return unknown_host
    if not any(attrs_of(n)["source"] == server for n in rows.find("node", type=INDEX)):
        return f"server {server!r} is not indexed, so nothing shows that {base!r} leads to it; run map.py first"
    listed = _usable(rows, load_requests(fs, kb_dir)).get(client)
    if listed is None:
        return f"the requests of {client!r} are not known on this machine or are from other files; run map.py --full first"
    calls = [c for c in listed.calls if c.base == base]
    routes = _routes(rows)
    this = fit_of(calls, routes.get(server, []), prefix)
    said = f"{this.calls} of the {len(calls)} calls to {base!r} in {client!r} match a route of {server!r} with the prefix {prefix!r}"
    # This server's own prefixes come first, so that `max` names one of them when several are as good.
    others = [
        (name, fit) for name in sorted(routes, key=lambda n: (n != server, n))
        for fit in fitting_prefixes(calls, routes[name])
        if (name, split_path(fit.prefix)) != (server, split_path(prefix))
    ]

    def named(where: str, fit: Fit) -> str:
        return f"the prefix {fit.prefix!r}" + (f" of {where!r}" if where != server else "")

    # A word of the call that only fits as the value of a route parameter is no proof against this one.
    where, better = max(others, key=lambda x: x[1].exact, default=("", Fit("", 0, 0)))
    if better.exact > this.calls:
        return f"{said}; {named(where, better)} fits more ({better.exact} of {len(calls)})"
    if not this.calls:
        if not others:
            return f"{said}, and no other prefix would match either"
        where, better = max(others, key=lambda x: x[1].calls)
        return f"{said}; {named(where, better)} fits more ({better.calls} of {len(calls)})"
    if by_person or unknown_host:
        return unknown_host
    rival = next((x for x in others if x[1].calls > this.calls or x[1].calls == this.calls and x[1].exact >= this.exact), None)
    if rival:
        return f"{said}; {named(*rival)} fits as well ({rival[1].calls} of {len(calls)}), and that {_FOR_A_PERSON}"
    return "" if this.calls == len(calls) else f"{said}; a partial fit {_FOR_A_PERSON}"


def offered_prefixes(fs: WorkspaceFS, rows: Rows, kb_dir: str, client: str, base: str, limit: int = 3) -> list[dict[str, Any]]:
    """For a base address without a binding: the servers and prefixes with which its calls have routes."""
    known = _usable(rows, load_requests(fs, kb_dir))
    if client not in known or base.startswith(_OTHER_BASES):
        return []
    calls = [c for c in known[client].calls if c.base == base]
    found: list[dict[str, Any]] = []
    for server, routes in sorted(_routes(rows).items()):
        settings = known[server].prefixes if server in known else ()
        for fit in fitting_prefixes(calls, routes)[:limit]:
            said = [p for p in settings if _is_part(p.path, fit.prefix)]
            found.append({
                "server": server, "prefix": fit.prefix, "matches": fit.calls, "of": len(calls),
                "settings": [f"{server}:{p.file}:{p.line} {p.path}" for p in said],
            })
    # The same number of matches: a prefix that a setting of the server states comes first.
    return sorted(found, key=lambda x: (-x["matches"], not x["settings"], len(x["prefix"])))[:limit]


def _is_part(piece: str, prefix: str) -> bool:
    small, big = split_path(piece), split_path(prefix)
    return any(big[i:i + len(small)] == small for i in range(len(big) - len(small) + 1)) if small else False


def binding_evidence(
    fs: WorkspaceFS, rows: Rows, vcs: VersionControl, adapter: EvidenceAdapter, kb_dir: str, row: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """The settings lines of the server that state a part of the prefix of this binding."""
    attrs = attrs_of(dict(row))
    server, prefix = str(attrs.get("server") or ""), str(attrs.get("prefix") or "")
    listed = _usable(rows, load_requests(fs, kb_dir)).get(server)
    raw = next((s for s in own_sources(rows.table("source")) if s["name"] == server), None)
    if listed is None or raw is None:
        return []
    src = resolve_source(raw, kb_dir, fs)
    if vcs.blob_sha(src, vcs.head(src), "") != listed.tree:
        return []
    found = []
    for said in listed.prefixes:
        if _is_part(said.path, prefix):
            where = Locator("code", {"path": said.file, "line": said.line, "line_end": said.line})
            found.append({
                "kind": src.kind, "source": server, "locator_json": where.to_json(), "anchor_json": adapter.anchor(src, where).to_json(),
            })
    return found
