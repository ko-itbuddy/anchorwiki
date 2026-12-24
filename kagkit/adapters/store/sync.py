"""Brings a database up to changed rows: the rows, and everything that is made from them.

The result is what a full build of the same rows gives, apart from the local numbers of the search tables. All of it happens in
the open transaction of the caller: it is there as a whole or not at all."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from kagkit.adapters.store import built_tables as built
from kagkit.adapters.store.bigram import index_text, letters_of
from kagkit.adapters.store.local_text import TABLE as PASSAGES, held_texts, with_texts
from kagkit.adapters.store.models import MODELS
from kagkit.adapters.store.rows import Writing, add, forget, note, put, take, take_lines
from kagkit.domain.alignment import OWN_WORDS, names_of_concepts, shared_pairs
from kagkit.domain.chunking import says_something
from kagkit.domain.derived import chunk_title, derive_chunk_node_rules, derive_term_rules, is_searchable, node_id_tokens, row_words
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, Rows, row_pk_tuple
from kagkit.domain.names import keys_of_row
from kagkit.domain.pack_schema import Pack
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes
from kagkit.domain.row_hash import key_as_said, node_verdicts
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import REFERENCES

Row = dict[str, Any]
STORED = {t: f"{t}_row" if t in REFERENCES else t for t in TABLE_ORDER}
PARENTS_FIRST = ("source", "node", "concept", "schema_migration", "chunk", "edge", "concept_rel", "term", "node_concept", "chunk_node", "evidence", "review", "former_name")
LINES = {model._meta.table_name: model for model in (built.TERM_RULE, built.NODE_NAME, built.NODE_ATTR, built.NODE_SOURCE, built.NODE_REVIEW, built.CONCEPT_NAME)}
IN = "IN (SELECT value FROM json_each(?))"
_NAME = {"source": "name", "node": "id", "chunk": "chunk_id", "concept": "key", "item": "row_key"}


@dataclass
class Change:
    """What has to go into the database: numbers of rows that are gone, new and changed rows and times by number."""

    gone: dict[str, set[int]] = field(default_factory=dict)
    rows: dict[str, dict[int, Row]] = field(default_factory=dict)
    dates: dict[int, Sequence[Any] | None] = field(default_factory=dict)  # None: this row has no times any more
    takes_out: bool = False  # rows are gone or replaced, not only added

    def __len__(self) -> int:
        return sum(map(len, self.gone.values())) + sum(map(len, self.rows.values())) + len(self.dates)


def compare(conn: sqlite3.Connection, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None) -> Change:
    """What differs between the database and these rows; `uids` has the number of every row. A passage without a text differs by all else."""
    rows = with_texts(rows, held_texts(conn, rows.table(PASSAGES)))

    def held(table: str) -> dict[int, Row]:
        cols = TABLE_SPECS[table][0]
        return {r[0]: dict(zip(cols, r[1:])) for r in conn.execute(f"SELECT uid, {', '.join(cols)} FROM {table}")}

    change = difference(held, rows, uids)
    if dates is not None:
        said = {r[0]: [r[1], r[2], bool(r[3])] for r in conn.execute("SELECT uid, created_at, updated_at, elsewhere FROM row_time")}
        now = {uids[key_of(t, row)]: dates.rows.get(key_as_said(t, row)) for t in TIMED_TABLES for row in rows.table(t)}
        change.dates = {uid: line and list(line) for uid, line in now.items() if said.get(uid) != (line and list(line))}
    return change


def difference(held: Callable[[str], Mapping[int, Row]], rows: Rows, uids: Mapping[Any, int]) -> Change:
    """What differs between the rows of each table by number, as `held` gives them, and these."""
    change = Change()
    for table in TABLE_ORDER:
        had, now = held(table), {uids[key_of(table, row)]: row for row in rows.table(table)}
        change.gone[table] = had.keys() - now.keys()
        change.rows[table] = {uid: row for uid, row in now.items() if had.get(uid) != row}
        change.takes_out = change.takes_out or bool(change.gone[table]) or not had.keys().isdisjoint(change.rows[table])
    return change


def js(values: Iterable[Any]) -> str:
    return json.dumps(list(values), ensure_ascii=False)


def _some(conn: sqlite3.Connection, table: str, rest: str, given: Sequence[Any] = ()) -> list[Row]:
    cols = TABLE_SPECS[table][0]
    return [dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table} {rest}", given)]


def _by_number(conn: sqlite3.Connection, table: str, numbers: Collection[int]) -> dict[int, Row]:
    cols = TABLE_SPECS[table][0]
    return {r[0]: dict(zip(cols, r[1:])) for r in conn.execute(f"SELECT uid, {', '.join(cols)} FROM {table} WHERE uid {IN}", (js(numbers),))}


def _part(conn: sqlite3.Connection, nodes: Collection[str], concepts: Collection[str], chunks: Collection[str]) -> Rows:
    """The few rows from which the search tables of these nodes, concepts and passages are made."""
    part = Rows.empty()
    named = (js(nodes),)
    part.set_table("node", _some(conn, "node", f"WHERE id {IN} ORDER BY id", named))
    links = _some(conn, "node_concept", f"WHERE node_id {IN} ORDER BY node_id, concept", named)
    part.set_table("node_concept", links)
    own = (js({x["concept"] for x in links if x["concept"].startswith(OWN_WORDS)} | set(concepts)),)
    part.set_table("term", _some(conn, "term", f"WHERE concept {IN} ORDER BY term, concept", own))
    part.set_table("concept", _some(conn, "concept", f"WHERE key {IN} ORDER BY key", own))
    keys = (js(f"node:{n}" for n in nodes),)
    part.set_table("evidence", _some(conn, "evidence", f"WHERE row_key {IN} ORDER BY row_key, seq", keys))
    part.set_table("review", _some(conn, "review", f"WHERE row_key {IN} ORDER BY row_key, round", keys))
    part.set_table("chunk", _some(conn, "chunk", f"WHERE chunk_id {IN} ORDER BY chunk_id", (js(chunks),)))
    return part


@dataclass
class _Made:
    """What the search tables say about a part: made once before the change and once after it, so that only the difference is written."""

    nodes: dict[str, tuple[tuple[str, ...], str | None]]
    chunks: dict[str, tuple[tuple[str, str], str]]
    found_by: dict[str, tuple[Any, ...]]  # by which a passage names a node
    plain: dict[str, set[tuple[Any, ...]]]  # table -> its lines


def _made(part: Rows, pack: Pack, concepts: Collection[str]) -> _Made:
    own, said = row_words(part, reviewed=True), row_words(part, reviewed=False)
    of_concepts = Rows.empty()
    of_concepts.set_table("concept", [c for c in part.table("concept") if c["key"] in concepts])
    of_concepts.set_table("term", [t for t in part.table("term") if t["concept"] in concepts])
    there = {n["id"] for n in part.table("node")}
    return _Made(
        {n["id"]: (tuple(map(index_text, (node_id_tokens(n["id"]), n["label"], n["summary"], own.get(n["id"], "")))),
                   index_text(said[n["id"]]) if said.get(n["id"]) else None) for n in part.table("node") if is_searchable(n, pack)},
        {c["chunk_id"]: ((index_text(chunk_title(c)), index_text(c["text"])), document_of(c["locator_json"])) for c in part.table("chunk") if says_something(c["text"])},
        {n["id"]: (n["label"], json.loads(n["attrs_json"] or "{}").get("symbol"), is_searchable(n, pack)) for n in part.table("node")},
        {
            "term_rule": {(x["term"], x["node_id"], x["rule_kind"]) for x in derive_term_rules(part, pack)},
            "node_name": {(name, n["id"]) for n in part.table("node") for name in keys_of_row(n["id"], n["label"])},
            "node_attr": {(f, n["id"], v) for n in part.table("node") for f, v in json.loads(n["attrs_json"] or "{}").items() if isinstance(v, (str, int, float))},
            "node_source": {(e["source"], e["row_key"].removeprefix("node:")) for e in part.table("evidence")},
            "node_review": {v for v in map(tuple, node_verdicts(part)) if v[0] in there},
            "concept_name": set(map(tuple, names_of_concepts(of_concepts))),
        },
    )


def _pointing_at(conn: sqlite3.Connection, change: Change) -> None:
    """Rows that hold a number which no longer stands for the name they say are written again, by name: the number went while the
    name stays, as after two branches were joined, or it stays while the row got another name. What names nothing then is refused."""
    renamed = {
        t: {uid for uid, row in _by_number(conn, t, change.rows.get(t, {}).keys()).items() if row_pk_tuple(t, row) != row_pk_tuple(t, change.rows[t][uid])}
        for t in TABLE_ORDER
    }
    for table in PARENTS_FIRST:
        for kind, column in REFERENCES.get(table, {}).values():
            parents = [t for t in TABLE_ORDER if t == kind or kind == "item"]
            went = {uid for t in parents for uid in (*change.gone.get(t, ()), *renamed[t])}
            if went:
                held = {r[0] for r in conn.execute(f"SELECT uid FROM {STORED[table]} WHERE {column} {IN}", (js(went),))}
                again = held - change.gone.setdefault(table, set()) - change.rows.setdefault(table, {}).keys()
                change.rows[table] |= _by_number(conn, table, again)


def _write_rows(db: Writing, change: Change, old: Mapping[str, dict[int, Row]]) -> None:
    """Gone rows first, and with them those that have another name now; then the new ones, those pointed at before those that point."""
    conn, row_time = db.connection(), MODELS["row_time"]
    away = {
        t: change.gone.get(t, set()) | {uid for uid, row in change.rows.get(t, {}).items() if uid in old[t] and _held(conn, t, uid) != row_pk_tuple(t, row)}
        for t in PARENTS_FIRST
    }
    # The times of a row go with it: those of a row that only has another name are put back.
    times = conn.execute(f"SELECT uid, created_at, updated_at, elsewhere FROM row_time WHERE uid {IN}", (js(u for t in away for u in away[t] - change.gone.get(t, set())),)).fetchall()
    for table in reversed(PARENTS_FIRST):
        take(db, MODELS[table], away[table])
    for table in PARENTS_FIRST:
        coming = change.rows.get(table, {})
        refers = REFERENCES.get(table, {})
        numbers = {}
        for col, (kind, _) in refers.items():
            names = (js({row[col] for row in coming.values() if row[col] is not None}),)
            numbers[col] = {r[0]: r[1] for r in conn.execute(f"SELECT {_NAME[kind]}, uid FROM {STORED.get(kind, kind)} WHERE {_NAME[kind]} {IN}", names)}
        put(db, MODELS[table], (
            (uid, *(numbers[c].get(row[c], 0) if c in refers and row[c] is not None else row[c] for c in TABLE_SPECS[table][0])) for uid, row in coming.items()))
    add(db, row_time, times)
    take(db, row_time, change.dates)
    add(db, row_time, ((uid, *line) for uid, line in change.dates.items() if line))


def _held(conn: sqlite3.Connection, table: str, uid: int) -> tuple[Any, ...]:
    return tuple(conn.execute(f"SELECT {', '.join(TABLE_SPECS[table][1])} FROM {table} WHERE uid = ?", (uid,)).fetchone())


def apply(db: Writing, pack: Pack, change: Change) -> None:
    """The caller has opened the transaction and ends it, whatever comes of this."""
    conn = db.connection()
    conn.execute("PRAGMA defer_foreign_keys = ON")
    add(db, built.SYNCING, [(1,)])
    _pointing_at(conn, change)
    old = {t: _by_number(conn, t, change.gone.get(t, set()) | change.rows.get(t, {}).keys()) for t in TABLE_ORDER}
    both = {t: [*old[t].values(), *change.rows.get(t, {}).values()] for t in TABLE_ORDER}
    # What has to be made again. Asked before and after the change: a row that is gone has left its traces.
    chunks = {c["chunk_id"] for c in both["chunk"]}
    concepts = {c["key"] for c in both["concept"]} | {t["concept"] for t in both["term"]}
    nodes = {n["id"] for n in both["node"]} | {x["node_id"] for x in both["node_concept"]}
    nodes |= {e["row_key"].removeprefix("node:") for t in ("evidence", "review") for e in both[t] if e["row_key"].startswith("node:")}
    nodes |= {r[0] for r in conn.execute(f"SELECT node_id FROM node_concept WHERE concept {IN}", (js(c for c in concepts if c.startswith(OWN_WORDS)),))}
    words = {x["term"] for x in both["term"]} | {x["phrase"] for x in both["concept"]} | {x["label"] for x in both["node"]}
    was = _made(_part(conn, nodes, concepts, chunks), pack, concepts)
    retyped = [uid for uid, row in change.rows.get("node", {}).items() if uid in old["node"] and old["node"][uid]["type"] != row["type"]]
    _write_rows(db, change, old)
    edge: Any = MODELS["edge"]
    evidence: Any = MODELS["evidence"]
    for uid in retyped:  # its relations and evidence are checked once more by their triggers
        edge.update({edge.rel: edge.rel}).where((edge.src == uid) | (edge.dst == uid)).execute(db)
        evidence.update({evidence.kind: evidence.kind}).where(evidence.item == uid).execute(db)
    part = _part(conn, nodes, concepts, chunks)
    now = _made(part, pack, concepts)
    _rows_by_words(db, nodes, was, now)
    _passages_by_words(db, chunks, was, now)
    for table in now.plain:
        _write_lines(db, table, was.plain[table], now.plain[table])
    _names_in_passages(db, pack, part, {n for n in nodes if was.found_by.get(n) != now.found_by.get(n)}, chunks)
    for table, had, has in (("node_fts", was.nodes, now.nodes), ("chunk_fts", was.chunks, now.chunks)):
        held = conn.execute("SELECT value FROM build_info WHERE key = ?", (f"{table}_lines",)).fetchone()[0]
        note(db, {f"{table}_lines": str(int(held) + len(has) - len(had))})
    longest = conn.execute("SELECT max(length(name)) FROM concept_name").fetchone()[0] or 0
    note(db, {"longest_name": str(longest)})
    _known_words(db, words)
    take(db, built.SYNCING, [1])


def _write_lines(db: Writing, table: str, was: set[tuple[Any, ...]], now: set[tuple[Any, ...]]) -> None:
    take_lines(db, LINES[table], sorted(was - now, key=repr))
    add(db, LINES[table], sorted(now - was, key=repr))


def write_filter_times(db: Writing, times: Mapping[str, Mapping[str, str]]) -> None:
    """The times that a filter asks for, beside the fields of the rows themselves. Asked after `apply`."""
    conn = db.connection()
    there = {r[0] for r in conn.execute("SELECT id FROM node")}
    now = {(f, node, at) for f, held in times.items() for node, at in held.items() if node in there}
    was = set(conn.execute("SELECT field, node_id, val FROM node_attr WHERE field IN ('@created', '@updated')"))
    _write_lines(db, "node_attr", was, now)


def _free(conn: sqlite3.Connection, table: str, column: str = "docid") -> int:
    return int(conn.execute(f"SELECT max({column}) FROM {table}").fetchone()[0] or 0) + 1


def _rows_by_words(db: Writing, nodes: Collection[str], was: _Made, now: _Made) -> None:
    """A search table keeps no text of its own: to take a line out, it needs exactly the text that was put in."""
    conn = db.connection()
    docs = dict(conn.execute(f"SELECT id, docid FROM node_fts_key WHERE id {IN}", (js(nodes),)).fetchall())
    changed = [n for n in sorted(nodes) if was.nodes.get(n) != now.nodes.get(n)]
    gone, new = [n for n in changed if n in was.nodes], [n for n in changed if n in now.nodes]
    forget(db, built.NODE_FTS, ((docs[n], *was.nodes[n][0]) for n in gone))
    forget(db, built.SAID_FTS, ((docs[n], was.nodes[n][1]) for n in gone if was.nodes[n][1] is not None))
    take(db, built.NODE_FTS_KEY, [docs[n] for n in gone if n not in now.nodes])
    first = [n for n in new if n not in was.nodes]
    docs |= {n: doc for doc, n in enumerate(first, _free(conn, "node_fts_key"))}
    add(db, built.NODE_FTS_KEY, ((docs[n], n) for n in first))
    add(db, built.NODE_FTS, ((docs[n], *now.nodes[n][0]) for n in new))
    add(db, built.SAID_FTS, ((docs[n], now.nodes[n][1]) for n in new if now.nodes[n][1] is not None))


def _letters(path: str) -> list[str]:
    small = path.lower()
    return sorted({*small} | letters_of(small))


def _passages_by_words(db: Writing, chunks: Collection[str], was: _Made, now: _Made) -> None:
    conn = db.connection()
    keys = conn.execute(f"SELECT chunk_id, docid, document FROM chunk_fts_key WHERE chunk_id {IN}", (js(chunks),)).fetchall()
    docs, left = {r[0]: r[1] for r in keys}, {r[0]: r[2] for r in keys}  # `left`: a document that may hold no passage any more
    changed = [c for c in sorted(chunks) if was.chunks.get(c) != now.chunks.get(c)]
    gone, new = [c for c in changed if c in was.chunks], [c for c in changed if c in now.chunks]
    forget(db, built.CHUNK_FTS, ((docs[c], *was.chunks[c][0]) for c in gone))
    take(db, built.CHUNK_FTS_KEY, [docs[c] for c in gone])
    docs |= {c: doc for doc, c in enumerate((c for c in new if c not in was.chunks), _free(conn, "chunk_fts_key"))}
    paths = {now.chunks[c][1] for c in new}
    numbers = dict(conn.execute(f"SELECT path, no FROM document WHERE path {IN}", (js(paths),)).fetchall())
    first = {path: no for no, path in enumerate(sorted(paths - numbers.keys()), _free(conn, "document", "no"))}
    add(db, built.DOCUMENT, ((no, path) for path, no in first.items()))
    add(db, built.DOCUMENT_LETTERS, ((letters, no) for path, no in first.items() for letters in _letters(path)))
    numbers |= first
    add(db, built.CHUNK_FTS_KEY, ((docs[c], c, numbers[now.chunks[c][1]]) for c in new))
    add(db, built.CHUNK_FTS, ((docs[c], *now.chunks[c][0]) for c in new))
    empty = conn.execute(
        f"SELECT no, path FROM document d WHERE no {IN} AND NOT EXISTS (SELECT 1 FROM chunk_fts_key WHERE document = d.no)", (js({left[c] for c in gone}),)).fetchall()
    take_lines(db, built.DOCUMENT_LETTERS, [(letters, no) for no, path in empty for letters in _letters(path)])
    take(db, built.DOCUMENT, [no for no, _ in empty])


def _names_in_passages(db: Writing, pack: Pack, part: Rows, renamed: set[str], chunks: Collection[str]) -> None:
    """A changed name is looked for in every passage, a changed passage is read for every name."""
    conn = db.connection()
    take(db, built.CHUNK_NODE_RULE, renamed, "node_id")
    take(db, built.CHUNK_NODE_RULE, chunks, "chunk_id")
    found: dict[tuple[str, str], str] = {}

    def look(nodes: list[Row], passages: Callable[[], list[Row]]) -> None:
        rows = Rows.empty()
        rows.set_table("node", nodes)
        rows.set_table("chunk", passages())
        found.update({(x["chunk_id"], x["node_id"]): x["matched_literal"] for x in derive_chunk_node_rules(rows, pack)})

    if alive := [n for n in part.table("node") if n["id"] in renamed]:
        look(alive, lambda: _some(conn, "chunk", "ORDER BY chunk_id"))
    if part.table("chunk"):
        look(_some(conn, "node", "ORDER BY id"), lambda: part.table("chunk"))
    add(db, built.CHUNK_NODE_RULE, ((*pair, text) for pair, text in found.items()))


def _known_words(db: Writing, words: Collection[str]) -> None:
    conn = db.connection()
    known = dict(conn.execute(f"SELECT word, no FROM known_word WHERE word {IN}", (js(words),)).fetchall())
    pairs = {word: shared_pairs(word) if word else () for word in sorted(words)}
    held = {word for word in pairs if pairs[word] and conn.execute(
        "SELECT EXISTS (SELECT 1 FROM node WHERE label = ?1)"
        " OR EXISTS (SELECT 1 FROM concept WHERE phrase = ?1 AND substr(key, 1, length(?2)) <> ?2)"
        " OR EXISTS (SELECT 1 FROM term WHERE term = ?1 AND substr(concept, 1, length(?2)) <> ?2)", (word, OWN_WORDS)).fetchone()[0]}
    gone = known.keys() - held
    take_lines(db, built.WORD_PAIR, [(p, known[word]) for word in gone for p in pairs[word]])
    take(db, built.KNOWN_WORD, [known[word] for word in gone])
    new = {word: no for no, word in enumerate(sorted(held - known.keys()), _free(conn, "known_word", "no"))}
    add(db, built.KNOWN_WORD, ((no, word, len(pairs[word])) for word, no in new.items()))
    add(db, built.WORD_PAIR, ((p, no) for word, no in new.items() for p in sorted(pairs[word])))
