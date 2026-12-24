"""Brings a database up to changed rows: the rows, and everything that is made from them.

The result is what a full build of the same rows gives, apart from the local numbers of the search tables. All of it happens in
the open transaction of the caller: it is there as a whole or not at all."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from kagkit.adapters.store.bigram import index_text, letters_of
from kagkit.domain.alignment import OWN_WORDS, names_of_concepts, shared_pairs
from kagkit.domain.chunking import says_something
from kagkit.domain.derived import chunk_title, derive_chunk_node_rules, derive_term_rules, is_searchable, node_id_tokens, row_words
from kagkit.domain.model import TABLE_ORDER, TABLE_SPECS, Rows, row_pk_tuple
from kagkit.domain.names import keys_of_row
from kagkit.domain.pack_schema import Pack
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes
from kagkit.domain.row_hash import node_verdicts, row_key_for_row
from kagkit.domain.row_time import TIMED_TABLES
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import REFERENCES
from kagkit.domain.validator import faults_without_sqlite

Row = dict[str, Any]
STORED = {t: f"{t}_row" if t in REFERENCES else t for t in TABLE_ORDER}
PARENTS_FIRST = ("source", "node", "concept", "schema_migration", "chunk", "edge", "concept_rel", "term", "node_concept", "chunk_node", "evidence", "review", "former_name")
_IN = "IN (SELECT value FROM json_each(?))"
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
    """What differs between the database and these rows; `uids` has the number of every row."""
    change = Change()
    for table in TABLE_ORDER:
        cols = TABLE_SPECS[table][0]
        had = {r[0]: r[1:] for r in conn.execute(f"SELECT uid, {', '.join(cols)} FROM {table}")}
        now = {uids[key_of(table, row)]: row for row in rows.table(table)}
        change.gone[table] = had.keys() - now.keys()
        change.rows[table] = {uid: row for uid, row in now.items() if had.get(uid) != tuple(row[c] for c in cols)}
        change.takes_out = change.takes_out or bool(change.gone[table]) or not had.keys().isdisjoint(change.rows[table])
    if dates is not None:
        said = {r[0]: [r[1], r[2], bool(r[3])] for r in conn.execute("SELECT uid, created_at, updated_at, elsewhere FROM row_time")}
        now = {uids[key_of(t, row)]: dates.rows.get(row_key_for_row(t, row)) for t in TIMED_TABLES for row in rows.table(t)}
        change.dates = {uid: line and list(line) for uid, line in now.items() if said.get(uid) != (line and list(line))}
    return change


def _js(values: Iterable[Any]) -> str:
    return json.dumps(list(values), ensure_ascii=False)


def _some(conn: sqlite3.Connection, table: str, rest: str, given: Sequence[Any] = ()) -> list[Row]:
    cols = TABLE_SPECS[table][0]
    return [dict(zip(cols, r)) for r in conn.execute(f"SELECT {', '.join(cols)} FROM {table} {rest}", given)]


def _by_number(conn: sqlite3.Connection, table: str, numbers: Collection[int]) -> dict[int, Row]:
    cols = TABLE_SPECS[table][0]
    return {r[0]: dict(zip(cols, r[1:])) for r in conn.execute(f"SELECT uid, {', '.join(cols)} FROM {table} WHERE uid {_IN}", (_js(numbers),))}


def _part(conn: sqlite3.Connection, nodes: Collection[str], concepts: Collection[str], chunks: Collection[str]) -> Rows:
    """The few rows from which the search tables of these nodes, concepts and passages are made."""
    part = Rows.empty()
    named = (_js(nodes),)
    part.set_table("node", _some(conn, "node", f"WHERE id {_IN} ORDER BY id", named))
    links = _some(conn, "node_concept", f"WHERE node_id {_IN} ORDER BY node_id, concept", named)
    part.set_table("node_concept", links)
    own = (_js({x["concept"] for x in links if x["concept"].startswith(OWN_WORDS)} | set(concepts)),)
    part.set_table("term", _some(conn, "term", f"WHERE concept {_IN} ORDER BY term, concept", own))
    part.set_table("concept", _some(conn, "concept", f"WHERE key {_IN} ORDER BY key", own))
    keys = (_js(f"node:{n}" for n in nodes),)
    part.set_table("evidence", _some(conn, "evidence", f"WHERE row_key {_IN} ORDER BY row_key, seq", keys))
    part.set_table("review", _some(conn, "review", f"WHERE row_key {_IN} ORDER BY row_key, round", keys))
    part.set_table("chunk", _some(conn, "chunk", f"WHERE chunk_id {_IN} ORDER BY chunk_id", (_js(chunks),)))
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
                held = {r[0] for r in conn.execute(f"SELECT uid FROM {STORED[table]} WHERE {column} {_IN}", (_js(went),))}
                again = held - change.gone.setdefault(table, set()) - change.rows.setdefault(table, {}).keys()
                change.rows[table] |= _by_number(conn, table, again)


def _write_rows(conn: sqlite3.Connection, change: Change, old: Mapping[str, dict[int, Row]]) -> None:
    """Gone rows first, and with them those that have another name now; then the new ones, those pointed at before those that point."""
    away = {
        t: change.gone.get(t, set()) | {uid for uid, row in change.rows.get(t, {}).items() if uid in old[t] and _held(conn, t, uid) != row_pk_tuple(t, row)}
        for t in PARENTS_FIRST
    }
    times = conn.execute(f"SELECT uid, created_at, updated_at, elsewhere FROM row_time WHERE uid {_IN}", (_js(u for t in away for u in away[t] - change.gone.get(t, set())),)).fetchall()
    for table in reversed(PARENTS_FIRST):
        conn.executemany(f"DELETE FROM {STORED[table]} WHERE uid = ?", ((uid,) for uid in sorted(away[table])))
    for table in PARENTS_FIRST:
        coming = change.rows.get(table, {})
        if not coming:
            continue
        cols = TABLE_SPECS[table][0]
        refers = REFERENCES.get(table, {})
        numbers = {}
        for col, (kind, _) in refers.items():
            names = (_js({row[col] for row in coming.values() if row[col] is not None}),)
            numbers[col] = {r[0]: r[1] for r in conn.execute(f"SELECT {_NAME[kind]}, uid FROM {STORED.get(kind, kind)} WHERE {_NAME[kind]} {_IN}", names)}
        held = [refers[c][1] if c in refers else c for c in cols]
        conn.executemany(
            f"INSERT INTO {STORED[table]} (uid, {', '.join(held)}) VALUES (?{', ?' * len(cols)})"
            f" ON CONFLICT (uid) DO UPDATE SET {', '.join(f'{c} = excluded.{c}' for c in held)}",
            ((uid, *(numbers[c].get(row[c], 0) if c in refers and row[c] is not None else row[c] for c in cols)) for uid, row in coming.items()))
    conn.executemany("INSERT INTO row_time (uid, created_at, updated_at, elsewhere) VALUES (?, ?, ?, ?)", times)
    conn.executemany("DELETE FROM row_time WHERE uid = ?", ((uid,) for uid in change.dates))
    conn.executemany("INSERT INTO row_time (uid, created_at, updated_at, elsewhere) VALUES (?, ?, ?, ?)", ((uid, *line) for uid, line in change.dates.items() if line))


def _held(conn: sqlite3.Connection, table: str, uid: int) -> tuple[Any, ...]:
    return tuple(conn.execute(f"SELECT {', '.join(TABLE_SPECS[table][1])} FROM {table} WHERE uid = ?", (uid,)).fetchone())


def apply(conn: sqlite3.Connection, pack: Pack, change: Change) -> None:
    """The caller has opened a transaction with BEGIN IMMEDIATE and commits it; an error leaves everything to its ROLLBACK."""
    new = Rows.empty()
    for table, coming in change.rows.items():
        new.set_table(table, list(coming.values()))
    if faults := faults_without_sqlite(new):
        raise sqlite3.IntegrityError(faults[0][2])
    conn.execute("PRAGMA defer_foreign_keys = ON")
    conn.execute("INSERT INTO syncing (n) VALUES (1)")
    _pointing_at(conn, change)
    old = {t: _by_number(conn, t, change.gone.get(t, set()) | change.rows.get(t, {}).keys()) for t in TABLE_ORDER}
    both = {t: [*old[t].values(), *change.rows.get(t, {}).values()] for t in TABLE_ORDER}
    # What has to be made again. Asked before and after the change: a row that is gone has left its traces.
    chunks = {c["chunk_id"] for c in both["chunk"]}
    concepts = {c["key"] for c in both["concept"]} | {t["concept"] for t in both["term"]}
    nodes = {n["id"] for n in both["node"]} | {x["node_id"] for x in both["node_concept"]}
    nodes |= {e["row_key"].removeprefix("node:") for t in ("evidence", "review") for e in both[t] if e["row_key"].startswith("node:")}
    nodes |= {r[0] for r in conn.execute(f"SELECT node_id FROM node_concept WHERE concept {_IN}", (_js(c for c in concepts if c.startswith(OWN_WORDS)),))}
    words = {x["term"] for x in both["term"]} | {x["phrase"] for x in both["concept"]} | {x["label"] for x in both["node"]}
    was = _made(_part(conn, nodes, concepts, chunks), pack, concepts)
    retyped = [uid for uid, row in change.rows.get("node", {}).items() if uid in old["node"] and old["node"][uid]["type"] != row["type"]]
    _write_rows(conn, change, old)
    for uid in retyped:  # its relations and evidence are checked once more by their triggers
        conn.execute("UPDATE edge_row SET rel = rel WHERE src = ?1 OR dst = ?1", (uid,))
        conn.execute("UPDATE evidence_row SET kind = kind WHERE item = ?", (uid,))
    part = _part(conn, nodes, concepts, chunks)
    now = _made(part, pack, concepts)
    _rows_by_words(conn, nodes, was, now)
    _passages_by_words(conn, chunks, was, now)
    for table in now.plain:
        _write_lines(conn, table, was.plain[table], now.plain[table])
    _names_in_passages(conn, pack, part, {n for n in nodes if was.found_by.get(n) != now.found_by.get(n)}, chunks)
    for table, had, has in (("node_fts", was.nodes, now.nodes), ("chunk_fts", was.chunks, now.chunks)):
        conn.execute("UPDATE build_info SET value = CAST(value + ? AS TEXT) WHERE key = ?", (len(has) - len(had), f"{table}_lines"))
    longest = conn.execute("SELECT max(length(name)) FROM concept_name").fetchone()[0] or 0
    conn.execute("UPDATE build_info SET value = ? WHERE key = 'longest_name'", (str(longest),))
    _known_words(conn, words)
    conn.execute("DELETE FROM syncing")


def _write_lines(conn: sqlite3.Connection, table: str, was: set[tuple[Any, ...]], now: set[tuple[Any, ...]]) -> None:
    cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
    conn.executemany(f"DELETE FROM {table} WHERE {' AND '.join(c + ' = ?' for c in cols)}", sorted(was - now, key=repr))
    conn.executemany(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", sorted(now - was, key=repr))


def write_filter_times(conn: sqlite3.Connection, times: Mapping[str, Mapping[str, str]]) -> None:
    """The times that a filter asks for, beside the fields of the rows themselves. Asked after `apply`."""
    there = {r[0] for r in conn.execute("SELECT id FROM node")}
    now = {(f, node, at) for f, held in times.items() for node, at in held.items() if node in there}
    was = set(conn.execute("SELECT field, node_id, val FROM node_attr WHERE field IN ('@created', '@updated')"))
    _write_lines(conn, "node_attr", was, now)


def _free(conn: sqlite3.Connection, table: str) -> int:
    return int(conn.execute(f"SELECT max(docid) FROM {table}").fetchone()[0] or 0) + 1


def _rows_by_words(conn: sqlite3.Connection, nodes: Collection[str], was: _Made, now: _Made) -> None:
    """A search table keeps no text of its own: to take a line out, it needs exactly the text that was put in."""
    docs = dict(conn.execute(f"SELECT id, docid FROM node_fts_key WHERE id {_IN}", (_js(nodes),)).fetchall())
    free = _free(conn, "node_fts_key")
    for node in sorted(nodes):
        before, after = was.nodes.get(node), now.nodes.get(node)
        if before == after:
            continue
        doc = docs.get(node)
        if before:
            conn.execute("INSERT INTO node_fts (node_fts, rowid, id_tokens, label, summary, words) VALUES ('delete', ?, ?, ?, ?, ?)", (doc, *before[0]))
            if before[1] is not None:
                conn.execute("INSERT INTO said_fts (said_fts, rowid, words) VALUES ('delete', ?, ?)", (doc, before[1]))
        if after is None:
            conn.execute("DELETE FROM node_fts_key WHERE docid = ?", (doc,))
            continue
        if before is None:
            doc, free = free, free + 1
            conn.execute("INSERT INTO node_fts_key (docid, id) VALUES (?, ?)", (doc, node))
        conn.execute("INSERT INTO node_fts (rowid, id_tokens, label, summary, words) VALUES (?, ?, ?, ?, ?)", (doc, *after[0]))
        if after[1] is not None:
            conn.execute("INSERT INTO said_fts (rowid, words) VALUES (?, ?)", (doc, after[1]))


def _passages_by_words(conn: sqlite3.Connection, chunks: Collection[str], was: _Made, now: _Made) -> None:
    docs = {r[0]: (r[1], r[2]) for r in conn.execute(f"SELECT chunk_id, docid, document FROM chunk_fts_key WHERE chunk_id {_IN}", (_js(chunks),))}
    free = _free(conn, "chunk_fts_key")
    left: set[int] = set()  # documents that may hold no passage any more
    for chunk in sorted(chunks):
        before, after = was.chunks.get(chunk), now.chunks.get(chunk)
        if before == after:
            continue
        doc, of = docs.get(chunk, (0, 0))
        if before:
            conn.execute("INSERT INTO chunk_fts (chunk_fts, rowid, title, body) VALUES ('delete', ?, ?, ?)", (doc, *before[0]))
            conn.execute("DELETE FROM chunk_fts_key WHERE docid = ?", (doc,))
            left.add(of)
        if after:
            if not before:
                doc, free = free, free + 1
            found = conn.execute("SELECT no FROM document WHERE path = ?", (after[1],)).fetchone()
            if found is None:
                found = (_free_document(conn),)
                conn.execute("INSERT INTO document (no, path) VALUES (?, ?)", (found[0], after[1]))
                conn.executemany("INSERT INTO document_letters (letters, document) VALUES (?, ?)", ((p, found[0]) for p in sorted({*after[1].lower()} | letters_of(after[1].lower()))))
            conn.execute("INSERT INTO chunk_fts_key (docid, chunk_id, document) VALUES (?, ?, ?)", (doc, chunk, found[0]))
            conn.execute("INSERT INTO chunk_fts (rowid, title, body) VALUES (?, ?, ?)", (doc, *after[0]))
    for no in sorted(left):
        if conn.execute("SELECT 1 FROM chunk_fts_key WHERE document = ? LIMIT 1", (no,)).fetchone() is None:
            path = str(conn.execute("SELECT path FROM document WHERE no = ?", (no,)).fetchone()[0]).lower()
            conn.executemany("DELETE FROM document_letters WHERE letters = ? AND document = ?", ((p, no) for p in {*path} | letters_of(path)))
            conn.execute("DELETE FROM document WHERE no = ?", (no,))


def _free_document(conn: sqlite3.Connection) -> int:
    return int(conn.execute("SELECT max(no) FROM document").fetchone()[0] or 0) + 1


def _names_in_passages(conn: sqlite3.Connection, pack: Pack, part: Rows, renamed: set[str], chunks: Collection[str]) -> None:
    """A changed name is looked for in every passage, a changed passage is read for every name."""
    conn.execute(f"DELETE FROM chunk_node_rule WHERE node_id {_IN}", (_js(renamed),))
    conn.execute(f"DELETE FROM chunk_node_rule WHERE chunk_id {_IN}", (_js(chunks),))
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
    conn.executemany("INSERT INTO chunk_node_rule (chunk_id, node_id, matched_literal) VALUES (?, ?, ?)", ((*pair, text) for pair, text in found.items()))


def _known_words(conn: sqlite3.Connection, words: Collection[str]) -> None:
    for word in sorted(words):
        pairs = shared_pairs(word) if word else ()
        held = bool(pairs) and conn.execute(
            "SELECT EXISTS (SELECT 1 FROM node WHERE label = ?1)"
            " OR EXISTS (SELECT 1 FROM concept WHERE phrase = ?1 AND substr(key, 1, length(?2)) <> ?2)"
            " OR EXISTS (SELECT 1 FROM term WHERE term = ?1 AND substr(concept, 1, length(?2)) <> ?2)", (word, OWN_WORDS)).fetchone()[0]
        known = conn.execute("SELECT no FROM known_word WHERE word = ?", (word,)).fetchone()
        if held and known is None:
            no = int(conn.execute("SELECT max(no) FROM known_word").fetchone()[0] or 0) + 1
            conn.execute("INSERT INTO known_word (no, word, pairs) VALUES (?, ?, ?)", (no, word, len(pairs)))
            conn.executemany("INSERT INTO word_pair (pair, no) VALUES (?, ?)", ((p, no) for p in sorted(pairs)))
        elif known is not None and not held:
            conn.executemany("DELETE FROM word_pair WHERE pair = ? AND no = ?", ((p, known[0]) for p in pairs))
            conn.execute("DELETE FROM known_word WHERE no = ?", known)
