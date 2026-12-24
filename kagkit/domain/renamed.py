"""A definition that a reader now calls by a longer name: `save` inside `Card` is `Card.save`.

Its rows are the same rows. They go to the new id with their grade, their evidence and their reviews.
A row moves only when its evidence still says the same and stands where the new name stands.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field

from kagkit.domain.code_map import CodePlace
from kagkit.domain.definition_text import comment_behind, plain_summary, with_comment
from kagkit.domain.model import TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from kagkit.domain.node_id import evidence_by_key, new_id, place_of
from kagkit.domain.qualified_name import parts
from kagkit.domain.removal import Row, moved_row
from kagkit.domain.row_hash import compute_row_sha256, format_row_key, parse_row_key, row_key_for_row
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.writer_rules import GAP, attrs_of

Defined = Mapping[tuple[str, str], Sequence[CodePlace]]  # (source, path) of a file that was read -> its definitions
Stands = Callable[[Row], "int | None"]  # evidence -> the line where its text is now; None: it no longer says the same
Drawn = Mapping[str, tuple[str, Row, list[Row]]]  # row key -> (table, row, evidence)
_DEFINITIONS = ("function", "class")
_WITH_TIMES = frozenset(TIMED_TABLES) - {"source"}  # the tables whose rows may name a node


@dataclass(frozen=True)
class Renames:
    nodes: dict[str, str] = field(default_factory=dict)  # id -> new id
    edges: dict[str, str] = field(default_factory=dict)  # row key -> new one, where the ids alone do not tell it


def _first_line(evidence: Row) -> int:
    return int(json.loads(evidence["locator_json"]).get("line", 0))


def _shorter(place: CodePlace, defined: Defined) -> list[str]:
    """The ids a statement of `place` could have been kept under: of the file, or without the names around it."""
    known = {p.qualname for p in defined.get((place.source, place.path), ())}
    around_it = parts(place.qualname)
    names = [".".join(around_it[at:]) for at in range(1, len(around_it))]
    return [new_id("module", place.source, place.path),
            *(new_id(place.kind, place.source, place.path, n) for n in names if n not in known)]


def find_renames(
    rows: Rows, removed: Iterable[tuple[str, list[Row]]], defined: Defined, drawn: Drawn,
    open_calls: Mapping[str, tuple[CodePlace, Row]], stands: Stands,
) -> Renames:
    """`removed`: ids of deleted nodes with their evidence, which is gone when they were purged;
    `open_calls`: gap id -> (its caller, its evidence)."""
    evidence = evidence_by_key(rows)
    stored = {row_key_for_row(t, r): r for t in ("node", "edge") for r in rows.table(t)}
    found = Renames()
    nodes = [(str(r["id"]), cited) for k, r in stored.items() if k.startswith("node:") and (cited := evidence.get(k))]
    for node_id, cited in (*nodes, *removed):
        place = place_of(node_id)
        here = defined.get((place[1], place[2])) if place else None
        if here is None or any(p.qualname == place[3] for p in here):
            continue
        longer = [p for p in here if new_id(p.kind, p.source, p.path, place[3]) == node_id
                  and p.qualname.endswith(f".{place[3]}") and f"node:{p.node_id}" not in stored]
        if longer and cited:
            line = stands(cited[0])
            longer = [p for p in longer if p.line == line]
        if len(longer) == 1:
            found.nodes[node_id] = longer[0].node_id

    callers = {p.node_id: p for places in defined.values() for p in places}
    for key, (table, row, cited) in drawn.items():
        if table != "edge" or key in stored or (caller := callers.get(str(row["src"]))) is None:
            continue
        targets = [str(row["dst"]), *(old for old, new in found.nodes.items() if new == row["dst"])]
        for old in (format_row_key("edge", (src, row["rel"], dst)) for src in _shorter(caller, defined) for dst in targets):
            if old in stored and old not in drawn and old not in found.edges and evidence.get(old) \
                    and stands(evidence[old][0]) == _first_line(cited[0]):
                found.edges[old] = key
                break

    asked = {**{str(r["id"]): (callers.get(str(attrs_of(r).get("from"))), cited[0])
                for t, r, cited in drawn.values() if r.get("type") == GAP and cited}, **open_calls}
    waiting: dict[str, list[tuple[str, CodePlace, Row]]] = {}
    for gap, (caller, cited_row) in asked.items():
        if caller is not None and caller.qualname and f"node:{gap}" not in stored:
            waiting.setdefault(gap.rpartition("#")[2], []).append((gap, caller, cited_row))
    for key, row in stored.items() if waiting else ():
        if row.get("type") != GAP or key in drawn or str(row["id"]) in asked or not evidence.get(key):
            continue
        attrs, (base, _, asks) = attrs_of(row), str(row["id"]).rpartition("#")
        for gap, caller, cited_row in waiting.get(asks, ()):
            before = [new_id(GAP, *(place_of(s) or ("", "", "", ""))[1:]) for s in _shorter(caller, defined)]
            if base in before and stands(evidence[key][0]) == _first_line(cited_row):
                found.nodes[str(row["id"])] = gap
                by = str(attrs.get("filled_by", ""))
                if by.startswith("edge:") and by in stored and stored[by]["src"] == attrs.get("from"):
                    found.edges[by] = format_row_key("edge", (caller.node_id, stored[by]["rel"], stored[by]["dst"]))
                break
    return found


def take_along(rows: Rows, renames: Renames) -> tuple[Rows, dict[str, list[str]]]:
    """(the rows under their new names, new row key -> the keys it had). A review holds as far as it held before."""
    evidence = evidence_by_key(rows)
    out: dict[str, list[Row]] = {}
    moved: dict[str, list[str]] = {}
    stamps: dict[tuple[str, str], str] = {}  # (old key, hash that a review names) -> the hash of the row under its new name

    def new_node(node_id: str) -> str:
        return renames.nodes.get(node_id, node_id)

    def cited(old: str, new: str) -> list[Row]:
        items = [dict(item, row_key=new) for item in evidence.get(old, [])]
        table, ids = parse_row_key(new)
        was, now = (place_of(parse_row_key(k)[1][0]) for k in (old, new))
        for number, item in enumerate(items):
            locator = json.loads(item["locator_json"])
            tells = locator.get("symbol", "") == (was[3] if was else None)
            if now and tells and "#" not in ids[0] and locator.get("path") == now[2] and (number == 0 or was[3]):
                item["locator_json"] = canonical_json({**locator, "symbol": now[3]})
        return items

    for table in TABLE_ORDER:
        for row in rows.table(table):
            if table in ("evidence", "review"):
                continue
            changed = moved_row(table, row, new_node) if table in _WITH_TIMES else row
            old = row_key_for_row(table, row) if table in _WITH_TIMES else ""
            if table == "edge" and old in renames.edges:
                changed = dict(changed, src=parse_row_key(renames.edges[old])[1][0])
            if table == "node" and row["type"] == GAP and (by := attrs_of(row).get("filled_by")) in renames.edges:
                changed["attrs_json"] = canonical_json(
                    {**attrs_of(changed), "from": parse_row_key(renames.edges[by])[1][0], "filled_by": renames.edges[by]})
            if table == "node" and row["id"] in renames.nodes and row["type"] in _DEFINITIONS:
                changed = _with_new_words(row, changed)
            out.setdefault(table, []).append(changed)
            new = row_key_for_row(table, changed) if old else ""
            if old and new != old:
                moved.setdefault(new, []).append(old)
                stamps[(old, compute_row_sha256(table, row, evidence.get(old, [])))] = compute_row_sha256(
                    table, changed, cited(old, new))
    keys = {old: new for new, olds in moved.items() for old in olds}
    for old, items in evidence.items():
        out.setdefault("evidence", []).extend(cited(old, keys[old]) if old in keys else items)
    for review in rows.table("review"):
        old = str(review["row_key"])
        stamp = stamps.get((old, str(review["row_sha256"])), review["row_sha256"])
        out.setdefault("review", []).append(dict(review, row_key=keys.get(old, old), row_sha256=stamp))
    return Rows({t: sorted(items, key=lambda r, t=t: row_pk_tuple(t, r)) for t, items in out.items()}), moved


def _with_new_words(old: Row, row: Row) -> Row:
    """What a tool wrote about the name says the new one; what a person wrote stays."""
    was, now = place_of(str(old["id"]))[3], place_of(str(row["id"]))
    attrs = attrs_of(row)
    if attrs.get("symbol") == was:
        attrs["symbol"] = now[3]
    comment = comment_behind(plain_summary(row["type"], was, now[2]), str(row["summary"]))
    summary = row["summary"] if comment is None else with_comment(plain_summary(row["type"], now[3], now[2]), comment)
    return dict(row, label=now[3] if row["label"] == was else row["label"], summary=summary, attrs_json=canonical_json(attrs))
