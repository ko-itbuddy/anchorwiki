"""What a grouper gets and gives back, the rules every result must keep, and the rows it is stored as.

A stored group has no evidence. Its assigned words can lead a search to its members.
One more row for each algorithm, of the type `grouping`, says what the result was made from."""

from __future__ import annotations

import hashlib
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, NamedTuple

from gungye_wiki.domain.alignment import GROUP_SEARCH_LINK, OWN_WORDS, tokenize_question
from gungye_wiki.domain.model import TOOL_CHECKED, Rows, canonical_json
from gungye_wiki.domain.documents import is_mention
from gungye_wiki.domain.node_id import NODE_REFERENCES, new_id, search_text
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.refuted import without, without_refuted
from gungye_wiki.domain.row_hash import parse_row_key, row_key_for_row
from gungye_wiki.domain.writer_rules import attrs_of

CLUSTER, GROUPING, GROUPS = "cluster", "grouping", "groups"
NO_GROUPER = "none"
_TOOLS_ONLY = "tool-only"

Row = dict[str, Any]
Stored = dict[str, tuple[str, Row]]  # row key -> (table, row)


class GroupingFailed(ValueError):
    """The algorithm gave no result that can be stored."""


class UnknownGrouper(GroupingFailed):
    """The name is not on the list of this installation."""


class GroupNode(NamedTuple):
    id: str
    type: str
    label: str


class GroupEdge(NamedTuple):
    src: str
    rel: str
    dst: str


class Group(NamedTuple):
    key: str  # names the group from one run to the next; it becomes a part of an id
    label: str  # shown to people
    members: tuple[str, ...]  # ids of the given nodes


def broken_rules(nodes: Sequence[GroupNode], groups: Sequence[Group]) -> list[str]:
    """What is wrong with a result; empty when it can be stored. A node may be in several groups, or in none."""
    known = {n.id for n in nodes}
    found = [f"key used {n} times: {key!r}" for key, n in sorted(Counter(g[0] for g in groups).items()) if n > 1]
    for key, label, members in groups:
        if not key.strip() or key != key.strip() or any(not c.isprintable() for c in key):
            found.append(f"key is empty, starts or ends with a blank, or has a control character: {key!r}")
        if not label.strip():
            found.append(f"{key!r} has no label")
        if not members:
            found.append(f"{key!r} has no members")
        if len(set(members)) != len(members):
            found.append(f"{key!r} names a member twice")
        found += [f"{key!r} has a member that was not given: {m!r}" for m in sorted(set(members) - known)]
    return found


# ---- the rows -------------------------------------------------------------------------------------


def is_calculated(pack: Pack, table: str, row: Mapping[str, Any]) -> bool:
    """A row of a stored grouping. In a pack where hands write a type of that name, its rows are facts."""
    if table == "node" and row["type"] in (CLUSTER, GROUPING):
        return (spec := pack.node_types.get(row["type"])) is not None and spec.writer == _TOOLS_ONLY
    return table == "edge" and row["rel"] == GROUPS and (rel := pack.rels.get(GROUPS)) is not None and rel.writer == _TOOLS_ONLY


def missing_places(pack: Pack) -> list[str]:
    """What the pack lacks to hold groups."""
    there = {t for t in (CLUSTER, GROUPING) if is_calculated(pack, "node", {"type": t})}
    there |= {GROUPS} if is_calculated(pack, "edge", {"rel": GROUPS}) else set()
    return sorted({CLUSTER, GROUPING, GROUPS} - there)


def stored_rows(rows: Rows, pack: Pack) -> Stored:
    """Every row of every grouping."""
    return {row_key_for_row(t, r): (t, r) for t in ("node", "edge") for r in rows.table(t) if is_calculated(pack, t, r)}


def without_calculated(rows: Rows, pack: Pack) -> Rows:
    """Remove calculated nodes and edges, projecting group word links onto their members for search."""
    stored = stored_rows(rows, pack)
    found = set(stored)
    ids = {key.removeprefix("node:") for key in found if key.startswith("node:")}
    for table, columns in NODE_REFERENCES.items() if ids else ():
        found |= {row_key_for_row(table, r) for r in rows.table(table) if any(str(r[c]) in ids for c in columns)}
    visible = without(rows, found)
    if ids:
        _index_group_words(rows, visible, memberships(stored))
    return visible


def memberships(stored: Stored) -> dict[str, set[str]]:
    members: dict[str, set[str]] = defaultdict(set)
    for table, row in stored.values():
        if table == "node" and row["type"] == CLUSTER:
            members[str(row["id"])]
    for table, row in stored.values():
        if table == "edge" and row["src"] in members:
            members[str(row["src"])].add(str(row["dst"]))
    return dict(members)


def _index_group_words(rows: Rows, visible: Rows, groups: Mapping[str, set[str]]) -> None:
    nodes = {str(n["id"]) for n in visible.table("node")}
    for link in rows.table("node_concept"):
        members = groups.get(str(link["node_id"]), set()) & nodes
        concept = str(link["concept"])
        if not members or visible.get("concept", (concept,)) is None:
            continue
        for member in sorted(members):
            if visible.get("node_concept", (member, concept)) is None:
                visible.upsert("node_concept", {
                    "node_id": member, "concept": concept, "evidence": GROUP_SEARCH_LINK, "confidence": "heuristic",
                })
        if concept == OWN_WORDS + str(link["node_id"]) and visible.get("term", (concept.lower(), concept)) is None:
            visible.upsert("term", {
                "term": concept.lower(), "concept": concept, "origin": "extract", "evidence": "", "confidence": "heuristic",
            })


def group_search_terms(rows: Rows, pack: Pack) -> dict[str, tuple[str, ...]]:
    """Deterministic suggestions from member identifiers and their current everyday words."""
    sound = without_refuted(rows)
    terms: dict[str, set[str]] = defaultdict(set)
    for term in sound.table("term"):
        terms[str(term["concept"])].add(str(term["term"]))
    words: dict[str, set[str]] = defaultdict(set)
    for link in sound.table("node_concept"):
        words[str(link["node_id"])].update(terms.get(str(link["concept"]), ()))
    return {
        group: tuple(sorted({
            word for member in members for word in (*tokenize_question(search_text(member)), *words.get(member, ()))
        }))
        for group, members in sorted(memberships(stored_rows(sound, pack)).items())
    }


def holds_nothing(pack: Pack, table: str, row: Mapping[str, Any]) -> bool:
    """A row that keeps no other one: its place in a group, or that a document names it. It goes when that one goes."""
    return is_calculated(pack, table, row) or is_mention(table, row)


def drop_memberships(rows: Rows, pack: Pack, gone: Collection[str]) -> None:
    """Takes nodes that left out of their groups, in place, and out of what documents name. The groups then count as old,
    and the next run settles them. A relation that somebody reviewed stays."""
    if not gone or not any(r["dst"] in gone and holds_nothing(pack, "edge", r) for r in rows.table("edge")):
        return
    reviewed = {str(r["row_key"]) for r in rows.table("review")}
    keys = {
        key for r in rows.table("edge") if r["dst"] in gone and holds_nothing(pack, "edge", r) and (
            (key := row_key_for_row("edge", r)) not in reviewed or is_calculated(pack, "edge", r))}
    rows.set_table("edge", [r for r in rows.table("edge") if row_key_for_row("edge", r) not in keys])
    rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] not in keys])


def hand_problem(rows: Rows, pack: Pack, table: str, row: Mapping[str, Any]) -> str:
    """Why nobody but `group.py` writes this row: it is one of a grouping, or it would hang on one. "" = it is neither."""
    if is_calculated(pack, table, row):
        return f"{row_key_for_row(table, dict(row))} is calculated: only scripts/group.py writes such rows"
    named: list[tuple[str, tuple[str, ...]]] = [("node", (str(row[c]),)) for c in NODE_REFERENCES.get(table, ())]
    if table in ("evidence", "review"):
        try:
            named = [parse_row_key(str(row["row_key"]))]
        except ValueError:
            return ""  # the validator says what is wrong with it
    for of, parts in named:
        there = rows.get(of, parts) if of in ("node", "edge") else None
        if there is not None and is_calculated(pack, of, there):
            return f"{row_key_for_row(of, there)} is a calculated group, not a fact: it is not cited, reviewed or linked"
    return ""


def words_on_groups(rows: Rows, pack: Pack, affected: Collection[str] | None = None) -> dict[str, str]:
    """Rows that attach words to affected groups, including every reference to a group's own concept."""
    ids = {str(r["id"]) for t, r in stored_rows(rows, pack).values() if t == "node"} if affected is None else set(affected)
    groups = {OWN_WORDS + node: node for node in ids}
    return {
        row_key_for_row(table, r): _recheck_word(table, r, groups)
        for table, columns in (("concept", ("key",)), ("node_concept", ("concept",)), ("term", ("concept",)),
                               ("concept_rel", ("src", "dst"))) if groups
        for r in rows.table(table)
        if any(str(r[column]) in groups for column in columns) or table == "node_concept" and str(r["node_id"]) in ids}


def orphaned_group_words(rows: Rows, pack: Pack) -> set[str]:
    """Calculated group IDs named by words after their owner node has gone."""
    if not is_calculated(pack, "node", {"type": CLUSTER}):
        return set()
    ids = {str(row["key"]).removeprefix(OWN_WORDS) for row in rows.table("concept")
           if str(row["key"]).startswith(f"{OWN_WORDS}{CLUSTER}.")}
    ids.update(str(row["node_id"]) for row in rows.table("node_concept")
               if str(row["node_id"]).startswith(f"{CLUSTER}."))
    return {key for key in ids if rows.get("node", (key,)) is None}


def group_membership_drift(stored: Stored) -> bool:
    """Whether the saved result differs from the grouping rows still on disk."""
    current = _result_hash(stored)
    return bool(stored) and not any(
        attrs_of(row).get("result") == current
        for table, row in stored.values() if table == "node" and row["type"] == GROUPING
    )


def _recheck_word(table: str, row: Mapping[str, Any], groups: Mapping[str, str]) -> str:
    if table == "term":
        return f"{row['term']} ({groups[str(row['concept'])]})"
    if table == "node_concept" and row["concept"] not in groups and row["node_id"] in groups.values():
        return f"{row['concept']} ({row['node_id']})"
    return ""


# ---- input and result -----------------------------------------------------------------------------


def grouping_input(rows: Rows, pack: Pack) -> tuple[list[GroupNode], list[GroupEdge]]:
    """Nodes that a group may hold and the relations between them, checked by a tool or a review: no guess moves a group.

    A checked relation brings its ends in, whatever their own grade is: `extract.py` stores the functions of Python as
    unconfirmed before a map finds the calls between them. The rows keep their grade.
    """
    rel, sure = pack.rels.get(GROUPS), (TOOL_CHECKED, "confirmed")
    sound = without_refuted(rows)
    may = {str(n["id"]): n for n in sound.table("node") if rel is not None and n["type"] in rel.dst}
    edges = sorted(
        GroupEdge(str(e["src"]), str(e["rel"]), str(e["dst"]))
        for e in sound.table("edge") if e["confidence"] in sure and e["src"] in may and e["dst"] in may)
    ends = {end for e in edges for end in (e.src, e.dst)}
    nodes = sorted(GroupNode(i, str(n["type"]), str(n["label"])) for i, n in may.items() if n["confidence"] in sure or i in ends)
    return nodes, edges


def _hash(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def input_hash(nodes: Sequence[GroupNode], edges: Sequence[GroupEdge]) -> str:
    return _hash([sorted(map(list, nodes)), sorted(map(list, edges))])


def _result_hash(stored: Stored) -> str:
    return _hash([[key, row] for key, (_, row) in sorted(stored.items()) if row.get("type") != GROUPING])


def rows_of(name: str, version: str, given: str, groups: Sequence[Group]) -> Stored:
    """The rows of a result; `given`: the hash of its input."""
    found: Stored = {}

    def put(table: str, row: Row) -> None:
        # The grade of a row that a tool gives again and again; the review queue asks nobody about it.
        row = {**row, "origin": "extract", "confidence": TOOL_CHECKED}
        found[row_key_for_row(table, row)] = (table, row)

    def node(node_id: str, kind: str, label: str, attrs: dict[str, Any]) -> None:
        put("node", {"id": node_id, "type": kind, "label": label, "summary": "", "attrs_json": canonical_json(attrs)})

    for key, label, members in groups:
        cluster = new_id(CLUSTER, name, key)
        node(cluster, CLUSTER, label, {"grouper": name, "key": key})
        for member in members:
            put("edge", {"src": cluster, "rel": GROUPS, "dst": member})
    node(new_id(GROUPING, name, ""), GROUPING, name, {
        "grouper": name, "version": version, "input": given, "result": _result_hash(found),
        "groups": len(groups), "members": sum(len(g.members) for g in groups)})
    return found


def _counts(stored: Stored) -> tuple[int, int]:
    return sum(r.get("type") == CLUSTER for _, r in stored.values()), sum(t == "edge" for t, _ in stored.values())


@dataclass(frozen=True)
class Look:
    """What is stored, seen without the algorithm."""

    stored: bool
    name: str = ""
    version: str = ""
    groups: int = 0
    members: int = 0
    made_from: str = ""  # row key of the row that says what the result was made from
    broken: tuple[str, ...] = ()  # no run gave this
    old: tuple[str, ...] = ()  # a run gave it, from other rows than there are now

    @property
    def current(self) -> bool:
        return self.stored and not self.broken and not self.old


def look(rows: Rows, pack: Pack, named: str) -> Look:
    """`named`: the algorithm in `kb.toml`."""
    stored = stored_rows(rows, pack)
    if not stored:
        return Look(False)
    states = {str(attrs_of(r)["grouper"]): (key, attrs_of(r)) for key, (_, r) in stored.items() if r.get("type") == GROUPING}
    names = {str(attrs_of(r)["grouper"]) for t, r in stored.values() if t == "node"}
    broken = [f"groups of {n!r} are stored, and kb.toml names {named!r}" for n in sorted(names - {named})]
    broken += [f"groups of {n!r} without the row that says what they were made from" for n in sorted(names - set(states))]
    groups, members = _counts(stored)
    old: list[str] = []
    name = named if named in states else min(states, default="")
    key, state = states.get(name, ("", {}))
    if state and not broken:
        # Rows only leave by themselves: a member that is deleted or whose code is gone. More than a run gave is of a merge.
        if _result_hash(stored) != state["result"]:
            if groups <= state["groups"] and members < state["members"]:
                old.append(f"{state['members'] - members} member(s) are gone")
            else:
                broken.append("no run gave these groups: two branches were joined, or rows were changed")
        if input_hash(*grouping_input(rows, pack)) != state["input"]:
            old.append("functions, tables or relations changed since")
    return Look(True, name, str(state.get("version", "")), groups, members, key, tuple(broken), tuple(old))


def renamed_groups(before: Stored, after: Stored) -> tuple[tuple[str, str], ...]:
    """(old key, new key) of groups that kept more than half of their members under another key: keys should be stable."""
    def held(stored: Stored) -> dict[str, tuple[str, set[str]]]:
        of: dict[str, tuple[str, set[str]]] = {r["id"]: (str(attrs_of(r)["key"]), set()) for _, r in stored.values() if r.get("type") == CLUSTER}
        for table, row in stored.values():
            if table == "edge" and row["src"] in of:
                of[row["src"]][1].add(row["dst"])
        return of

    old, new = held(before), held(after)
    fresh = {i: g for i, g in new.items() if i not in old}
    home: dict[str, list[str]] = {}
    for i, (_, members) in fresh.items():
        for member in members:
            home.setdefault(member, []).append(i)
    found = []
    for i, (name, members) in sorted(old.items()):
        if i in new or not members:
            continue
        shared = Counter(to for m in members for to in home.get(m, ()))
        best = max(shared, key=lambda to: (shared[to], to), default="")
        if best and shared[best] * 2 > len(members):
            found.append((name, fresh[best][0]))
    return tuple(found)
