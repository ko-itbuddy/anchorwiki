"""What a KB may write down about another KB.

A KB is committed and pushed, so a name in it reaches everyone who can read it, for ever. Two
unknowns are both taken for the worse case: a KB that does not state its visibility counts as
public when it is written to, and as private when it is written about.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from kagkit.domain.peers import PRIVATE, PUBLIC, Identity
from kagkit.domain.redaction import Refusal, describe, parents

RESERVED = "ext."  # names of kinds, types and relations that begin so are for links between KBs; no pack has them
PEER_KIND = "ext.kb"
PEER_SOURCE = "kb."  # source `kb.<name>` of that kind; an older KB may have an ordinary source of such a name
PEER_EVIDENCE = "ext.kb_item"
PEER_ITEM = "ext.item"
SAME_AS, REFERS_TO = "ext.same_as", "ext.refers_to"
STAND_IN = "ext.kb."  # node `ext.kb.<name>/<item id>`
_NAMED_IN_TEXT = re.compile(r"ext\.kb\.([a-z0-9-]+)/")

# Where a row says what it is.
KIND_COLUMNS = {"source": "kind", "node": "type", "edge": "rel", "evidence": "kind"}
# The names with that beginning that this version writes and reads.
_KNOWN = {"source": {PEER_KIND}, "node": {PEER_ITEM}, "edge": {SAME_AS, REFERS_TO}, "evidence": {PEER_EVIDENCE}}

RowKey = tuple[str, tuple[Any, ...]]
Guard = Callable[[Rows, Rows, Collection[RowKey]], Mapping[RowKey, Refusal]]


@dataclass(frozen=True)
class Peer:
    """A KB of the user's list as it is now. `visibility` "" = not stated, `problem` = it cannot be read."""

    name: str
    id: str
    visibility: str = ""
    problem: str = ""
    path: str = ""
    listed: bool = True  # False: a copy that was only seen on this computer; nobody said that it is the one


@dataclass(frozen=True)
class KnownPeers:
    peers: tuple[Peer, ...] = ()
    problem: str = ""  # the list is there and cannot be used
    by_name: Mapping[str, Peer] = field(init=False, repr=False, compare=False)
    by_id: Mapping[str, Peer] = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "by_name", {p.name: p for p in self.peers})
        object.__setattr__(self, "by_id", {p.id: p for p in self.peers})


def own_sources(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The sources that hold originals. Another knowledge base is one only by name: it has no place here."""
    return [row for row in rows if row["kind"] != PEER_KIND]


def needs_newer(table: str, row: Mapping[str, Any]) -> bool:
    """A row of a kind of link that a later version may add. No KB that has such a row is opened."""
    return table in KIND_COLUMNS and (said := str(row[KIND_COLUMNS[table]])).startswith(RESERVED) and said not in _KNOWN[table]


def _of_id(node_id: str) -> str:
    name, slash, _ = node_id.removeprefix(STAND_IN).partition("/")
    return name if slash and node_id.startswith(STAND_IN) else ""


def _of_source(name: str) -> str:
    return name.removeprefix(PEER_SOURCE)


def peer_sources(sources: Iterable[Mapping[str, Any]]) -> set[str]:
    """Names of the sources that are another KB: their kind says so, not their name."""
    return {str(row["name"]) for row in sources if row["kind"] == PEER_KIND}


def _of_row_key(row_key: str) -> Iterable[str]:
    if STAND_IN not in row_key:
        return ()
    return (_of_id(part) for part in row_key.partition(":")[2].split("|"))


def peers_named(table: str, row: Mapping[str, Any], others: Collection[str] = ()) -> set[str]:
    """The KBs a row names by its form. Text that happens to hold `kb.toml` or a source `app` names none.

    `others` are the sources of the same rows that are another KB.
    """
    if table == "source":
        found = {_of_source(str(row["name"])) if row["kind"] == PEER_KIND else ""}
    elif table == "node":
        found = {_of_id(str(row["id"])), *_NAMED_IN_TEXT.findall(str(row["attrs_json"] or ""))}
    elif table in ("edge", "concept_rel"):
        found = {_of_id(str(row["src"])), _of_id(str(row["dst"]))}
    elif table in ("chunk_node", "node_concept"):
        found = {_of_id(str(row["node_id"]))}
    elif table == "chunk":
        found = {_of_source(str(row["source"])) if row["source"] in others else ""}
    elif table == "evidence":
        other = row["source"] in others or row["kind"] == PEER_EVIDENCE
        found = {_of_source(str(row["source"])) if other else "", *_of_row_key(str(row["row_key"]))}
    elif table == "review":
        found = set(_of_row_key(str(row["row_key"])))
    else:
        found = set()
    return found - {""}


def claims(sources: Iterable[Mapping[str, Any]]) -> dict[str, tuple[str, str]]:
    """Peer name -> (id, visibility) as the rows of this KB state them."""
    found = {}
    for row in sources:
        if row["kind"] == PEER_KIND and str(row["name"]).startswith(PEER_SOURCE):
            name = _of_source(str(row["name"]))
            try:
                settings = json.loads(row["settings_json"] or "{}")
            except ValueError:
                settings = {}
            said = settings if isinstance(settings, dict) else {}
            found[name] = (str(said.get("id", "")), str(said.get("visibility", "")))
    return found


def why_closed(name: str, claimed: Mapping[str, tuple[str, str]], known: KnownPeers) -> str:
    """Why a KB that is not private may not name this one, or "". Every source of the answer must say public."""
    if known.problem:
        return known.problem
    peer_id, visibility = claimed.get(name, ("", ""))
    if visibility != PUBLIC:
        return "it is not stated to be public"
    for peer in {known.by_name.get(name), known.by_id.get(peer_id)} - {None}:
        assert peer is not None
        if peer.problem:
            return f"the one on your list cannot be read: {peer.problem}"
        if peer.id != peer_id:
            return "the one on your list has another id"
        if peer.visibility != PUBLIC:
            return "on this machine it does not state that it is public"
    return ""


def closed_rows(rows: Rows, me: Identity, known: KnownPeers, only: Collection[RowKey] | None = None) -> dict[RowKey, tuple[str, str]]:
    """Rows that name a KB which this one may not name -> (its name, why)."""
    if me.visibility == PRIVATE:
        return {}
    claimed = claims(rows.table("source"))
    others = peer_sources(rows.table("source"))
    reasons: dict[str, str] = {}
    found = {}
    for table in TABLE_ORDER:
        for row in rows.table(table):
            for name in sorted(peers_named(table, row, others)):
                if name not in reasons:
                    reasons[name] = why_closed(name, claimed, known)
                if reasons[name] and (only is None or (table, row_pk_tuple(table, row)) in only):
                    found[(table, row_pk_tuple(table, row))] = (name, reasons[name])
                    break
    return found


def changed_rows(rows: Rows, stored: Rows) -> dict[RowKey, dict[str, Any]]:
    before = {(t, row_pk_tuple(t, r)): r for t in TABLE_ORDER for r in stored.table(t)}
    return {k: r for t in TABLE_ORDER for r in rows.table(t) if before.get(k := (t, row_pk_tuple(t, r))) != r}


def refuse_closed(rows: Rows, changed: Mapping[RowKey, dict[str, Any]], me: Identity, known: KnownPeers) -> dict[RowKey, Refusal]:
    return {
        key: describe(
            rows, key[0], changed[key], 1,
            f"names the knowledge base {name}, and {why}. This one does not state that it is private",
        )
        for key, (name, why) in closed_rows(rows, me, known, changed.keys()).items()
    }


@dataclass(frozen=True)
class Readable:
    """What of the rows may be shown. The two numbers are all that an answer says: no name, no word."""

    rows: Rows
    left_out: int = 0  # rows that name another KB or hold its content
    not_compared: int = 0  # KBs of the list that cannot be read, so nobody knows whether a row holds their content


def leave_out(rows: Rows, keys: Collection[RowKey]) -> Rows:
    """`rows` without these and without everything that hangs on them."""
    if not keys:
        return rows
    gone = set(keys)
    left = rows.copy()
    changed = True
    while changed:
        changed = False
        for table in TABLE_ORDER:
            kept = []
            for row in left.table(table):
                key = (table, row_pk_tuple(table, row))
                if key in gone or any(parent in gone for parent in parents(table, row)):
                    gone.add(key)
                    changed = True
                else:
                    kept.append(row)
            left.set_table(table, kept)
    return left
