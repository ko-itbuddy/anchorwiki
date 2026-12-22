"""Rows that review refuted, and what rests on them: no answer, path or search may use them.

The rows and their reviews stay stored. A row counts as refuted while its latest review refuted
exactly what it says now; new content or new evidence makes it an unreviewed row again.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Mapping

from kagkit.domain.alignment import OWN_WORDS, squeeze
from kagkit.domain.model import REVIEWABLE_TABLES, Rows
from kagkit.domain.node_id import NODE_REFERENCES, source_of
from kagkit.domain.row_hash import format_row_key, latest_verdicts, row_key_for_row
from kagkit.domain.writer_rules import attrs_of

_CONCEPT_REFERENCES = {"concept_rel": ("src", "dst"), "term": ("concept",), "node_concept": ("concept",)}


def refuted_rows(rows: Rows) -> frozenset[str]:
    """Keys of the refuted rows and of the rows that say nothing without them."""
    direct = {key for key, review in latest_verdicts(rows).items() if review["verdict"] == "refuted"}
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
    # A refuted binding: the links a tool drew between the two sources before that are not proven
    # by anything else, or they would not be `heuristic`. The next map draws them anew.
    joined = {
        (str(attrs["client"]), str(attrs["server"]))
        for n in rows.table("node")
        if n["type"] == "binding" and row_key_for_row("node", n) in refuted and (attrs := attrs_of(n))
    }
    for edge in rows.table("edge") if joined else ():
        if edge["origin"] == "extract" and edge["confidence"] == "heuristic" and _pair(edge) in joined:
            yield row_key_for_row("edge", edge)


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
        left.set_table(table, [r for r in rows.table(table) if row_key_for_row(table, r) not in keys])
    for table in ("evidence", "review"):
        left.set_table(table, [r for r in rows.table(table) if str(r["row_key"]) not in keys])
    return left


def without_refuted(rows: Rows) -> Rows:
    """What a reader may use."""
    return without(rows, refuted_rows(rows))
