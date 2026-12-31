"""Rows that review refuted, and what rests on them: no answer, path or search may use them.

The rows and their reviews stay stored. A row counts as refuted while its latest review refuted
exactly what it says now; new content or new evidence makes it an unreviewed row again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping
from typing import Any

from gungye_wiki.domain.addresses import Address, address_of, base_kind, fitting
from gungye_wiki.domain.alignment import OWN_WORDS, squeeze
from gungye_wiki.domain.model import REVIEWABLE_TABLES, TABLE_SPECS, TOOL_CHECKED, Rows, row_pk_tuple
from gungye_wiki.domain.node_id import NODE_REFERENCES, source_of
from gungye_wiki.domain.row_hash import format_row_key, latest_verdicts, parse_row_key, row_key_for_row

_GONE, _DOUBTFUL = "gone", "doubtful"
_CONCEPT_REFERENCES = {"concept_rel": ("src", "dst"), "term": ("concept",), "node_concept": ("concept",)}


def refuted_directly(rows: Rows) -> frozenset[str]:
    """Keys of the rows that review refuted themselves. Only the rows with such a review are looked at."""
    keys = {str(review["row_key"]) for review in rows.find("review", verdict="refuted")}
    if not keys:
        return frozenset()
    some: dict[str, list[dict[str, Any]]] = {table: rows.find(table, row_key=keys) for table in ("review", "evidence")}
    wanted: dict[str, set[tuple[Any, ...]]] = {}
    for table, pk in map(parse_row_key, keys):
        wanted.setdefault(table, set()).add(pk)
    for table, pks in wanted.items():  # by the first column of the key, which `find` keeps an index of
        near = rows.find(table, **{TABLE_SPECS[table][1][0]: {pk[0] for pk in pks}})
        some[table] = [row for row in near if row_pk_tuple(table, row) in pks]
    return frozenset(key for key, review in latest_verdicts(Rows(some)).items() if review["verdict"] == "refuted")


def refuted_rows(rows: Rows) -> frozenset[str]:
    """Keys of the refuted rows and of the rows that say nothing without them."""
    direct = refuted_directly(rows)
    return frozenset(direct | set(_resting_on(rows, direct)) | set(_same_words(rows, direct))) if direct else frozenset()


def _same_words(rows: Rows, refuted: Collection[str]) -> Iterator[str]:
    """Unreviewed everyday words that a search cannot tell from a refuted one of the same row."""
    said = [(row_key_for_row("term", t), t) for t in rows.table("term") if str(t["concept"]).startswith(OWN_WORDS)]
    gone = {(t["concept"], squeeze(str(t["term"]))) for key, t in said if key in refuted}
    for key, term in said if gone else ():
        if term["confidence"] != "confirmed" and (term["concept"], squeeze(str(term["term"]))) in gone:
            yield key


def _resting_on(rows: Rows, refuted: Collection[str]) -> Iterator[str]:
    for references, table_of in ((NODE_REFERENCES, "node"), (_CONCEPT_REFERENCES, "concept")):
        for table, columns in references.items():
            for row in rows.table(table):
                if any(format_row_key(table_of, (row[c],)) in refuted for c in columns):
                    yield row_key_for_row(table, row)
    for edge, state in _addressed(rows, refuted):
        if state == _GONE:
            yield row_key_for_row("edge", edge)


def _addressed(rows: Rows, refuted: Collection[str]) -> Iterator[tuple[dict[str, Any], str]]:
    """The relations that a tool joined by an address and that no longer stand on one, each with what is left of it.

    A stored relation does not say which address joined it. When only refuted ones fit, it is gone. When a sound
    one fits as well, or none at all because the address was changed or deleted, it is in doubt until the next map.
    """
    bindings = [n for n in rows.table("node") if n["type"] == "binding"]
    sound, wrong = ([address_of(n) for n in bindings if (row_key_for_row("node", n) in refuted) is bad] for bad in (False, True))
    for edge in rows.table("edge"):
        kind = base_kind(str(edge["rel"]))
        src, dst = _pair(edge)
        if edge["origin"] != "extract" or not src:
            continue
        if kind is None:  # a relation of a pack: nothing says that an address joined it, so only an unproven one goes
            if edge["confidence"] == "heuristic" and _leads(wrong, src, dst) and not _leads(sound, src, dst):
                yield edge, _GONE
            continue
        if kind == "mq:" and src == dst:  # a queue without an address belongs to the source that uses it
            continue
        good, bad = fitting(edge, sound), fitting(edge, wrong)
        if not good and not bad and kind == "db:":
            # Tables may stand under the name of a group, which no address holds: any of this source may lead there.
            good, bad = ([a for a in known if a["client"] == src and a["base"].startswith(kind)] for known in (sound, wrong))
        if bad or not good:
            yield edge, _GONE if bad and not good else _DOUBTFUL


def _leads(known: Collection[Address], src: str, dst: str) -> bool:
    return any((a["client"], a["server"]) == (src, dst) for a in known)


def _pair(edge: Mapping[str, object]) -> tuple[str, str]:
    """The sources a relation goes between; ("", "") for ids that name none."""
    ends = [str(edge[c]) for c in ("src", "dst")]
    return (source_of(ends[0]), source_of(ends[1])) if all("." in e.split("/", 1)[0] and "/" in e for e in ends) else ("", "")


def without(rows: Rows, keys: Collection[str]) -> Rows:
    """`rows` without the rows of these keys, their evidence and their reviews."""
    if not keys:
        return rows
    left = rows.copy()
    for table in sorted(REVIEWABLE_TABLES):
        left.leave(table, lambda r: row_key_for_row(table, r) not in keys)
    for table in ("evidence", "review"):
        left.leave(table, lambda r: str(r["row_key"]) not in keys)
    return left


def without_reviewed(rows: Rows, refuted: Collection[str]) -> Rows:
    """Remove refuted rows and concept phrases that repeat a refuted term."""
    left = without(rows, refuted)
    blocked = {(concept, squeeze(term)) for key in refuted if key.startswith("term:")
               for term, concept in (parse_row_key(key)[1],)}
    if blocked:
        for row in left.table("concept"):
            if (row["key"], squeeze(str(row["phrase"]))) in blocked:
                left.upsert("concept", {**row, "phrase": ""})
    return left


def with_doubts(rows: Rows, refuted: Collection[str]) -> Rows:
    """`rows` where no tool vouches any more for a relation whose address is in doubt."""
    lowered = [
        {**edge, "confidence": "heuristic"} for edge, state in _addressed(rows, refuted)
        if state == _DOUBTFUL and edge["confidence"] == TOOL_CHECKED]
    if not lowered:
        return rows
    left = rows.copy()
    for edge in lowered:
        left.upsert("edge", edge)
    return left


def without_refuted(rows: Rows) -> Rows:
    """What a reader may use."""
    refuted = refuted_rows(rows)
    return without_reviewed(with_doubts(rows, refuted), refuted)
