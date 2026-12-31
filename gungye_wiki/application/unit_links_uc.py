"""The links of the tickets, pages and screens that were just read, as relations. Each cites the line of every snapshot that says it.

What is linked to and was never read stands under its key, title or number, so that it is named and not left out. Of the
snapshots that are read again, what they no longer say goes; what a person wrote or somebody reviewed stays.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.design_unit import sanitize_unit_slug
from gungye_wiki.domain.model import Anchor, Locator, canonical_json
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.relation_values import COLUMN, WORD
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.unit_links import PAGE, SCREEN, TICKET, UnitLink, host_of

NOT_READ = "아직 가져오지 않음"
_KINDS = (TICKET, PAGE, SCREEN)


@dataclass(frozen=True)
class Said:
    """One snapshot and its links, each with the line it stands on."""

    node: str
    key: str  # of a ticket
    space: str  # of a page
    source: str
    kind: str
    locator: Locator
    anchor: Anchor
    links: tuple[tuple[int, UnitLink], ...]

    @property
    def url(self) -> str:
        return str(self.locator.data.get("origin_url") or "")


def _attrs(node: dict[str, Any]) -> dict[str, Any]:
    return json.loads(node["attrs_json"] or "{}")


def _is_a_name(node: dict[str, Any]) -> bool:
    """Whether the row stands for something that only a link names."""
    if node["type"] not in _KINDS or node["origin"] != "extract":
        return False
    return not _attrs(node).get("unit_id") and (node["type"] == TICKET or node["summary"] == NOT_READ)


def _of_a_link(item: dict[str, Any]) -> tuple[str, str] | None:
    """(source, file) of the snapshot whose link line a piece of evidence cites."""
    where = json.loads(item["locator_json"])
    return (str(item["source"]), str(where.get("file"))) if where.get("link") else None


def _title(space: str, title: str) -> str:
    return f"{space.casefold()}/{' '.join(title.split()).casefold()}"


def _name_id(kind: str, host: str, key: str) -> str:
    """The id of what was not read: the same for every link to it."""
    if kind == TICKET:
        return f"{TICKET}.{sanitize_unit_slug(f'jira-{key.lower()}')}"
    digest = hashlib.sha256(f"{host} {key}".encode()).hexdigest()[:8]
    return f"{kind}.{sanitize_unit_slug(f'link-{host}-{key}')[:60]}-{digest}"


class _Stored:
    """The units that were read, by what a link may call them. A key, number or title counts at its own site only."""

    def __init__(self, nodes: Sequence[dict[str, Any]], said: Sequence[Said]) -> None:
        self.by: dict[tuple[str, str], list[tuple[str, str]]] = {}  # (kind, key) -> (id, host)
        read = {s.node: s for s in said}
        for node in nodes:
            attrs, now = _attrs(node), read.get(node["id"])
            if now is None and not attrs.get("unit_id"):
                continue
            where = now.locator.data if now else attrs
            host = host_of(str(where.get("origin_url") or ""))
            for kind, key in self._keys(node, where, now.space if now else str(attrs.get("space_key") or "")):
                self.by.setdefault((kind, key), []).append((node["id"], "" if kind == SCREEN else host))

    @staticmethod
    def _keys(node: dict[str, Any], where: Any, space: str) -> Iterator[tuple[str, str]]:
        if key := str(where.get("ticket_key") or "").upper():
            yield TICKET, key
        if number := str(where.get("page_id") or ""):
            yield PAGE, number
            if space:
                yield PAGE, _title(space, str(node["label"]))
        if where.get("file_key") and where.get("node_id"):
            yield SCREEN, f"{where['file_key']}/{where['node_id']}"

    def find(self, kind: str, host: str, key: str) -> str | None:
        """None too when it could be one of several sites."""
        held = self.by.get((kind, key), [])
        if there := [nid for nid, at in held if at == host]:
            return there[0]
        maybe = [(nid, at) for nid, at in held if not at or not host]
        return maybe[0][0] if len({at for _, at in maybe}) == 1 else None


def _called(saying: Said, link: UnitLink) -> tuple[str, str]:
    """(host, key) of the other end. What has no address of its own stands at the site of the one that names it,
    but for a ticket that a page names: the page is at another service."""
    if link.kind == SCREEN:
        return "", link.other
    host = host_of(link.url)
    if link.kind == TICKET:
        return host or (host_of(saying.url) if saying.key else ""), link.other
    return host or host_of(saying.url), link.other or _title(link.space or saying.space, link.title)


def _named(saying: Said, link: UnitLink, node: str) -> dict[str, Any]:
    """The row of something that was not read."""
    if link.kind == TICKET:
        base = saying.url.rsplit("/", 1)[0] if saying.key else ""
        label, attrs = f"[{link.other}] {NOT_READ}", {"ticket_key": link.other, "origin_url": link.url or (f"{base}/{link.other}" if base else "")}
    elif link.kind == PAGE:
        label = f"{link.title or f'페이지 {link.other}'} ({NOT_READ})"
        attrs = {"page_id": link.other, "space_key": link.space or ("" if link.url else saying.space), "origin_url": link.url}
    else:
        file, _, view = link.other.partition("/")
        label, attrs = f"화면 {view} ({NOT_READ})", {"origin_url": f"https://www.figma.com/design/{file}/unit?node-id={view.replace(':', '-')}"}
    return {"id": node, "type": link.kind, "label": label, "summary": NOT_READ, "attrs_json": canonical_json({"unit_id": "", **attrs}),
            "origin": "extract", "confidence": "heuristic"}


def _values(pack: Pack, link: UnitLink, before: dict[str, Any] | None, reviewed: bool) -> dict[str, str]:
    """The word of the service for the link, where the pack has a field for it. A relation that was reviewed without it stays so."""
    if before is not None and reviewed:
        return {COLUMN: before[COLUMN]} if COLUMN in before else {}
    return {COLUMN: canonical_json({WORD: link.words})} if link.words and WORD in pack.rels[link.rel].fields else {}


def link_units(working: Any, pack: Pack, said: Sequence[Said], values: bool = False) -> tuple[int, int]:
    """(relations that are said now, things that only a link names and that were not there before). `values`: whether the files of
    this knowledge base can hold what a relation says of itself."""
    read_again = {(s.source, str(s.locator.data.get("file"))) for s in said}
    reviewed = {str(review["row_key"]) for review in working.table("review")}
    stored = _Stored([n for n in working.table("node") if n["type"] in (*_KINDS, "component")], said)

    old = [e for e in working.table("evidence") if e["row_key"] not in reviewed and _of_a_link(e) in read_again]
    if old:
        dropped = {(e["row_key"], e["seq"]) for e in old}
        working.set_table("evidence", [e for e in working.table("evidence") if (e["row_key"], e["seq"]) not in dropped])
    seqs: dict[str, int] = {}
    for item in working.table("evidence"):
        seqs[item["row_key"]] = max(seqs.get(item["row_key"], 0), int(item["seq"]))
    _put_in_place(working, pack, stored, reviewed, seqs)

    def cite(row_key: str, saying: Said, line: int, link: UnitLink) -> None:
        if row_key in reviewed:
            return
        seqs[row_key] = seqs.get(row_key, 0) + 1
        sentence = link.said(saying.key)
        data = {**saying.locator.data, "link": True, "line": line, **({"said": sentence} if sentence else {}), **({"by": link.by} if link.by else {})}
        working.upsert("evidence", {
            "row_key": row_key, "seq": seqs[row_key], "kind": saying.kind, "source": saying.source,
            "locator_json": Locator(kind=saying.locator.kind, data=data).to_json(), "anchor_json": saying.anchor.to_json()})

    now: set[str] = set()
    named: set[str] = set()
    for saying in sorted(said, key=lambda s: (s.source, str(s.locator.data.get("file")))):
        mine = working.get("node", (saying.node,))["type"]
        for line, link in saying.links:
            host, key = _called(saying, link)
            other = stored.find(link.kind, host, key)
            if other == saying.node:
                continue
            theirs = working.get("node", (other,))["type"] if other else link.kind
            spec = pack.rels.get(link.rel)
            if spec is None or theirs not in pack.node_types or not spec.allows(*((mine, theirs) if link.outward else (theirs, mine))):
                continue
            if other is None:
                other = _name_id(link.kind, host, key)
                if (there := working.get("node", (other,))) and not _is_a_name(there):  # the same key at another site
                    other = f"{link.kind}.{sanitize_unit_slug(f'link-{host}-{key.lower()}')}"
            if working.get("node", (other,)) is None:
                working.upsert("node", _named(saying, link, other))
                named.add(other)
            src, dst = (saying.node, other) if link.outward else (other, saying.node)
            if link.rel == "relates_to":
                src, dst = sorted((src, dst))  # it reads the same both ways: one row, whichever end says it
            row = {"src": src, "rel": link.rel, "dst": dst}
            before = working.get("edge", (src, link.rel, dst))
            if before is not None and before["origin"] != "extract":
                continue
            row_key = row_key_for_row("edge", row)
            more = _values(pack, link, before, row_key in reviewed) if values and row_key not in now else {}
            if row_key in now and before and COLUMN in before:  # another line says the same link: the first one has the word
                more = {COLUMN: before[COLUMN]}
            working.upsert("edge", {**row, "origin": "extract", "confidence": before["confidence"] if before else "heuristic", **more})
            now.add(row_key)
            cite(row_key, saying, line, link)

    _drop_unsaid(working, {e["row_key"] for e in old} - now)
    return len(now), len(named)


def _put_in_place(working: Any, pack: Pack, stored: _Stored, reviewed: set[str], seqs: dict[str, int]) -> None:
    """The relations of a name go over to the page or screen that was read by now, with their evidence."""
    kinds = {n["id"]: n["type"] for n in working.table("node")}
    names = {n["id"] for n in working.table("node") if n["type"] in (PAGE, SCREEN) and _is_a_name(n)}
    real = {
        name: nid for (kind, key), held in stored.by.items() for nid, host in reversed(held) if (name := _name_id(kind, host, key)) in names
    } if names else {}
    if not real:
        return
    moved: dict[str, str] = {}
    edges: dict[tuple[str, str, str], dict[str, Any]] = {}
    for edge in working.table("edge"):
        src, dst = real.get(edge["src"], edge["src"]), real.get(edge["dst"], edge["dst"])
        key, spec = row_key_for_row("edge", edge), pack.rels.get(edge["rel"])
        same = (src, dst) == (edge["src"], edge["dst"])
        if not same and edge["origin"] == "extract" and key not in reviewed and spec and spec.allows(kinds.get(src, ""), kinds.get(dst, "")):
            edge = {**edge, "src": src, "dst": dst}
            moved[key] = row_key_for_row("edge", edge)
            edges.setdefault((src, edge["rel"], dst), edge)
        else:
            edges[edge["src"], edge["rel"], edge["dst"]] = edge
    working.set_table("edge", list(edges.values()))
    kept = []
    for item in working.table("evidence"):
        if to := moved.get(item["row_key"]):
            if to in reviewed:
                continue
            seqs[to] = seqs.get(to, 0) + 1
            item = {**item, "row_key": to, "seq": seqs[to]}
        kept.append(item)
    working.set_table("evidence", kept)


def _drop_unsaid(working: Any, lost: set[str]) -> None:
    """A relation that no snapshot says any more goes, and with it a name that nothing but such a relation brought."""
    cited = {e["row_key"] for e in working.table("evidence")}
    gone = {key for key in lost if key.startswith("edge:") and key not in cited}
    edges = working.table("edge")
    kept = [e for e in edges if row_key_for_row("edge", e) not in gone or e["origin"] != "extract" or e["confidence"] != "heuristic"]
    if len(kept) != len(edges):
        working.set_table("edge", kept)
    linked = {e[end] for e in kept for end in ("src", "dst")}
    nodes = working.table("node")
    names = [n for n in nodes if _is_a_name(n)]
    unused = {n["id"] for n in names if n["id"] not in linked}
    if unused:
        working.set_table("node", [n for n in nodes if n["id"] not in unused])
        working.set_table("evidence", [e for e in working.table("evidence") if e["row_key"].removeprefix("node:") not in unused])
    # a name that stays and has lost its line takes the line of a relation that still names it
    first: dict[str, dict[str, Any]] = {}
    for item in working.table("evidence"):
        first.setdefault(item["row_key"], item)
    bare = {n["id"]: key for n in names if n["id"] not in unused and (key := row_key_for_row("node", n)) not in first}
    for edge in kept if bare else ():
        for nid in (edge["src"], edge["dst"]):
            if nid in bare and (item := first.get(row_key_for_row("edge", edge))):
                working.upsert("evidence", {**item, "row_key": bare.pop(nid), "seq": 1})
