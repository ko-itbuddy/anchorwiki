"""SQLite derived KnowledgeStore adapter (STRICT, WITHOUT ROWID, FTS5)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from collections.abc import Callable, Collection, Iterable, Mapping
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, Any

from kagkit.adapters.store.bigram import index_text, letters_of
from kagkit.adapters.store.by_name import ByName
from kagkit.adapters.store.by_words import ByWords
from kagkit.adapters.store.opened import ask, chunks_of, numbered, things, told
from kagkit.adapters.store.read_models import CHUNK, SCHEMA, stored_columns
from kagkit.adapters.store.stored import Stored
from kagkit.adapters.store.tables import rules_and_views
from kagkit.adapters.system.any_link import is_link
from kagkit.domain import faults
from kagkit.domain.alignment import known_words, names_of_concepts, shared_pairs
from kagkit.domain.chunking import says_something
from kagkit.domain.derived import (
    row_words,
    chunk_title,
    derive_chunk_node_rules,
    derive_term_rules,
    is_searchable,
    node_id_tokens,
    words_for_groups,
)
from kagkit.domain.grouping import GROUPS
from kagkit.domain.links import without_links
from kagkit.domain.model import (
    CONFIDENCE_VALUES,
    JSON_COLUMNS,
    OPTIONAL_COLUMNS,
    ORIGIN_VALUES,
    TABLE_ORDER,
    TABLE_SPECS,
    every_column,
    VERDICT_VALUES,
    Rows,
    StoreDivergedError,
)
from kagkit.domain.names import keys_of_row
from kagkit.domain.pack_schema import Pack
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes
from kagkit.domain.row_hash import node_verdicts
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import NAMED, REFERENCES, numbers_by_name, numbers_for
from kagkit.domain.validator import joined_types, supported_types, validate_attrs, validate_values

if TYPE_CHECKING:  # what writes loads Peewee, and a question needs none
    from kagkit.adapters.store.rows import Writing


STORE_LAYOUT_VERSION = "2"
_REFUSES = (sqlite3.IntegrityError, OverflowError, UnicodeEncodeError)  # a rule; a number or a character that no column can hold
Refused = tuple[str, dict[str, Any], Exception]  # table, row, what SQLite said


def _allowed(pack: Pack, table: str, column: str) -> list[str]:
    if column == "rel":
        return sorted(pack.all_concept_rels() if table == "concept_rel" else pack.rels)
    values: dict[str, Iterable[str]] = {
        "type": pack.node_types, "kind": pack.evidence_kinds, "origin": ORIGIN_VALUES, "confidence": CONFIDENCE_VALUES, "verdict": VERDICT_VALUES,
    }
    return sorted(values[column])


def _bad_json_obj(val: Any) -> bool:
    if not isinstance(val, str):
        return True
    try:
        return not isinstance(json.loads(val), dict)
    except ValueError:
        return True


def _why(exc: Exception, table: str, row: dict[str, Any], pack: Pack, rows: Rows) -> str:
    """The sentence for a refused row, with the values that its rule names."""
    values: dict[str, Any] = {}
    rule = str(exc)
    if rule in ("start_type", "end_type", "pair_type"):
        start, end = (str((rows.get("node", (row[c],)) or {}).get("type")) for c in ("src", "dst"))
        spec = pack.rels[row["rel"]]
        values = {"rel": row["rel"], "start": start, "end": end, "allowed": ", ".join(sorted(spec.src if rule == "start_type" else spec.dst))}
    elif rule == "evidence_kind":
        values = {"kind": row["kind"], "type": (rows.get("node", (row["row_key"].partition(":")[2],)) or {}).get("type")}
    elif rule == "attrs" and table not in ("node", "edge"):
        column = next((c for c in sorted(JSON_COLUMNS) if c in row and _bad_json_obj(row[c])), "")
        return faults.say("json_form", table, row, column=column)
    elif rule == "attrs":
        said = validate_values(pack.rels[row["rel"]], row["attrs_json"]) if table == "edge" else validate_attrs(pack.node_types[row["type"]], row["attrs_json"])
        values = {"said": "; ".join(said) or "its fields do not fit its type"}
        return faults.say("attrs", table, row, **values)
    elif rule.endswith("word_small"):
        values = {"small": str(row["term"]).lower()}
    return faults.of_sqlite(getattr(exc, "sqlite_errorname", ""), rule, table, row, values)


def _core_rows(conn: sqlite3.Connection) -> dict[str, list[tuple[Any, ...]]]:
    out: dict[str, list[tuple[Any, ...]]] = {}
    for table in TABLE_ORDER:
        cols_t = every_column(table)
        rows = numbered(conn, table).values()
        out[table] = sorted((tuple(r.get(c) for c in cols_t) for r in rows), key=repr)
    return out


def _says_no_more(old: sqlite3.Connection, built: Path, stored: str) -> bool:
    """`old` was made by 0.8.3, which named no layout: True where nothing was written into it since its build and `built` holds its
    texts, so no copy of it is needed. Its hash is counted as that version counted it. sqlite3.Error where it cannot be counted."""
    rows = {table: sorted(old.execute(f"SELECT {', '.join(every_column(table))} FROM {table}"), key=repr) for table in TABLE_ORDER}
    if hashlib.sha256(repr(rows).encode("utf-8", "backslashreplace")).hexdigest() != stored:
        return False
    key, text = (every_column("chunk").index(column) for column in ("chunk_id", "text"))
    had = {row[key]: row[text] for row in rows["chunk"] if row[text] is not None}
    with closing(sqlite3.connect(str(built))) as new:
        for part in chunks_of(had):  # a passage that the files hold no more goes, as at every build
            found = ask(new, CHUNK.select(CHUNK.chunk_id, CHUNK.text).where(CHUNK.chunk_id.in_(part)))
            if any(said != had[passage] for passage, said in found):
                return False
    return True


def remove_unfinished(db_path: Path) -> None:
    """Removes the files of a build that did not come to its end. They hold text of the KB. The caller holds the lock of the SQL
    files, so no build is under way."""
    for stem in ("-new", "-tmp", ".new", ".tmp"):
        for left in db_path.parent.glob(f"{db_path.name}{stem}*"):
            left.unlink(missing_ok=True)


def content_hash(conn: sqlite3.Connection) -> str:
    return hashlib.sha256(repr(_core_rows(conn)).encode("utf-8", "backslashreplace")).hexdigest()


_LONGEST_VALUE = 10_000_000  # bytes of one value in a query that somebody else wrote
_READING = frozenset({sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE})


def _only_reading(action: int, first: str | None, *_: object) -> int:
    # FTS5 asks for data_version by itself; it tells nothing and changes nothing
    ok = action in _READING or (action == sqlite3.SQLITE_PRAGMA and first == "data_version")
    return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY


class SqliteStore(ByWords, ByName, Stored):
    name = "sqlite"

    def select_ids(self, sql: str, limit: int, seconds: float = 10.0) -> list[str]:
        """The first column of one SELECT that somebody else wrote, for at most `limit` rows.

        The file is opened for reading, everything but reading is refused (no ATTACH, no PRAGMA), and a query that
        runs too long or builds too large a value ends with an error. Raises `ValueError` with the reason.
        """
        end = time.monotonic() + seconds
        with closing(sqlite3.connect(f"{self.db_path.resolve().as_uri()}?mode=ro", uri=True)) as conn:
            conn.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, _LONGEST_VALUE)
            conn.set_authorizer(_only_reading)
            conn.set_progress_handler(lambda: time.monotonic() > end, 1000)
            try:
                return [str(row[0]) for row in conn.execute(sql).fetchmany(limit)]
            except (sqlite3.Error, sqlite3.Warning, IndexError, OverflowError, MemoryError, UnicodeError) as exc:
                raise ValueError("it ran too long" if time.monotonic() > end else str(exc)) from exc

    @staticmethod
    def _make_tables(db: Writing, pack: Pack) -> None:
        """All normalized tables (zero JSON columns), their rules and views, and what the pack allows."""
        from kagkit.adapters.store.built_tables import (
            BUILT,
            VOCAB_CHILDREN,
            VOCAB_EVIDENCE_FIELD,
            VOCAB_EVIDENCE_TYPE,
            VOCAB_NODE_FIELD,
            VOCAB_REL_END,
            VOCAB_REL_FIELD,
            VOCAB_REL_PAIR,
            VOCABULARIES,
        )
        from kagkit.adapters.store.models import STORED
        from kagkit.adapters.store.rows import add, make_tables
        from kagkit.adapters.store.subtypes import (
            detail_models,
            edge_subtype_models,
            edge_subtype_table,
            node_subtype_models,
            node_subtype_table,
        )

        node_models = node_subtype_models(pack)
        edge_models = edge_subtype_models(pack)
        lines: dict[str, list[tuple[Any, ...]]] = {
            "node_type": [
                (key, t.label_ko, t.original, node_subtype_table(key) if key in node_models else "")
                for key, t in sorted(pack.node_types.items())
            ],
            "rel": [
                (key, r.label_ko, edge_subtype_table(key) if key in edge_models else "")
                for key, r in sorted(pack.rels.items())
            ],
            "evidence_kind": [(key, e.adapter) for key, e in sorted(pack.evidence_kinds.items())],
            "concept_rel": [(key,) for key in sorted(pack.all_concept_rels())],
            "confidence": [(v,) for v in CONFIDENCE_VALUES], "origin": [(v,) for v in ORIGIN_VALUES], "verdict": [(v,) for v in VERDICT_VALUES],
        }
        node_fields = [
            (tkey, fname, col_name, fspec.field_type, 1 if fspec.required else 0)
            for tkey, (_, ordered) in sorted(node_models.items())
            for fname, col_name, fspec in ordered
        ]
        rel_ends = [
            (rkey, side, nt)
            for rkey, r in sorted(pack.rels.items())
            for side, allowed in (("src", r.src), ("dst", r.dst))
            for nt in sorted(set(allowed))
        ]
        rel_fields = [
            (rkey, fname, col_name, fspec.field_type, 1 if fspec.required else 0)
            for rkey, (_, ordered) in sorted(edge_models.items())
            for fname, col_name, fspec in ordered
        ]
        ev_fields = [
            (ekey, fname, ftype.rstrip("?"), 0 if ftype.endswith("?") else 1)
            for ekey, e in sorted(pack.evidence_kinds.items())
            for fname, ftype in sorted(e.locator_schema.items())
        ]
        sub_models = [
            *(m for m, _ in node_models.values()),
            *(m for m, _ in edge_models.values()),
        ]
        pairs = {model: held for model, held in ((VOCAB_EVIDENCE_TYPE, supported_types(pack)), (VOCAB_REL_PAIR, joined_types(pack))) if held}
        make_tables(db, (*VOCABULARIES.values(), *VOCAB_CHILDREN, *pairs, *STORED, *detail_models(), *sub_models, *BUILT))
        for statement in rules_and_views(pack):
            db.execute_sql(statement)
        for model, held in ({VOCABULARIES[name]: held for name, held in lines.items()} | pairs).items():
            add(db, model, held)
        add(db, VOCAB_NODE_FIELD, node_fields)
        add(db, VOCAB_REL_END, rel_ends)
        add(db, VOCAB_REL_FIELD, rel_fields)
        add(db, VOCAB_EVIDENCE_FIELD, ev_fields)

    @staticmethod
    def _insert_rows(db: Writing, table: str, rows: list[dict[str, Any]], numbers: dict[str, dict[Any, int]], uids: Mapping[Any, int], pack: Pack | None = None) -> list[Refused]:
        """`numbers`: kind of row -> its name -> its number, of all rows that go in."""
        import peewee as pw

        from kagkit.adapters.store.models import MODELS
        from kagkit.adapters.store.rows import add, batch
        from kagkit.adapters.store.subtypes import write_details

        cols_t, model = stored_columns(table), MODELS[table]
        refers = REFERENCES.get(table, {})
        own = [uids[key_of(table, row)] for row in rows]

        def held(row: dict[str, Any], col: str) -> Any:
            if col not in refers or row[col] is None:
                return row.get(col) if col in OPTIONAL_COLUMNS.get(table, ()) else row[col]
            return numbers.get(refers[col][0], {}).get(row[col], 0)  # no row has the number 0: the foreign key refuses it

        given = [(uid, row, (uid, *(held(row, c) for c in cols_t))) for row, uid in zip(rows, own)]
        refused: list[Refused] = []
        ok_uid_rows: list[tuple[int, dict[str, Any]]] = []
        for some in pw.chunked(given, batch(db, 1 + len(cols_t))):
            try:
                add(db, model, [line for _, _, line in some])
                ok_uid_rows.extend((uid, row) for uid, row, _ in some)
            except _REFUSES:  # SQLite took back the whole statement: once more, one by one, to know every row that is refused
                for uid, row, line in some:
                    try:
                        add(db, model, [line])
                        ok_uid_rows.append((uid, row))
                    except _REFUSES as exc:
                        refused.append((table, row, exc))
        if pack is not None and ok_uid_rows and table in ("source", "node", "edge", "evidence", "chunk"):
            refused.extend(write_details(db, table, ok_uid_rows, pack))
        return refused

    def _insert_unchecked(self, db: Writing, table: str, rows: list[dict[str, Any]], numbers: dict[str, dict[Any, int]], uids: Mapping[Any, int], pack: Pack | None = None) -> None:
        """Refused rows stand in for themselves, so that the rows that refer to them are checked too. Their fault is known: nobody keeps this database."""
        conn = db.connection()
        for trigger in things(conn, "trigger", SCHEMA.name.startswith("trg_node_") | SCHEMA.name.startswith("trg_edge_")):
            if "_type_" in trigger:
                conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("PRAGMA ignore_check_constraints = ON")
        self._insert_rows(db, table, rows, numbers, uids, pack)
        conn.execute("PRAGMA ignore_check_constraints = OFF")

    @staticmethod
    def _faults(
        conn: sqlite3.Connection, rows: Rows, pack: Pack, refused: list[Refused], uids: Mapping[Any, int], numbers: Mapping[str, Mapping[Any, int]],
    ) -> list[tuple[Any, str]]:
        """The key and a sentence for every row that SQLite refused and for every reference to nothing. What only follows from another fault is left out."""
        from kagkit.adapters.store.models import MODELS

        found: list[tuple[Any, str]] = []
        for table, row, exc in refused:
            # What is not there is told first: the store holds 0 for each such name, and two such rows would read as one row twice.
            gone = [column for column, (kind, _) in REFERENCES.get(table, {}).items() if row[column] is not None and row[column] not in numbers[kind]]
            said = [faults.nothing_there(table, row, column) for column in gone] if gone else [_why(exc, table, row, pack, rows)]
            found.extend((key_of(table, row), one) for one in said)
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if not broken:
            return found
        by_uid = {uids[key_of(t, row)]: (t, row) for t in TABLE_ORDER for row in rows.table(t)}
        for stored, uid, _, number in broken:
            table, row = by_uid[uid]
            model: Any = MODELS[table]
            column = next(k[3] for k in conn.execute(f"PRAGMA foreign_key_list({stored})") if k[0] == number)
            named = {held: name for name, (_, held) in REFERENCES.get(table, {}).items()}.get(column)
            if named is None:
                found.append((key_of(table, row), faults.unknown_word(table, row, column, _allowed(pack, table, column))))
            elif ask(conn, model.select(getattr(model, column)).where(model.uid == uid)).fetchone()[0] == 0:
                found.append((key_of(table, row), faults.nothing_there(table, row, named)))
        # SQLite names them in an order that depends on how the database was made, and only the first ones are shown.
        return sorted(found, key=lambda one: (TABLE_ORDER.index(one[0][0]), repr(one[0][1])))

    def _copy_aside(self, label: str) -> Path:
        target = self.db_path.with_name(f"{self.db_path.name}-{label}-{time.time_ns()}")
        try:
            source = sqlite3.connect(str(self.db_path))
            copy = sqlite3.connect(str(target))
            try:
                source.backup(copy)
            finally:
                copy.close()
                source.close()
        except sqlite3.Error:  # not a readable database: keep its bytes
            target.write_bytes(self.db_path.read_bytes())
        return target

    def older_texts(self, ids: Collection[str], is_right: Callable[[str, str], bool]) -> dict[str, str]:
        """`KnowledgeStore.older_texts`: from this database before a build replaces it, then from the copies that builds set aside,
        newest first. Passages are asked for by their id, only for what is still left, and a file that cannot be read gives nothing."""
        found: dict[str, str] = {}
        left = set(ids)
        beside = self.db_path.parent
        copies = [path for label in ("legacy", "recovery") for path in sorted(beside.glob(f"{self.db_path.name}-{label}-*"), reverse=True)]
        for path in (self.db_path, *copies):
            if not left:
                break
            if is_link(path) or not path.is_file():
                continue
            try:
                with closing(sqlite3.connect(str(path))) as conn:  # no `file:` address: SQLite takes none for a network folder
                    conn.execute("PRAGMA query_only = ON")
                    for part in chunks_of(sorted(left)):
                        for key, text in ask(conn, CHUNK.select(CHUNK.chunk_id, CHUNK.text).where(CHUNK.chunk_id.in_(part))):
                            if key in left and isinstance(text, str) and is_right(key, text):
                                found[key] = text
                                left.discard(key)
            except (sqlite3.Error, ValueError):  # no database, one without passages, or one that holds what is no text
                continue
        return found

    def _guard_existing(self, built: Path, discard: bool) -> str | None:
        """Never lose rows that were written to the database behind the dumps' back.

        The check is against the hash stored at build time, not against the new dumps:
        deletions and git pulls legitimately make those differ.
        """
        if not self.db_path.is_file():
            return None
        current = ""
        old_rows: dict[str, list[tuple[Any, ...]]] = {}
        try:
            conn = sqlite3.connect(str(self.db_path))
            try:
                stored, layout = told(conn, "content_hash", "layout_version")
                if layout != STORE_LAYOUT_VERSION:
                    if layout is None and stored and _says_no_more(conn, built, stored):
                        return None
                    stored = None
                current = content_hash(conn) if stored else ""
                old_rows = _core_rows(conn) if stored and stored != current else {}
            finally:
                conn.close()
        except sqlite3.Error:
            stored = None
        if stored is None:
            backup = self._copy_aside("legacy")
            return (
                f"the database was made by another version, so rows that stand in it alone cannot be told; copied to {backup} and rebuilt. "
                "When nothing is missing, delete that copy: text that was removed from the wiki can still be read in it")
        if stored == current or discard:
            return None
        backup = self._copy_aside("recovery")
        new = sqlite3.connect(str(built))
        try:
            new_rows = _core_rows(new)
        finally:
            new.close()
        built_rows = {table: set(new_rows[table]) for table in TABLE_ORDER}
        missing = [
            f"{table}{list(row[: len(TABLE_SPECS[table][1])])}"
            for table in TABLE_ORDER
            for row in old_rows[table]
            if row not in built_rows[table]
        ]
        listed = ", ".join(missing[:10]) or "none (rows were deleted from the database)"
        raise StoreDivergedError(
            f"the database was changed after it was built; not replacing it. Copy kept at {backup}. "
            f"Rows not in the SQL dumps ({len(missing)}): {listed}. "
            "Record them again, or run build.py --discard-db-changes."
        )

    def rebuild(
        self, rows: Rows, pack: Pack, fingerprint: str, discard: bool = False, times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> str | None:
        rows = without_links(rows)  # who reads this file sees the wiki itself
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        remove_unfinished(self.db_path)
        tmp_path = self.db_path.with_name(f"{self.db_path.name}-tmp")  # git leaves out `kb.db-*`
        from kagkit.adapters.store.rows import Writing

        try:
            with closing(sqlite3.connect(tmp_path, isolation_level=None)) as conn:
                conn.execute("PRAGMA foreign_keys = ON")
                conn.execute("PRAGMA temp_store = MEMORY")  # an insert that fills `item` too keeps a journal for each statement: not in a file
                db = Writing(conn)
                with db.atomic():
                    self.fill(db, rows, pack, fingerprint, times, groups, refuted, uids, dates)
            warning = self._guard_existing(tmp_path, discard)
            tmp_path.replace(self.db_path)
        finally:
            tmp_path.unlink(missing_ok=True)
        return warning

    def put_rows(self, db: Writing, rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> dict[str, dict[Any, int]]:
        """Makes all tables and puts in the rows alone. RowsRefused tells every fault. Returns the numbers by name."""
        self._make_tables(db, pack)
        return self._put_into(db, rows, pack, uids)

    def _put_into(self, db: Writing, rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> dict[str, dict[Any, int]]:
        """`put_rows` for tables that are there and empty."""
        conn = db.connection()
        conn.execute("PRAGMA defer_foreign_keys = ON")  # holds for the open transaction: a row may stand before the one it refers to
        every = numbers_for(rows, uids)
        numbers = numbers_by_name(rows, every)
        refused: list[Refused] = []
        for table in TABLE_ORDER:
            if bad := self._insert_rows(db, table, rows.table(table), numbers, every, pack):
                refused += bad
                if table in NAMED:
                    self._insert_unchecked(db, table, [row for _, row, _ in bad], numbers, every, pack)
        if found := self._faults(conn, rows, pack, refused, every, numbers):
            raise faults.RowsRefused([said for _, said in found], [key for key, _ in found])
        return numbers

    def fill(
        self, db: Writing, rows: Rows, pack: Pack, fingerprint: str, times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> None:
        """Makes all tables in an empty database and fills them; who calls commits."""
        from kagkit.adapters.store import built_tables as built
        from kagkit.adapters.store.models import MODELS
        from kagkit.adapters.store.rows import add, note

        numbers = self.put_rows(db, rows, pack, uids or {})
        nodes, chunks = rows.table("node"), [c for c in rows.table("chunk") if says_something(c["text"])]  # an older version stored rules (`---`) as pieces
        if dates is not None:
            add(db, MODELS["row_time"], (
                (uid, line[0], line[1], int(line[2])) for key, line in dates.rows.items()
                if line is not None and (uid := numbers["item"].get(key)) is not None))
            note(db, {"times_since": json.dumps(dates.since)})

        # Derived tables
        own_words, said = row_words(rows, reviewed=True), row_words(rows, reviewed=False)
        searchable = list(enumerate((n for n in nodes if is_searchable(n, pack)), 1))
        add(db, built.NODE_FTS_KEY, ((doc, n["id"]) for doc, n in searchable))
        add(db, built.NODE_FTS, ((doc, *map(index_text, (node_id_tokens(n["id"]), n["label"], n["summary"], own_words.get(n["id"], "")))) for doc, n in searchable))
        add(db, built.SAID_FTS, ((doc, index_text(words)) for doc, n in searchable if (words := said.get(n["id"]))))
        documents: dict[str, int] = {}
        add(db, built.CHUNK_FTS_KEY, (
            (doc, c["chunk_id"], documents.setdefault(document_of(c["locator_json"]), len(documents) + 1)) for doc, c in enumerate(chunks, 1)))
        add(db, built.CHUNK_FTS, ((doc, index_text(chunk_title(c)), index_text(c["text"])) for doc, c in enumerate(chunks, 1)))
        add(db, built.DOCUMENT, ((no, path) for path, no in documents.items()))
        add(db, built.DOCUMENT_LETTERS, sorted((piece, no) for path, no in documents.items() for piece in {*path.lower()} | letters_of(path.lower())))
        add(db, built.TERM_RULE, ((r["term"], r["node_id"], r["rule_kind"]) for r in derive_term_rules(rows, pack)))
        add(db, built.CHUNK_NODE_RULE, ((r["chunk_id"], r["node_id"], r["matched_literal"]) for r in derive_chunk_node_rules(rows, pack)))
        add(db, built.NODE_NAME, sorted({(name, n["id"]) for n in nodes for name in keys_of_row(n["id"], n["label"])}))
        names = sorted(names_of_concepts(rows))
        add(db, built.CONCEPT_NAME, names)
        pairs_of = {word: pairs for word in sorted(known_words(rows)) if (pairs := shared_pairs(word))}
        add(db, built.KNOWN_WORD, ((no, w, len(p)) for no, (w, p) in enumerate(pairs_of.items(), 1)))
        add(db, built.WORD_PAIR, sorted((pair, no) for no, p in enumerate(pairs_of.values(), 1) for pair in p))
        add(db, built.NODE_ATTR, (
            (field, n["id"], held) for n in nodes if n["attrs_json"] not in ("", "{}")
            for field, held in json.loads(n["attrs_json"]).items() if isinstance(held, (str, int, float))))
        there = {n["id"] for n in nodes}
        add(db, built.NODE_ATTR, ((field, nid, at) for field, held in (times or {}).items() for nid, at in held.items() if nid in there))
        add(db, built.NODE_SOURCE, sorted(
            {(e["source"], e["row_key"].removeprefix("node:")) for e in rows.table("evidence") if e["row_key"].startswith("node:")}))
        add(db, built.NODE_REVIEW, node_verdicts(rows))
        self._insert_groups(db, rows, pack, groups or {}, refuted)
        note(db, {
            "node_fts_lines": str(len(searchable)), "chunk_fts_lines": str(len(chunks)), "longest_name": str(max((len(n) for n, _ in names), default=0)),
            "fingerprint": fingerprint, "pack": f"{pack.name}@{pack.version}", "layout_version": STORE_LAYOUT_VERSION,
            "content_hash": content_hash(db.connection())})

    @staticmethod
    def _insert_groups(db: Writing, rows: Rows, pack: Pack, groups: Mapping[str, Collection[str]], refuted: Collection[str]) -> None:
        if not groups:
            return
        from kagkit.adapters.store import built_tables as built
        from kagkit.adapters.store.rows import add, note

        may = sorted((n for n in rows.table("node") if n["type"] in pack.rels[GROUPS].dst and f"node:{n['id']}" not in refuted), key=lambda n: str(n["id"]))
        held = [words_for_groups(n) for n in may]
        number = {n["id"]: no for no, n in enumerate(may, 1)}
        there = {g: sorted({number[m] for m in members if m in number}) for g, members in sorted(groups.items())}
        add(db, built.GROUP_ROW, ((no, n["id"], len(words)) for no, (n, words) in enumerate(zip(may, held), 1)))
        add(db, built.GROUP_WORD, sorted((w, no) for no, words in enumerate(held, 1) for w in words))
        add(db, built.GROUP_MEMBER, ((g, no) for g, members in there.items() for no in members))
        add(db, built.GROUP_SIZE, ((g, len(members)) for g, members in there.items() if members))
        note(db, {"group_rows": str(len(may)), "groups": str(sum(map(bool, there.values()))), "group_members": str(sum(map(len, there.values())))})

    def group_counts(self) -> tuple[int, int, int]:
        with self._read() as conn:
            known = dict(conn.execute("SELECT key, value FROM build_info WHERE key IN ('group_rows', 'groups', 'group_members')").fetchall())
        return int(known.get("group_rows", 0)), int(known.get("groups", 0)), int(known.get("group_members", 0))

    def rows_with_words(self, words: Collection[str]) -> dict[str, int]:
        from collections import Counter
        import peewee as pw
        from kagkit.adapters.store.built_tables import GROUP_WORD
        from kagkit.adapters.store.opened import ask_chunked

        gw: Any = GROUP_WORD
        counts: Counter[str] = Counter()
        with self._read() as conn:
            for word, cnt in ask_chunked(
                conn,
                sorted(set(words)),
                lambda chunk: gw.select(gw.word, pw.fn.COUNT(pw.SQL("*"))).where(gw.word.in_(chunk)).group_by(gw.word),
            ):
                counts[str(word)] += int(cnt)
        return dict(counts)

    def groups_with_words(self, words: Collection[str]) -> dict[str, tuple[int, dict[str, int]]]:
        import peewee as pw
        from kagkit.adapters.store.built_tables import GROUP_MEMBER, GROUP_SIZE, GROUP_WORD
        from kagkit.adapters.store.opened import ask_chunked

        gw: Any = GROUP_WORD
        gm: Any = GROUP_MEMBER
        gs: Any = GROUP_SIZE
        found: dict[str, tuple[int, dict[str, int]]] = {}
        with self._read() as conn:
            for word, group, members, size in ask_chunked(
                conn,
                sorted(set(words)),
                lambda chunk: (
                    gw.select(gw.word, gm.grp, pw.fn.COUNT(pw.SQL("*")), gs.members)
                    .join(gm, on=gm.no == gw.no)
                    .join(gs, on=gs.grp == gm.grp)
                    .where(gw.word.in_(chunk))
                    .group_by(gw.word, gm.grp)
                ),
            ):
                found.setdefault(str(group), (int(size), {}))[1][str(word)] = int(members)
        return found

    def members_of(self, groups: Collection[str], words: Collection[str]) -> dict[str, dict[str, tuple[int, frozenset[str]]]]:
        from kagkit.adapters.store.built_tables import GROUP_MEMBER, GROUP_ROW, GROUP_WORD
        from kagkit.adapters.store.opened import ask_chunked, chunk_limit, chunks_of

        gw: Any = GROUP_WORD
        gm: Any = GROUP_MEMBER
        gr: Any = GROUP_ROW
        found: dict[str, dict[str, tuple[int, frozenset[str]]]] = {g: {} for g in groups}
        word_set = set(words)
        with self._read() as conn:
            rows = ask_chunked(
                conn,
                sorted(set(groups)),
                lambda chunk: (
                    gm.select(gm.grp, gr.no, gr.id, gr.words)
                    .join(gr, on=gr.no == gm.no)
                    .where(gm.grp.in_(chunk))
                ),
            )
            matched_words: dict[int, set[str]] = {}
            if rows and word_set:
                nos = sorted({int(no) for _, no, _, _ in rows})
                half = max(1, chunk_limit(conn, 250, reserve=10) // 2)
                for word_chunk in chunks_of(sorted(word_set), half):
                    for no, word in ask_chunked(
                        conn,
                        nos,
                        lambda chunk: gw.select(gw.no, gw.word).where(gw.no.in_(chunk), gw.word.in_(word_chunk)),
                        size=half,
                    ):
                        matched_words.setdefault(int(no), set()).add(str(word))
            for group, no, member, size in rows:
                found[str(group)][str(member)] = int(size), frozenset(matched_words.get(int(no), ()))
        return found

class _Trial:
    """A database in memory with the tables of one pack and no row: every set of rows is put in and taken back."""

    def __init__(self, pack: Pack) -> None:
        from kagkit.adapters.store.rows import Writing

        self.pack, self._store = pack, SqliteStore(":memory:")
        self._conn = sqlite3.connect(":memory:", isolation_level=None)
        self._db = Writing(self._conn)
        with self._db.atomic():
            self._store._make_tables(self._db, pack)

    def refusal(self, rows: Rows, uids: Mapping[Any, int]) -> faults.RowsRefused | None:
        self._db.begin()
        try:
            self._store._put_into(self._db, rows, self.pack, uids)
        except faults.RowsRefused as exc:
            return exc
        finally:
            self._db.rollback()
            self._conn.execute("PRAGMA ignore_check_constraints = OFF")  # no transaction takes it back
        return None

    def close(self) -> None:
        self._conn.close()


class _LastTrial(threading.local):
    """Whoever writes many rows asks for one after the other, all by one pack: its tables are made for the first."""

    held: _Trial | None = None

    def of(self, pack: Pack) -> _Trial:
        if self.held is None or self.held.pack is not pack:
            if self.held is not None:
                self.held.close()
            self.held = None
            self.held = _Trial(pack)
        return self.held


_LAST = _LastTrial()


def refusal_of(rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> faults.RowsRefused | None:
    """What a database in memory, without its search tables, refuses of these rows."""
    return _LAST.of(pack).refusal(rows, uids)


def faults_of(rows: Rows, pack: Pack) -> list[str]:
    """Every rule that these rows break, in sentences."""
    found = refusal_of(rows, pack, {})
    return [] if found is None else list(found.every)


def validate_store_rows(pack: Pack, rows: Rows, uids: Mapping[Any, int]) -> list[str]:
    """Ensures `pack` schema builds on SQLite, then returns any pack-rule faults in `rows` without raising on them."""
    from contextlib import closing

    from kagkit.adapters.store.rows import Writing

    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.execute("PRAGMA foreign_keys = ON")
        SqliteStore._make_tables(Writing(conn), pack)
    found = refusal_of(rows, pack, uids)
    return [] if found is None else list(found.every)
