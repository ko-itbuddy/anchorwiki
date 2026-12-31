"""A definition that a reader now calls by a longer name: `save` inside `Card` is `Card.save`.

Its rows are the same rows. They go to the new id with their grade, their evidence and their reviews.
A row moves only when its evidence still says the same and stands where the new name stands.
A function whose name carries the types of its parameters also keeps its row when the types change, as far as there is
no doubt which one it is. So does a function with a new name whose body stayed as it was.
Two rows of one function, one with the types in its name and one without, become one row.
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.definition_text import comment_behind, plain_summary, with_comment
from gungye_wiki.domain.model import TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.node_id import evidence_by_key, new_id, place_of
from gungye_wiki.domain.qualified_name import around, id_without_types, inside_file, parts, types_of, without_types
from gungye_wiki.domain.removal import Row, moved_row
from gungye_wiki.domain.row_hash import compute_row_sha256, format_row_key, latest_verdicts, parse_row_key, row_key_for_row
from gungye_wiki.domain.row_time import TIMED_TABLES
from gungye_wiki.domain.table_access import READ, WRITES
from gungye_wiki.domain.writer_rules import FILLED, GAP, attrs_of

Defined = Mapping[tuple[str, str], Sequence[CodePlace]]  # (source, path) of a file that was read -> its definitions
Stands = Callable[[Row], "int | None"]  # evidence -> the line where its text is now; None: it no longer says the same
Drawn = Mapping[str, tuple[str, Row, list[Row]]]  # row key -> (table, row, evidence)
Several = Callable[[Row, str], bool]  # (evidence, name without types) -> its commit's file has more than one of that name
Then = Callable[[Row], "str | None"]  # evidence -> the lines it cites, at its commit; None: they cannot be read
Now = Callable[[CodePlace], "str | None"]  # a definition -> its lines in the file as it was read
_DEFINITIONS = ("function", "class")
_TABLE_USE = frozenset({READ, *WRITES})
_WITH_TIMES = frozenset(TIMED_TABLES) - {"source"}  # the tables whose rows may name a node


@dataclass(frozen=True)
class Renames:
    nodes: dict[str, str] = field(default_factory=dict)  # id -> new id
    edges: dict[str, str] = field(default_factory=dict)  # row key -> new one, where the ids alone do not tell it
    unsure: set[str] = field(default_factory=set)  # old ids that stood for several methods: no review of them holds
    unclear: list[str] = field(default_factory=list)  # sentences: what was not linked
    changed: set[str] = field(default_factory=set)  # old ids of functions with a new name: their own reviews do not hold
    askers: dict[str, str] = field(default_factory=dict)  # old id of an open place -> its function, where the ids do not tell it
    waiting: set[str] = field(default_factory=set)  # old ids that stay as they are: which method they mean is not known
    again: dict[str, str] = field(default_factory=dict)  # those of them that had a review -> the new id


def _first_line(evidence: Row) -> int:
    return int(json.loads(evidence["locator_json"]).get("line", 0))


def _shorter(place: CodePlace, defined: Defined) -> list[str]:
    """The ids a statement of `place` could have been kept under: of the file, or without the names around it."""
    known = {p.qualname for p in defined.get((place.source, place.path), ())}
    around_it = parts(place.qualname)
    names = [".".join(around_it[at:]) for at in range(1, len(around_it))]
    return [new_id("module", place.source, place.path),
            *(new_id(place.kind, place.source, place.path, n) for n in names if n not in known)]


def _by_types(
    found: Renames, stored: Mapping[str, Row], evidence: Mapping[str, list[Row]], defined: Defined, drawn: Drawn,
    stands: Stands, several: Several,
) -> None:
    """Rows and definitions of a file that differ only in the types behind their names."""
    gone: dict[str, list[str]] = {}
    for key, row in stored.items():
        node_id = str(row.get("id", ""))
        if key.startswith("node:") and row.get("type") == "function" and (place := place_of(node_id)):
            here = defined.get((place[1], place[2]))
            if here is not None and all(p.qualname != place[3] for p in here):
                gone.setdefault(id_without_types(node_id), []).append(node_id)
    every: dict[str, list[CodePlace]] = {}
    for here in defined.values():
        for one in here:
            if one.kind == "function":
                every.setdefault(id_without_types(one.node_id), []).append(one)
    for plain, old in sorted(gone.items()):
        methods = sorted(every.get(plain, []), key=lambda p: p.line)
        for node_id in sorted(old):
            if types_of(inside_file(node_id)[1]) is None:
                _to_the_name_with_types(found, node_id, methods, stored, evidence, drawn, stands, several)
        left = [p for p in methods if f"node:{p.node_id}" not in stored]
        rest = []
        for node_id in sorted(n for n in old if types_of(inside_file(n)[1]) is not None):
            match = _cited_place(node_id, left, evidence, stands)
            if match is not None:
                found.nodes[node_id] = match.node_id
                left.remove(match)
            else:
                rest.append(node_id)
        if len(rest) == 1 and len(left) == 1:
            found.nodes[rest[0]] = left[0].node_id
        elif rest and left:
            found.unclear.append(
                f"{len(rest)} functions `{inside_file(plain)[1]}` are gone and {len(left)} are new; nobody can tell which is which:"
                f" gone {', '.join(rest)}; new {', '.join(p.node_id for p in left)}")


def _cited_place(
    node_id: str, places: Sequence[CodePlace], evidence: Mapping[str, list[Row]], stands: Stands
) -> CodePlace | None:
    """The one definition that starts where the text cited for this row stands now."""
    cited = evidence.get(f"node:{node_id}")
    line = stands(cited[0]) if cited else None
    match = [p for p in places if p.line == line]
    return match[0] if len(match) == 1 else None


def _to_the_name_with_types(
    found: Renames, node_id: str, methods: Sequence[CodePlace], stored: Mapping[str, Row], evidence: Mapping[str, list[Row]],
    drawn: Drawn, stands: Stands, several: Several,
) -> None:
    """A row without types goes to the method it cites, also when that one has a row already; else to the only one of its name."""
    if not methods:
        return
    target = _cited_place(node_id, methods, evidence, stands) or (methods[0] if len(methods) == 1 else None)
    if target is None:
        found.waiting.add(node_id)
        found.unclear.append(f"{node_id} can be each of {len(methods)} functions, it stays as it is: {', '.join(p.node_id for p in methods)}")
        return
    cited = evidence.get(f"node:{node_id}")
    if not cited or not several(cited[0], without_types(inside_file(node_id)[1])):
        found.nodes[node_id] = target.node_id
        return
    edges = _to_their_methods(target, node_id, methods, stored, evidence, drawn, stands)
    if edges is None:
        found.waiting.add(node_id)
        return
    found.nodes[node_id] = target.node_id
    found.unsure.add(node_id)
    found.edges.update(edges)
    for row in stored.values():
        if row.get("type") == GAP and attrs_of(row).get("from") == node_id:
            held = _holding(methods, evidence.get(f"node:{row['id']}"), stands)
            if held is not None and held != target:
                found.askers[str(row["id"])] = held.node_id


def _holding(methods: Sequence[CodePlace], cited: Sequence[Row] | None, stands: Stands) -> CodePlace | None:
    """The method that holds the cited statement; None: the statement is in another file, or no longer there."""
    if not cited or json.loads(cited[0]["locator_json"]).get("path") != methods[0].path:
        return None
    line = stands(cited[0])
    held = [p for p in methods if line is not None and p.line <= line <= p.line_end]
    return held[0] if len(held) == 1 else None


def _to_their_methods(
    target: CodePlace, node_id: str, methods: Sequence[CodePlace], stored: Mapping[str, Row], evidence: Mapping[str, list[Row]],
    drawn: Drawn, stands: Stands,
) -> dict[str, str] | None:
    """Row key -> new one, for the relations of a row of several methods that belong to another method than `target`.

    None: the use of a table would go to a method that nobody knows to use it. The row then stays as it is, until the tables are read.
    """
    found: dict[str, str] = {}
    for key, row in stored.items():
        if not key.startswith("edge:") or row["src"] != node_id or not evidence.get(key):
            continue
        of_table = row["rel"] in _TABLE_USE
        if row["origin"] == "extract" and not of_table:
            continue
        held = _holding(methods, evidence[key], stands)
        has_row = held is not None and (f"node:{held.node_id}" in drawn or f"node:{held.node_id}" in stored)
        if held is not None and held != target and has_row:
            found[key] = format_row_key("edge", (held.node_id, row["rel"], row["dst"]))
        elif of_table and held != target:
            return None
    return found


def _body(text: str | None) -> str:
    """The SHA-256 of the lines behind the head; "" when there are too few to tell one function from another."""
    rows = [row.rstrip() for row in (text or "").split("\n")]
    head = next((n for n, row in enumerate(rows) if row.endswith(("{", ":"))), len(rows))
    body = rows[head + 1:]
    if sum(1 for row in body if row) < 3:
        return ""
    return hashlib.sha256("\n".join(body).encode("utf-8", "surrogateescape")).hexdigest()


def _by_body(
    found: Renames, stored: Mapping[str, Row], evidence: Mapping[str, list[Row]], defined: Defined, then: Then, now: Now
) -> None:
    """A function with another name: the same file and class around it, and a body that no other one has."""
    rows: dict[tuple[str, str], list[tuple[str, str]]] = {}  # file -> (id, name inside it) of the rows without a definition
    for key, row in stored.items():
        node_id = str(row.get("id", ""))
        if key.startswith("node:") and row.get("type") == "function" \
                and node_id not in found.nodes and node_id not in found.waiting and (place := place_of(node_id)):
            here = defined.get((place[1], place[2]))
            if here is not None and all(p.qualname != place[3] for p in here):
                rows.setdefault((place[1], place[2]), []).append((node_id, place[3]))
    linked = set(found.nodes.values())
    for file, gone in sorted(rows.items()):
        functions = [p for p in defined[file] if p.kind == "function" and p.qualname]
        new = [p for p in functions if f"node:{p.node_id}" not in stored and p.node_id not in linked]
        if not new:
            continue
        today = {p: _body(now(p)) for p in functions}
        earlier = {node_id: _body(then(cited[0])) if (cited := evidence.get(f"node:{node_id}")) else "" for node_id, _ in gone}
        times, was = Counter(today.values()), Counter(earlier.values())
        for node_id, name in gone:
            body = earlier[node_id]
            if not body or was[body] != 1 or times[body] != 1:
                continue
            match = [p for p in new if today[p] == body and without_types(around(p.qualname)) == without_types(around(name))]
            if len(match) == 1:
                found.nodes[node_id] = match[0].node_id
                found.changed.add(node_id)
                new.remove(match[0])
        said = {without_types(name) for node_id, name in gone if node_id not in found.nodes}
        same = said & {without_types(p.qualname) for p in new}  # those are told of by their name
        left = [name for node_id, name in gone if node_id not in found.nodes and without_types(name) not in same]
        fresh = [p for p in new if without_types(p.qualname) not in same]
        if left and fresh:
            found.unclear.append(f"in {file[0]}:{file[1]}, functions gone: {len(left)}, new: {len(fresh)}; none of them are linked")


def find_renames(
    rows: Rows, removed: Iterable[tuple[str, list[Row]]], defined: Defined, drawn: Drawn,
    open_calls: Mapping[str, tuple[CodePlace, Row]], stands: Stands, several: Several = lambda evidence, name: False,
    then: Then = lambda evidence: None, now: Now = lambda place: None,
) -> Renames:
    """`removed`: ids of deleted nodes with their evidence, which is gone when they were purged;
    `open_calls`: gap id -> (its caller, its evidence)."""
    evidence = evidence_by_key(rows)
    stored = {row_key_for_row(t, r): r for t in ("node", "edge") for r in rows.table(t)}
    found = Renames()
    _by_types(found, stored, evidence, defined, drawn, stands, several)
    nodes = [(str(r["id"]), cited) for k, r in stored.items() if k.startswith("node:") and (cited := evidence.get(k))]
    for node_id, cited in (*nodes, *removed):
        place = place_of(node_id)
        here = defined.get((place[1], place[2])) if place and node_id not in found.nodes else None
        if not place or here is None or any(p.qualname == place[3] for p in here):
            continue
        longer = [p for p in here if new_id(p.kind, p.source, p.path, place[3]) == node_id
                  and without_types(p.qualname).endswith(f".{place[3]}") and f"node:{p.node_id}" not in stored]
        if longer and cited:
            line = stands(cited[0])
            longer = [p for p in longer if p.line == line]
        if len(longer) == 1:
            found.nodes[node_id] = longer[0].node_id
    _by_body(found, stored, evidence, defined, then, now)
    reviewed = {str(r["row_key"]) for r in rows.table("review")}
    found.again.update({old: found.nodes[old] for old in found.changed if f"node:{old}" in reviewed})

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
    for row in stored.values():
        if row.get("type") == GAP and str(row["id"]) not in found.nodes and (asker := str(attrs_of(row).get("from"))) in found.nodes:
            base, _, asks = str(row["id"]).rpartition("#")
            was, moved = place_of(asker), place_of(found.askers.get(str(row["id"]), found.nodes[asker]))
            if was and moved and base == new_id(GAP, *was[1:]):
                found.nodes[str(row["id"])] = f"{new_id(GAP, *moved[1:])}#{asks}"
    return found


def take_along(rows: Rows, renames: Renames) -> tuple[Rows, dict[str, list[str]]]:
    """(the rows under their new names, new row key -> the keys it had). A review holds as far as it held before."""
    evidence = evidence_by_key(rows)
    out: dict[str, list[Row]] = {}
    moved: dict[str, list[str]] = {}
    versions: dict[tuple[str, object], list[tuple[str, Row]]] = {}  # (table, new row key) -> (key it had, row) of all that have it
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
            if now and tells and "#" not in ids[0] and locator.get("path") == now[2] and (number == 0 or (was and was[3])):
                item["locator_json"] = canonical_json({**locator, "symbol": now[3]})
        return items

    for table in TABLE_ORDER:
        for row in rows.table(table):
            if table in ("evidence", "review"):
                continue
            changed = moved_row(table, row, new_node) if table in _WITH_TIMES else row
            old = row_key_for_row(table, row) if table in _WITH_TIMES else ""
            if table == "edge" and old in renames.edges:
                src, rel, dst = parse_row_key(renames.edges[old])[1]
                changed = dict(changed, src=new_node(src), rel=rel, dst=new_node(dst))
            if table == "node" and row["type"] == GAP and (by := attrs_of(row).get("filled_by")) in renames.edges:
                changed["attrs_json"] = canonical_json(
                    {**attrs_of(changed), "from": parse_row_key(renames.edges[by])[1][0], "filled_by": renames.edges[by]})
            elif table == "node" and row["id"] in renames.askers:
                changed["attrs_json"] = canonical_json({**attrs_of(changed), "from": renames.askers[row["id"]]})
            if table == "node" and row["id"] in renames.nodes and row["type"] in _DEFINITIONS:
                changed = _with_new_words(row, changed)
            new = row_key_for_row(table, changed) if old else ""
            versions.setdefault((table, new) if old else (table, row_pk_tuple(table, row)), []).append((old, changed))
            if old and new != old:
                moved.setdefault(new, []).append(old)
                ends = (row.get("id"), row.get("src"), row.get("dst"))
                if renames.unsure.intersection(e for e in ends if e):
                    continue  # what was confirmed was a mixture of methods
                if row.get("id") in renames.changed:
                    continue  # its name and its cited text changed
                stamps[(old, compute_row_sha256(table, row, evidence.get(old, [])))] = compute_row_sha256(
                    table, changed, cited(old, new))
    keys = {old: new for new, olds in moved.items() for old in olds}
    verdicts = latest_verdicts(rows)
    order: dict[str, list[str]] = {}  # key of a row that was several -> the keys these had; the last one is the row that stays
    for (table, _), each in versions.items():
        if len(each) > 1:
            each.sort(key=lambda v: _weight(table, v[0], v[1], keys, verdicts, stamps))
            order[row_key_for_row(table, each[-1][1])] = [old for old, _ in each]
        out.setdefault(table, []).append(each[-1][1])
    lost = {old for olds in order.values() for old in olds[:-1]}
    for old, items in evidence.items():
        if old not in lost:
            out.setdefault("evidence", []).extend(cited(old, keys[old]) if old in keys else items)
    reviews: dict[str, list[tuple[str, Row]]] = {}
    for review in rows.table("review"):
        old = str(review["row_key"])
        stamp = stamps.get((old, str(review["row_sha256"])), review["row_sha256"])
        reviews.setdefault(keys.get(old, old), []).append((old, dict(review, row_key=keys.get(old, old), row_sha256=stamp)))
    for key, told in reviews.items():
        if key in order:  # what was said of the row that stays counts last
            told.sort(key=lambda r: (order[key].index(r[0]), int(r[1]["round"])))
            told = [(old, dict(review, round=n)) for n, (old, review) in enumerate(told, 1)]
        out.setdefault("review", []).extend(review for _, review in told)
    return Rows({t: sorted(items, key=partial(row_pk_tuple, t)) for t, items in out.items()}), moved


def _weight(
    table: str, old: str, row: Row, keys: Mapping[str, str], verdicts: Mapping[str, Mapping[str, object]], stamps: Mapping[tuple[str, str], str]
) -> tuple[int, bool]:
    """Which of the rows that become one stays: the refuted one, else the confirmed one, else what a person or a model wrote."""
    said = verdicts.get(old)
    if said is not None and old in keys and (old, str(said["row_sha256"])) not in stamps:
        said = None  # it does not hold under the new name
    filled = table == "node" and row["type"] == GAP and attrs_of(row).get("state") == FILLED
    if said is not None and said["verdict"] == "refuted":
        weight = 3
    elif said is not None and said["verdict"] == "pass" and row.get("confidence") == "confirmed":
        weight = 2
    else:
        weight = int(filled or row.get("origin", "extract") != "extract")
    return weight, old not in keys


def _with_new_words(old: Row, row: Row) -> Row:
    """What a tool wrote about the name says the new one; what a person wrote stays."""
    before, now = place_of(str(old["id"])), place_of(str(row["id"]))
    assert before and now  # only function and class rows come here, and their ids name a file
    was = before[3]
    attrs = attrs_of(row)
    if attrs.get("symbol") == was:
        attrs["symbol"] = now[3]
    comment = comment_behind(plain_summary(row["type"], was, now[2]), str(row["summary"]))
    summary = row["summary"] if comment is None else with_comment(plain_summary(row["type"], now[3], now[2]), comment)
    return dict(row, label=now[3] if row["label"] == was else row["label"], summary=summary, attrs_json=canonical_json(attrs))
