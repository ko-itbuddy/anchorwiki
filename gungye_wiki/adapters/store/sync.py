"""Brings a database up to changed rows: the rows, and everything that is made from them.

The result is what a full build of the same rows gives, apart from the local numbers of the search tables. All of it happens in
the open transaction of the caller: it is there as a whole or not at all."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

import peewee as pw

from gungye_wiki.adapters.store import built_tables as built, read_models as seen
from gungye_wiki.adapters.store.bigram import index_text, letters_of
from gungye_wiki.adapters.store.local_text import TABLE as PASSAGES, held_texts, with_texts
from gungye_wiki.adapters.store.models import ITEM, MODELS
from gungye_wiki.adapters.store.opened import ask, ask_chunked, ask_in_cached, chunks_of, numbered, told
from gungye_wiki.adapters.store.read_models import stored_columns
from gungye_wiki.adapters.store.rows import Writing, add, forget, note, put, take, take_lines
from gungye_wiki.adapters.store.subtypes import delete_child_details, write_details
from gungye_wiki.domain.alignment import OWN_WORDS, names_of_concepts, shared_pairs, term_review_keys
from gungye_wiki.domain.chunking import says_something
from gungye_wiki.domain.derived import chunk_title, derive_chunk_node_rules, derive_term_rules, is_searchable, node_id_tokens, row_words
from gungye_wiki.domain.model import TABLE_ORDER, Rows, row_pk_tuple
from gungye_wiki.domain.names import keys_of_row
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.passages import document_of
from gungye_wiki.domain.record_date import RowTimes
from gungye_wiki.domain.row_hash import key_as_said, node_verdicts
from gungye_wiki.domain.row_time import TIMED_TABLES
from gungye_wiki.domain.row_uids import key_of
from gungye_wiki.domain.stored_tables import REFERENCES

Row = dict[str, Any]
PARENTS_FIRST = ("source", "node", "concept", "schema_migration", "chunk", "edge", "concept_rel", "term", "node_concept", "chunk_node", "evidence", "review", "former_name")
LINES = {model._meta.table_name: model for model in (built.TERM_RULE, built.NODE_NAME, built.NODE_ATTR, built.NODE_SOURCE, built.NODE_REVIEW, built.CONCEPT_NAME)}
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
    change = difference(lambda table: numbered(conn, table), rows, uids)
    if dates is not None:
        said = {uid: [made, changed, bool(elsewhere)] for uid, made, changed, elsewhere in ask(conn, seen.ROW_TIME.select())}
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


def _by_number(conn: sqlite3.Connection, table: str, numbers: Collection[int]) -> dict[int, Row]:
    out: dict[int, Row] = {}
    for chunk in chunks_of(sorted(set(numbers))):
        out |= numbered(conn, table, seen.VIEW[table].uid.in_(chunk))
    return out


def _numbers(conn: sqlite3.Connection, number: Any, name: Any, names: Collection[str]) -> dict[str, int]:
    """Name -> number, of those of these names that the table of the two columns has."""
    return dict(ask_in_cached(conn, name.model._meta.table_name, (name.column_name, number.column_name), name.column_name, sorted(set(names))))


def _part(conn: sqlite3.Connection, nodes: Collection[str], concepts: Collection[str], chunks: Collection[str]) -> Rows:
    """The few rows from which the search tables of these nodes, concepts and passages are made."""
    part = Rows.empty()

    def bring(table: str, column: str, names: Collection[str]) -> None:
        merged: dict[int, Row] = {}
        for chunk in chunks_of(sorted(set(names))):
            merged |= numbered(conn, table, getattr(seen.VIEW[table], column).in_(chunk), in_order=True)
        part.set_table(table, [merged[k] for k in sorted(merged)])

    bring("node", "id", nodes)
    bring("node_concept", "node_id", nodes)
    own = {x["concept"] for x in part.table("node_concept") if x["concept"].startswith(OWN_WORDS)} | set(concepts)
    bring("term", "concept", own)
    bring("concept", "key", own)
    node_keys = [f"node:{n}" for n in nodes]
    bring("evidence", "row_key", node_keys)
    bring("review", "row_key", node_keys + term_review_keys(part))
    bring("chunk", "chunk_id", chunks)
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
    of_concepts.set_table("review", [r for r in part.table("review") if r["row_key"].startswith("term:")])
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
            "node_review": set(node_verdicts(part)),
            "concept_name": set(map(tuple, names_of_concepts(of_concepts))),
        },
    )


def _pointing_at(conn: sqlite3.Connection, change: Change, old: dict[str, dict[int, Row]]) -> None:
    """Rows that hold a number which no longer stands for the name they say are written again, by name: the number went while the
    name stays, as after two branches were joined, or it stays while the row got another name. What names nothing then is refused."""
    renamed = {
        t: {uid for uid, row in old[t].items() if uid in change.rows.get(t, {}) and row_pk_tuple(t, row) != row_pk_tuple(t, change.rows[t][uid])}
        for t in TABLE_ORDER
    }
    for table in PARENTS_FIRST:
        for kind, column in REFERENCES.get(table, {}).values():
            parents = [t for t in TABLE_ORDER if t == kind or kind == "item"]
            went = {uid for t in parents for uid in (*change.gone.get(t, ()), *renamed[t])}
            if went:
                stored: Any = MODELS[table]
                held = {uid for (uid,) in ask_in_cached(conn, stored._meta.table_name, ("uid",), column, sorted(went))}
                again = held - change.gone.setdefault(table, set()) - change.rows.setdefault(table, {}).keys()
                if again:
                    extra = _by_number(conn, table, again)
                    change.rows[table] |= extra
                    old[table] |= extra


def _write_rows(db: Writing, pack: Pack, change: Change, old: Mapping[str, dict[int, Row]]) -> None:
    """Gone rows first, and with them those that have another name now; then the new ones, those pointed at before those that point."""
    conn, row_time, held_time = db.connection(), MODELS["row_time"], seen.ROW_TIME
    away = {
        t: change.gone.get(t, set()) | {uid for uid, row in change.rows.get(t, {}).items() if uid in old[t] and row_pk_tuple(t, old[t][uid]) != row_pk_tuple(t, row)}
        for t in PARENTS_FIRST
    }
    # The times of a row go with it: those of a row that only has another name are put back.
    renamed = [uid for t in away for uid in away[t] - change.gone.get(t, set())]
    times = ask_chunked(conn, sorted(set(renamed)), lambda chunk: held_time.select().where(held_time.uid.in_(chunk)))
    for table in reversed(PARENTS_FIRST):
        take(db, MODELS[table], away[table])
    for table in PARENTS_FIRST:
        coming = change.rows.get(table, {})
        refers = REFERENCES.get(table, {})
        cols_t = stored_columns(table)
        numbers = {}
        for col, (kind, _) in refers.items():
            parent: Any = ITEM if kind == "item" else MODELS[kind]
            numbers[col] = _numbers(conn, parent.uid, getattr(parent, _NAME[kind]), {row[col] for row in coming.values() if row[col] is not None})
            if kind == table:  # the one it points at may come with it
                numbers[col] |= {row[_NAME[kind]]: uid for uid, row in coming.items()}
        put(db, MODELS[table], (
            (uid, *(numbers[c].get(row[c], 0) if c in refers and row[c] is not None else row.get(c) for c in cols_t)) for uid, row in coming.items()))
        if coming and table in ("source", "node", "edge", "evidence", "chunk"):
            items_in = list(coming.items())
            existing = [(uid, row) for uid, row in items_in if uid in old[table]]
            if existing:
                delete_child_details(db, table, existing, pack)
            refused = write_details(db, table, items_in, pack, upsert=True)
            if refused:
                raise refused[0][2]
    put(db, row_time, times)
    gone_dates = [uid for uid, line in change.dates.items() if not line]
    if gone_dates:
        take(db, row_time, gone_dates)
    put(db, row_time, ((uid, *line) for uid, line in change.dates.items() if line))


def apply(db: Writing, pack: Pack, change: Change) -> None:
    """The caller has opened the transaction and ends it, whatever comes of this."""
    conn = db.connection()
    conn.execute("PRAGMA defer_foreign_keys = ON")
    add(db, built.SYNCING, [(1,)])
    old = {t: _by_number(conn, t, change.gone.get(t, set()) | change.rows.get(t, {}).keys()) for t in TABLE_ORDER}
    _pointing_at(conn, change, old)
    both = {t: [*old[t].values(), *change.rows.get(t, {}).values()] for t in TABLE_ORDER}
    # What has to be made again. Asked before and after the change: a row that is gone has left its traces.
    chunks = {c["chunk_id"] for c in both["chunk"]}
    concepts = {c["key"] for c in both["concept"]} | {t["concept"] for t in both["term"]}
    concepts |= {r["row_key"].split("|", 1)[1] for r in both["review"]
                 if r["row_key"].startswith("term:") and "|" in r["row_key"]}
    nodes = {n["id"] for n in both["node"]} | {x["node_id"] for x in both["node_concept"]}
    nodes |= {e["row_key"].removeprefix("node:") for t in ("evidence", "review") for e in both[t] if e["row_key"].startswith("node:")}
    nodes |= {n for (n,) in ask_in_cached(conn, "node_concept", ("node_id",), "concept", sorted(c for c in concepts if c.startswith(OWN_WORDS)))}
    words = {x["term"] for x in both["term"]} | {x["phrase"] for x in both["concept"]} | {x["label"] for x in both["node"]}
    was = _made(_part(conn, nodes, concepts, chunks), pack, concepts)
    retyped = [uid for uid, row in change.rows.get("node", {}).items() if uid in old["node"] and old["node"][uid]["type"] != row["type"]]
    _write_rows(db, pack, change, old)
    edge: Any = MODELS["edge"]
    evidence: Any = MODELS["evidence"]
    for chunk in chunks_of(retyped):  # its relations and evidence are checked once more by their triggers
        edge.update({edge.rel: edge.rel}).where(edge.src.in_(chunk) | edge.dst.in_(chunk)).execute(db)
        evidence.update({evidence.kind: evidence.kind}).where(evidence.item.in_(chunk)).execute(db)
    part = _part(conn, nodes, concepts, chunks)
    now = _made(part, pack, concepts)
    _rows_by_words(db, nodes, was, now)
    _passages_by_words(db, chunks, was, now)
    for table in now.plain:
        _write_lines(db, table, was.plain[table], now.plain[table])
    _names_in_passages(db, pack, part, {n for n in nodes if was.found_by.get(n) != now.found_by.get(n)}, chunks)
    for table, had, has in (("node_fts", was.nodes, now.nodes), ("chunk_fts", was.chunks, now.chunks)):
        [held] = told(conn, f"{table}_lines")
        note(db, {f"{table}_lines": str(int(str(held)) + len(has) - len(had))})
    longest = ask(conn, seen.CONCEPT_NAME.select(pw.fn.max(pw.fn.length(seen.CONCEPT_NAME.name)))).fetchone()[0] or 0
    note(db, {"longest_name": str(longest)})
    _known_words(db, words)
    take(db, built.SYNCING, [1])


def _write_lines(db: Writing, table: str, was: set[tuple[Any, ...]], now: set[tuple[Any, ...]]) -> None:
    take_lines(db, LINES[table], sorted(was - now, key=repr))
    add(db, LINES[table], sorted(now - was, key=repr))


def write_filter_times(db: Writing, times: Mapping[str, Mapping[str, str]]) -> None:
    """The times that a filter asks for, beside the fields of the rows themselves. Asked after `apply`."""
    conn, held_attr = db.connection(), seen.NODE_ATTR
    there = {n for (n,) in ask(conn, seen.NODE.select(seen.NODE.id))}
    now = {(f, node, at) for f, held in times.items() for node, at in held.items() if node in there}
    was = set(ask(conn, held_attr.select().where(held_attr.field.in_(("@created", "@updated")))))
    _write_lines(db, "node_attr", was, now)


def _free(conn: sqlite3.Connection, number: Any) -> int:
    return int(ask(conn, number.model.select(pw.fn.max(number))).fetchone()[0] or 0) + 1


def _rows_by_words(db: Writing, nodes: Collection[str], was: _Made, now: _Made) -> None:
    """A search table keeps no text of its own: to take a line out, it needs exactly the text that was put in."""
    conn, key = db.connection(), seen.NODE_FTS_KEY
    docs = _numbers(conn, key.docid, key.id, nodes)
    changed = [n for n in sorted(nodes) if was.nodes.get(n) != now.nodes.get(n)]
    gone, new = [n for n in changed if n in was.nodes], [n for n in changed if n in now.nodes]
    forget(db, built.NODE_FTS, ((docs[n], *was.nodes[n][0]) for n in gone))
    forget(db, built.SAID_FTS, ((docs[n], was.nodes[n][1]) for n in gone if was.nodes[n][1] is not None))
    take(db, built.NODE_FTS_KEY, [docs[n] for n in gone if n not in now.nodes])
    first = [n for n in new if n not in was.nodes]
    docs |= {n: doc for doc, n in enumerate(first, _free(conn, key.docid))}
    add(db, built.NODE_FTS_KEY, ((docs[n], n) for n in first))
    add(db, built.NODE_FTS, ((docs[n], *now.nodes[n][0]) for n in new))
    add(db, built.SAID_FTS, ((docs[n], now.nodes[n][1]) for n in new if now.nodes[n][1] is not None))


def _letters(path: str) -> list[str]:
    small = path.lower()
    return sorted({*small} | letters_of(small))


def _passages_by_words(db: Writing, chunks: Collection[str], was: _Made, now: _Made) -> None:
    conn, key, document = db.connection(), seen.CHUNK_FTS_KEY, seen.DOCUMENT
    keys = ask_in_cached(conn, "chunk_fts_key", ("chunk_id", "docid", "document"), "chunk_id", sorted(set(chunks)))
    docs, left = {r[0]: r[1] for r in keys}, {r[0]: r[2] for r in keys}  # `left`: a document that may hold no passage any more
    changed = [c for c in sorted(chunks) if was.chunks.get(c) != now.chunks.get(c)]
    gone, new = [c for c in changed if c in was.chunks], [c for c in changed if c in now.chunks]
    forget(db, built.CHUNK_FTS, ((docs[c], *was.chunks[c][0]) for c in gone))
    take(db, built.CHUNK_FTS_KEY, [docs[c] for c in gone])
    docs |= {c: doc for doc, c in enumerate((c for c in new if c not in was.chunks), _free(conn, key.docid))}
    paths = {now.chunks[c][1] for c in new}
    numbers = _numbers(conn, document.no, document.path, paths)
    first = {path: no for no, path in enumerate(sorted(paths - numbers.keys()), _free(conn, document.no))}
    add(db, built.DOCUMENT, ((no, path) for path, no in first.items()))
    add(db, built.DOCUMENT_LETTERS, ((letters, no) for path, no in first.items() for letters in _letters(path)))
    numbers |= first
    add(db, built.CHUNK_FTS_KEY, ((docs[c], c, numbers[now.chunks[c][1]]) for c in new))
    add(db, built.CHUNK_FTS, ((docs[c], *now.chunks[c][0]) for c in new))
    empty = ask_chunked(conn, sorted({left[c] for c in gone}), lambda chunk: document.select().where(document.no.in_(chunk) & ~pw.fn.EXISTS(key.select(key.docid).where(key.document == document.no))))
    take_lines(db, built.DOCUMENT_LETTERS, [(letters, no) for no, path in empty for letters in _letters(path)])
    take(db, built.DOCUMENT, [no for no, _ in empty])


def _names_in_passages(db: Writing, pack: Pack, part: Rows, renamed: set[str], chunks: Collection[str]) -> None:
    """A changed name is looked for in every passage, a changed passage is read for every name."""
    conn = db.connection()
    take(db, built.CHUNK_NODE_RULE, renamed, "node_id")
    take(db, built.CHUNK_NODE_RULE, chunks, "chunk_id")
    found: dict[tuple[str, str], str] = {}

    def every(table: str) -> list[Row]:
        return list(numbered(conn, table, in_order=True).values())

    def look(nodes: list[Row], passages: list[Row]) -> None:
        rows = Rows.empty()
        rows.set_table("node", nodes)
        rows.set_table("chunk", passages)
        found.update({(x["chunk_id"], x["node_id"]): x["matched_literal"] for x in derive_chunk_node_rules(rows, pack)})

    if alive := [n for n in part.table("node") if n["id"] in renamed]:
        look(alive, every("chunk"))
    if part.table("chunk"):
        look(every("node"), part.table("chunk"))
    add(db, built.CHUNK_NODE_RULE, ((*pair, text) for pair, text in found.items()))


def _known_words(db: Writing, words: Collection[str]) -> None:
    conn, node, concept, term = db.connection(), seen.NODE, seen.VIEW["concept"], seen.VIEW["term"]
    known = _numbers(conn, seen.KNOWN_WORD.no, seen.KNOWN_WORD.word, words)
    pairs = {word: shared_pairs(word) if word else () for word in sorted(words)}

    held: set[str] = set()
    active_words = [w for w in pairs if pairs[w]]
    for word, key in ((node.label, None), (concept.phrase, concept.key), (term.term, term.concept)):
        rows_found = ask_chunked(
            conn,
            active_words,
            lambda chunk: word.model.select(word).where(word.in_(chunk)) if key is None else word.model.select(word).where(word.in_(chunk), pw.fn.substr(key, 1, len(OWN_WORDS)) != OWN_WORDS),
        )
        held |= {w for (w,) in rows_found}
    gone = known.keys() - held
    take_lines(db, built.WORD_PAIR, [(p, known[word]) for word in gone for p in pairs[word]])
    take(db, built.KNOWN_WORD, [known[word] for word in gone])
    new = {word: no for no, word in enumerate(sorted(held - known.keys()), _free(conn, seen.KNOWN_WORD.no))}
    add(db, built.KNOWN_WORD, ((no, word, len(pairs[word])) for word, no in new.items()))
    add(db, built.WORD_PAIR, ((p, no) for word, no in new.items() for p in sorted(pairs[word])))
