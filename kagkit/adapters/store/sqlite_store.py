"""SQLite derived KnowledgeStore adapter (STRICT, WITHOUT ROWID, FTS5)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
import unicodedata
from collections.abc import Callable, Collection, Iterator, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import replace
from pathlib import Path
from typing import Any

from kagkit.adapters.store.bigram import alone, index_text, letters_of, match_expr, side_by_side
from kagkit.domain import faults
from kagkit.domain.documents import DOCUMENT
from kagkit.domain.alignment import KOREAN_PARTICLES, OWN_WORDS, known_words, may_be_named, names_of_concepts, shared_pairs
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
from kagkit.domain.model import (
    CONFIDENCE_VALUES,
    ORIGIN_VALUES,
    TABLE_ORDER,
    TABLE_SPECS,
    VERDICT_VALUES,
    Rows,
    StoreDivergedError,
    StoreUnreadableError,
    row_pk_tuple,
)
from kagkit.domain.filters import Page, Where
from kagkit.domain.names import keys_of_row
from kagkit.domain.pack_schema import Pack
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes
from kagkit.domain.row_hash import KEY_SEP, node_verdicts, parse_row_key
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import NAMED, REFERENCES, numbers_by_name, numbers_for
from kagkit.domain.validator import generate_sqlite_ddl, faults_without_sqlite, validate_attrs


TITLE_WEIGHT = 3.0  # a word in a chunk's title counts this many times one in its body


_REFUSES = (sqlite3.IntegrityError, OverflowError, UnicodeEncodeError)  # a rule; a number or a character that no column can hold
Refused = tuple[str, dict[str, Any], Exception]  # table, row, what SQLite said


def _allowed(pack: Pack, table: str, column: str) -> list[str]:
    if column == "rel":
        return sorted(pack.all_concept_rels() if table == "concept_rel" else pack.rels)
    return sorted({"type": pack.node_types, "kind": pack.evidence_kinds, "origin": ORIGIN_VALUES, "confidence": CONFIDENCE_VALUES, "verdict": VERDICT_VALUES}[column])


def _names_of(aside: list[tuple[str, dict[str, Any], str]]) -> set[tuple[str, str]]:
    """What other rows call these rows: the kind of thing and its name."""
    found = {(table, str(row[NAMED[table]])) for table, row, _ in aside if table in NAMED}
    return found | {("item", f"{table}:{KEY_SEP.join(map(str, row_pk_tuple(table, row)))}") for table, row, _ in aside}


def _why(exc: Exception, table: str, row: dict[str, Any], pack: Pack, rows: Rows) -> str:
    """The sentence for a refused row, with the values that its rule names."""
    values: dict[str, Any] = {}
    rule = str(exc)
    if rule in ("start_type", "end_type", "pair_type"):
        start, end = (str((rows.get("node", (row[c],)) or {}).get("type")) for c in ("src", "dst"))
        spec = pack.rels[row["rel"]]
        values = {"rel": row["rel"], "start": start, "end": end, "allowed": ", ".join(sorted(spec.src if rule == "start_type" else spec.dst))}
    elif rule == "evidence_kind":
        values = {"kind": row["kind"], "type": (rows.get("node", tuple(parse_row_key(row["row_key"])[1])) or {}).get("type")}
    elif rule == "attrs":
        values = {"said": "; ".join(validate_attrs(pack.node_types[row["type"]], row["attrs_json"])) or "its fields do not fit its type"}
    elif rule.endswith("word_small"):
        values = {"small": str(row["term"]).lower()}
    return faults.of_sqlite(getattr(exc, "sqlite_errorname", ""), rule, table, row, values)


def _core_rows(conn: sqlite3.Connection) -> dict[str, list[tuple[Any, ...]]]:
    tables: dict[str, list[tuple[Any, ...]]] = {}
    for table in TABLE_ORDER:
        cols, _ = TABLE_SPECS[table]
        col_sql = ", ".join(f'"{c}"' for c in cols)
        tables[table] = sorted((tuple(r) for r in conn.execute(f'SELECT {col_sql} FROM "{table}"')), key=repr)
    return tables


def remove_unfinished(db_path: Path) -> None:
    """Removes the files of a build that did not come to its end. They hold text of the KB. The caller holds the lock of the SQL
    files, so no build is under way."""
    for stem in ("-new", "-tmp", ".new", ".tmp"):
        for left in db_path.parent.glob(f"{db_path.name}{stem}*"):
            left.unlink(missing_ok=True)


def content_hash(conn: sqlite3.Connection) -> str:
    return hashlib.sha256(repr(_core_rows(conn)).encode("utf-8", "backslashreplace")).hexdigest()


_SQL_OPS = {op: op for op in ("=", "!=", "<", "<=", ">", ">=")}


_UNKNOWN = "(n.type IN (??) AND n.id NOT IN (SELECT node_id FROM node_attr WHERE field = ?))"


def _order_sql(page: Page, start: tuple[Any, str] | None) -> tuple[str, str, list[Any]]:
    """(a condition that leaves what comes after `start`, the order, the values); `v` is the value to sort by."""
    order = f"ORDER BY v.val IS NULL, v.val {'DESC' if page.desc else 'ASC'}, n.id "
    if start is None:
        return "", order, []
    if start[0] is None:
        return "AND v.val IS NULL AND n.id > ? ", order, [start[1]]
    return f"AND (v.val {'<' if page.desc else '>'} ? OR (v.val = ? AND n.id > ?) OR v.val IS NULL) ", order, [start[0], start[0], start[1]]


def _where_sql(where: Where) -> tuple[str, list[Any]]:
    """` AND ...` on `node n`. Only our own names enter the statement, every value is bound."""
    parts: list[str] = []
    given: list[Any] = []

    def part(sql: str, values: Collection[Any]) -> None:
        parts.append(f"AND {sql.replace('??', ', '.join('?' for _ in values))} ")
        given.extend(values)

    if where.types:
        part("n.type IN (??)", where.types)
    if where.confidences:
        part("n.confidence IN (??)", where.confidences)
    if where.sources:
        part("n.id IN (SELECT node_id FROM node_source WHERE source IN (??))", where.sources)
    if where.reviewed:
        asked = [*where.reviewed, *(["person"] if "pass" in where.reviewed else [])]
        none = " OR n.id NOT IN (SELECT node_id FROM node_review)" if "no" in where.reviewed else ""
        part(f"(n.id IN (SELECT node_id FROM node_review WHERE verdict IN (??)){none})", asked)
    for ids in where.ids:
        part("n.id IN (SELECT value FROM json_each(?))", [json.dumps(sorted(ids), ensure_ascii=False)])
    for c in where.conditions:
        test = {"in": "val IN (" + ", ".join("?" for _ in c.values) + ")", "~": "holds_text(val, ?)", "within": "val BETWEEN ? AND ?"}.get(c.op) or f"val {_SQL_OPS[c.op]} ?"
        one, values = f"n.id IN (SELECT node_id FROM node_attr WHERE field = ? AND {test})", [c.field, *c.values]
        if where.include_unknown:
            one, values = f"({one} OR {_UNKNOWN.replace('??', ', '.join('?' for _ in c.types))})", [*values, *c.types, c.field]
        parts.append(f"AND {one} ")
        given.extend(values)
    return "".join(parts), given


FIRST_PARTS = 20  # of a joined name go into a search; more make its expression too deep


_LONGEST_VALUE = 10_000_000  # bytes of one value in a query that somebody else wrote
_READING = frozenset({sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE})


def _only_reading(action: int, first: str | None, *_: object) -> int:
    # FTS5 asks for data_version by itself; it tells nothing and changes nothing
    ok = action in _READING or (action == sqlite3.SQLITE_PRAGMA and first == "data_version")
    return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY


class SqliteStore:
    name = "sqlite"

    def __init__(self, db_path: str) -> None:
        self.db_path = Path(db_path)
        self._shared: sqlite3.Connection | None = None

    @contextmanager
    def reading(self) -> Iterator[None]:
        """Every read in this block uses one connection, and so sees one state of the file."""
        if self._shared is not None or not self.db_path.is_file():
            yield
            return
        with closing(self._connect()) as conn:
            self._shared = conn
            try:
                yield
            finally:
                self._shared = None

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        with closing(self._connect()) as conn:
            yield conn

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.create_function("holds_text", 2, lambda held, part: str(part).lower() in str(held).lower(), deterministic=True)
        return conn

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

    def _populate_vocab(self, conn: sqlite3.Connection, pack: Pack) -> None:
        for tkey, tspec in sorted(pack.node_types.items()):
            fields_map = {
                fn: {"type": fs.field_type, "required": fs.required}
                for fn, fs in sorted(tspec.fields.items())
            }
            conn.execute(
                "INSERT INTO vocab_node_type (key, label_ko, fields_json, original) VALUES (?, ?, ?, ?)",
                (tkey, tspec.label_ko, json.dumps(fields_map, ensure_ascii=False, sort_keys=True), tspec.original),
            )
        for rkey, rspec in sorted(pack.rels.items()):
            conn.execute(
                "INSERT INTO vocab_rel (key, label_ko, src_types_json, dst_types_json) VALUES (?, ?, ?, ?)",
                (
                    rkey,
                    rspec.label_ko,
                    json.dumps(list(rspec.src), ensure_ascii=False),
                    json.dumps(list(rspec.dst), ensure_ascii=False),
                ),
            )
        for ck in sorted(pack.all_concept_rels()):
            conn.execute("INSERT INTO vocab_concept_rel (key) VALUES (?)", (ck,))
        for ek, es in sorted(pack.evidence_kinds.items()):
            conn.execute(
                "INSERT INTO vocab_evidence_kind (key, adapter, locator_schema_json) VALUES (?, ?, ?)",
                (ek, es.adapter, json.dumps(es.locator_schema, ensure_ascii=False, sort_keys=True)),
            )
        for v in CONFIDENCE_VALUES:
            conn.execute("INSERT INTO vocab_confidence (key) VALUES (?)", (v,))
        for v in ORIGIN_VALUES:
            conn.execute("INSERT INTO vocab_origin (key) VALUES (?)", (v,))
        for v in VERDICT_VALUES:
            conn.execute("INSERT INTO vocab_verdict (key) VALUES (?)", (v,))

    @staticmethod
    def _insert_rows(conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]], numbers: dict[str, dict[Any, int]], uids: Mapping[Any, int]) -> list[Refused]:
        """`numbers`: kind of row -> its name -> its number, of all rows that go in."""
        cols, _ = TABLE_SPECS[table]
        refers = REFERENCES.get(table, {})
        own = [uids[key_of(table, row)] for row in rows]

        def held(row: dict[str, Any], col: str) -> Any:
            if col not in refers or row[col] is None:
                return row[col]
            return numbers.get(refers[col][0], {}).get(row[col], 0)  # no row has the number 0: the foreign key refuses it

        columns = ", ".join(refers[c][1] if c in refers else c for c in cols)
        sql = f'INSERT INTO {table}{"_row" if refers else ""} (uid, {columns}) VALUES (?{", ?" * len(cols)})'
        given = [(uid, *(held(row, c) for c in cols)) for row, uid in zip(rows, own)]
        refused: list[Refused] = []
        conn.execute("SAVEPOINT rows")
        try:
            conn.executemany(sql, given)
        except _REFUSES:  # once more, one by one, to know every row that is refused
            conn.execute("ROLLBACK TO rows")
            for row, values in zip(rows, given):
                try:
                    conn.execute(sql, values)
                except _REFUSES as exc:
                    refused.append((table, row, exc))
        conn.execute("RELEASE rows")
        return refused

    def _insert_unchecked(self, conn: sqlite3.Connection, table: str, rows: list[dict[str, Any]], numbers: dict[str, dict[Any, int]], uids: Mapping[Any, int]) -> None:
        """Refused rows stand in for themselves, so that the rows that refer to them are checked too. Their fault is known: nobody keeps this database."""
        for (trigger,) in conn.execute("SELECT name FROM sqlite_schema WHERE type = 'trigger' AND name GLOB 'trg_node_attrs_*'").fetchall():
            conn.execute(f'DROP TRIGGER "{trigger}"')
        conn.execute("PRAGMA ignore_check_constraints = ON")
        self._insert_rows(conn, table, rows, numbers, uids)
        conn.execute("PRAGMA ignore_check_constraints = OFF")

    @staticmethod
    def _faults(
        conn: sqlite3.Connection, rows: Rows, pack: Pack, refused: list[Refused], uids: Mapping[Any, int], numbers: Mapping[str, Mapping[Any, int]],
        told: Collection[tuple[str, str]] = (),
    ) -> list[str]:
        """A sentence for every row that SQLite refused and for every reference to nothing. What only follows from another fault is left out,
        such as a reference to a row of `told` (kind, name)."""
        found = []
        for table, row, exc in refused:
            # What is not there is told first: the store holds 0 for each such name, and two such rows would read as one row twice.
            gone = [(kind, column) for column, (kind, _) in REFERENCES.get(table, {}).items() if row[column] is not None and row[column] not in numbers[kind]]
            found.extend([faults.nothing_there(table, row, column) for kind, column in gone if (kind, row[column]) not in told]
                         if gone else [_why(exc, table, row, pack, rows)])
        broken = conn.execute("PRAGMA foreign_key_check").fetchall()
        if not broken:
            return found
        by_uid = {uids[key_of(t, row)]: (t, row) for t in TABLE_ORDER for row in rows.table(t)}
        for stored, uid, _, number in broken:
            table, row = by_uid[uid]
            column = next(k[3] for k in conn.execute(f"PRAGMA foreign_key_list({stored})") if k[0] == number)
            named = {held: name for name, (_, held) in REFERENCES.get(table, {}).items()}.get(column)
            if named is None:
                found.append(faults.unknown_word(table, row, column, _allowed(pack, table, column)))
            elif (REFERENCES[table][named][0], row[named]) not in told and conn.execute(
                    f"SELECT {column} FROM {stored} WHERE uid = ?", (uid,)).fetchone()[0] == 0:
                found.append(faults.nothing_there(table, row, named))
        return found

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

    def _guard_existing(self, built: Path, discard: bool) -> str | None:
        """Never lose rows that were written to the database behind the dumps' back.

        The check is against the hash stored at build time, not against the new dumps:
        deletions and git pulls legitimately make those differ.
        """
        if not self.db_path.is_file():
            return None
        try:
            conn = sqlite3.connect(str(self.db_path))
            try:
                stored = conn.execute("SELECT value FROM build_info WHERE key = 'content_hash'").fetchone()
                current = content_hash(conn) if stored else ""
                old_rows = _core_rows(conn) if stored and stored[0] != current else {}
            finally:
                conn.close()
        except sqlite3.Error:
            stored = None
        if stored is None:
            backup = self._copy_aside("legacy")
            return (
                f"the database was made by another version, so rows that stand in it alone cannot be told; copied to {backup} and rebuilt. "
                "When nothing is missing, delete that copy: text that was removed from the wiki can still be read in it")
        if stored[0] == current or discard:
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
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        remove_unfinished(self.db_path)
        tmp_path = self.db_path.with_name(f"{self.db_path.name}-tmp")  # git leaves out `kb.db-*`
        conn = sqlite3.connect(str(tmp_path))
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA temp_store = MEMORY")  # an insert that fills `item` too keeps a journal for each statement: not in a file
            self.fill(conn, rows, pack, fingerprint, times, groups, refuted, uids, dates)
            conn.commit()
        except Exception:
            conn.close()
            if tmp_path.exists() or tmp_path.is_symlink():
                tmp_path.unlink()
            raise
        conn.close()
        try:
            warning = self._guard_existing(tmp_path, discard)
            tmp_path.replace(self.db_path)
        finally:
            tmp_path.unlink(missing_ok=True)
        return warning

    def put_rows(self, conn: sqlite3.Connection, rows: Rows, pack: Pack, uids: Mapping[Any, int]) -> dict[str, dict[Any, int]]:
        """Makes all tables and puts in the rows alone. RowsRefused tells every fault. Returns the numbers by name."""
        for stmt in generate_sqlite_ddl(pack):
            conn.execute(stmt)
        self._populate_vocab(conn, pack)

        aside = faults_without_sqlite(rows)
        if aside:
            rows = rows.copy_without((table, row) for table, row, _ in aside)
        conn.execute("PRAGMA defer_foreign_keys = ON")  # holds for the open transaction: a row may stand before the one it refers to
        every = numbers_for(rows, uids)
        numbers = numbers_by_name(rows, every)
        refused: list[Refused] = []
        for table in TABLE_ORDER:
            if bad := self._insert_rows(conn, table, rows.table(table), numbers, every):
                refused += bad
                if table in NAMED:
                    self._insert_unchecked(conn, table, [row for _, row, _ in bad], numbers, every)
        if found := [said for _, _, said in aside] + self._faults(conn, rows, pack, refused, every, numbers, _names_of(aside)):
            raise faults.RowsRefused(found)
        return numbers

    def fill(
        self, conn: sqlite3.Connection, rows: Rows, pack: Pack, fingerprint: str, times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> None:
        """Makes all tables in an empty database and fills them; who calls commits."""
        numbers = self.put_rows(conn, rows, pack, uids or {})
        if dates is not None:
            conn.executemany("INSERT INTO row_time (uid, created_at, updated_at, elsewhere) VALUES (?, ?, ?, ?)", (
                (uid, created, updated, int(elsewhere)) for key, (created, updated, elsewhere) in dates.rows.items()
                if (uid := numbers["item"].get(key)) is not None))
            conn.execute("INSERT INTO build_info (key, value) VALUES ('times_since', ?)", (json.dumps(dates.since),))

        # Derived tables
        own_words, said = row_words(rows, reviewed=True), row_words(rows, reviewed=False)
        searchable = [n for n in rows.table("node") if is_searchable(n, pack)]
        for docid, node in enumerate(searchable, start=1):
            conn.execute("INSERT INTO node_fts_key (docid, id) VALUES (?, ?)", (docid, node["id"]))
            conn.execute(
                "INSERT INTO node_fts (rowid, id_tokens, label, summary, words) VALUES (?, ?, ?, ?, ?)",
                (docid, *map(index_text, (node_id_tokens(node["id"]), node["label"], node["summary"], own_words.get(node["id"], "")))),
            )
            if words := said.get(node["id"]):
                conn.execute("INSERT INTO said_fts (rowid, words) VALUES (?, ?)", (docid, index_text(words)))
        # A KB that was ingested by an older version still holds rules (`---`) as pieces.
        documents: dict[str, int] = {}
        for docid, chunk in enumerate((c for c in rows.table("chunk") if says_something(c["text"])), start=1):
            document = documents.setdefault(document_of(chunk["locator_json"]), len(documents) + 1)
            conn.execute("INSERT INTO chunk_fts_key (docid, chunk_id, document) VALUES (?, ?, ?)", (docid, chunk["chunk_id"], document))
            conn.execute(
                "INSERT INTO chunk_fts (rowid, title, body) VALUES (?, ?, ?)",
                (docid, index_text(chunk_title(chunk)), index_text(chunk["text"])),
            )
        conn.executemany("INSERT INTO document (no, path) VALUES (?, ?)", ((no, path) for path, no in documents.items()))
        conn.executemany("INSERT INTO document_letters (letters, document) VALUES (?, ?)", sorted(
            (piece, no) for path, no in documents.items() for piece in {*path.lower()} | letters_of(path.lower())))
        conn.executemany("INSERT INTO build_info (key, value) VALUES (?, ?)", (
            ("node_fts_lines", str(len(searchable))), ("chunk_fts_lines", str(sum(says_something(c["text"]) for c in rows.table("chunk"))))))
        for tr in derive_term_rules(rows, pack):
            conn.execute(
                "INSERT INTO term_rule (term, node_id, rule_kind) VALUES (?, ?, ?)",
                (tr["term"], tr["node_id"], tr["rule_kind"]),
            )
        for cnr in derive_chunk_node_rules(rows, pack):
            conn.execute(
                "INSERT INTO chunk_node_rule (chunk_id, node_id, matched_literal) VALUES (?, ?, ?)",
                (cnr["chunk_id"], cnr["node_id"], cnr["matched_literal"]),
            )

        conn.executemany("INSERT INTO node_name (name, node_id) VALUES (?, ?)", sorted(
            {(name, n["id"]) for n in rows.table("node") for name in keys_of_row(n["id"], n["label"])}))
        names = sorted(names_of_concepts(rows))
        conn.executemany("INSERT INTO concept_name (name, concept) VALUES (?, ?)", names)
        conn.execute("INSERT INTO build_info (key, value) VALUES ('longest_name', ?)", (str(max((len(n) for n, _ in names), default=0)),))
        pairs_of = {word: pairs for word in sorted(known_words(rows)) if (pairs := shared_pairs(word))}
        conn.executemany("INSERT INTO known_word (no, word, pairs) VALUES (?, ?, ?)", ((no, w, len(p)) for no, (w, p) in enumerate(pairs_of.items(), 1)))
        conn.executemany("INSERT INTO word_pair (pair, no) VALUES (?, ?)", sorted((pair, no) for no, p in enumerate(pairs_of.values(), 1) for pair in p))
        conn.executemany("INSERT INTO node_attr (field, node_id, val) VALUES (?, ?, ?)", (
            (field, n["id"], held) for n in rows.table("node") if n["attrs_json"] not in ("", "{}")
            for field, held in json.loads(n["attrs_json"]).items() if isinstance(held, (str, int, float))
        ))
        there = {n["id"] for n in rows.table("node")}
        conn.executemany("INSERT INTO node_attr (field, node_id, val) VALUES (?, ?, ?)", (
            (field, nid, at) for field, held in (times or {}).items() for nid, at in held.items() if nid in there
        ))
        conn.executemany("INSERT INTO node_source (source, node_id) VALUES (?, ?)", sorted(
            {(e["source"], e["row_key"].removeprefix("node:")) for e in rows.table("evidence") if e["row_key"].startswith("node:")}))
        conn.executemany("INSERT INTO node_review (node_id, verdict) VALUES (?, ?)", node_verdicts(rows))
        self._insert_groups(conn, rows, pack, groups or {}, refuted)

        conn.execute(
            "INSERT INTO build_info (key, value) VALUES ('fingerprint', ?)",
            (fingerprint,),
        )
        conn.execute(
            "INSERT INTO build_info (key, value) VALUES ('pack', ?)",
            (f"{pack.name}@{pack.version}",),
        )
        conn.execute(
            "INSERT INTO build_info (key, value) VALUES ('content_hash', ?)",
            (content_hash(conn),),
        )

    @staticmethod
    def _insert_groups(conn: sqlite3.Connection, rows: Rows, pack: Pack, groups: Mapping[str, Collection[str]], refuted: Collection[str]) -> None:
        if not groups:
            return
        may = sorted((n for n in rows.table("node") if n["type"] in pack.rels[GROUPS].dst and f"node:{n['id']}" not in refuted), key=lambda n: str(n["id"]))
        held = [words_for_groups(n) for n in may]
        number = {n["id"]: no for no, n in enumerate(may, 1)}
        there = {g: sorted({number[m] for m in members if m in number}) for g, members in sorted(groups.items())}
        conn.executemany("INSERT INTO group_row (no, id, words) VALUES (?, ?, ?)", ((no, n["id"], len(words)) for no, (n, words) in enumerate(zip(may, held), 1)))
        conn.executemany("INSERT INTO group_word (word, no) VALUES (?, ?)", sorted((w, no) for no, words in enumerate(held, 1) for w in words))
        conn.executemany("INSERT INTO group_member (grp, no) VALUES (?, ?)", ((g, no) for g, members in there.items() for no in members))
        conn.executemany("INSERT INTO group_size (grp, members) VALUES (?, ?)", ((g, len(members)) for g, members in there.items() if members))
        conn.executemany("INSERT INTO build_info (key, value) VALUES (?, ?)", (
            ("group_rows", str(len(may))), ("groups", str(sum(map(bool, there.values())))), ("group_members", str(sum(map(len, there.values()))))))

    def group_counts(self) -> tuple[int, int, int]:
        with self._read() as conn:
            known = dict(conn.execute("SELECT key, value FROM build_info WHERE key IN ('group_rows', 'groups', 'group_members')").fetchall())
        return int(known.get("group_rows", 0)), int(known.get("groups", 0)), int(known.get("group_members", 0))

    def rows_with_words(self, words: Collection[str]) -> dict[str, int]:
        with self._read() as conn:
            return {r[0]: r[1] for r in conn.execute(
                "SELECT word, count(*) FROM group_word WHERE word IN (SELECT value FROM json_each(?)) GROUP BY word", (json.dumps(sorted(words)),))}

    def groups_with_words(self, words: Collection[str]) -> dict[str, tuple[int, dict[str, int]]]:
        found: dict[str, tuple[int, dict[str, int]]] = {}
        with self._read() as conn:
            for word, group, members, size in conn.execute(
                "SELECT w.word, m.grp, count(*), s.members FROM group_word w JOIN group_member m ON m.no = w.no JOIN group_size s ON s.grp = m.grp"
                " WHERE w.word IN (SELECT value FROM json_each(?)) GROUP BY w.word, m.grp", (json.dumps(sorted(words)),)):
                found.setdefault(group, (size, {}))[1][word] = members
        return found

    def members_of(self, groups: Collection[str], words: Collection[str]) -> dict[str, dict[str, tuple[int, frozenset[str]]]]:
        found: dict[str, dict[str, tuple[int, frozenset[str]]]] = {g: {} for g in groups}
        with self._read() as conn:
            for group, member, size, held in conn.execute(
                "SELECT m.grp, r.id, r.words, (SELECT json_group_array(w.word) FROM group_word w WHERE w.no = m.no AND w.word IN (SELECT value FROM json_each(?)))"
                " FROM group_member m JOIN group_row r ON r.no = m.no WHERE m.grp IN (SELECT value FROM json_each(?))",
                (json.dumps(sorted(words)), json.dumps(sorted(groups)))):
                found[group][member] = size, frozenset(json.loads(held))
        return found

    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["evidence"][0])
        with self._read() as conn:
            cur = conn.execute(f"SELECT {cols} FROM evidence WHERE row_key = ? ORDER BY seq", (row_key,))
            return [dict(r) for r in cur.fetchall()]

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        found: dict[str, list[dict[str, Any]]] = {key: [] for key in row_keys}
        if not found or not self.db_path.is_file():
            return found
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["evidence"][0])
        with self._read() as conn:
            for row in conn.execute(
                f"SELECT {cols} FROM evidence WHERE row_key IN (SELECT value FROM json_each(?)) ORDER BY row_key, seq", (json.dumps(list(found)),)):
                found[row["row_key"]].append(dict(row))
        return found

    def load_all(self, without: tuple[str, ...] = ()) -> Rows:
        if not self.db_path.is_file():
            return Rows.empty()
        with self._read() as conn:
            tables: dict[str, list[dict[str, Any]]] = {}
            for table in (t for t in TABLE_ORDER if t not in without):
                cols, _ = TABLE_SPECS[table]
                col_sql = ", ".join(f'"{c}"' for c in cols)
                cur = conn.execute(f'SELECT {col_sql} FROM "{table}"')
                tables[table] = [dict(r) for r in cur.fetchall()]
            return Rows(tables)

    def search_nodes(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = Where(),
        page: Page | None = None, start: tuple[Any, str] | None = None,
    ) -> list[dict[str, Any]]:
        return self._search_rows("node_fts", query_terms, types, limit, where, page, start)

    def search_said(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = Where()
    ) -> list[dict[str, Any]]:
        return self._search_rows("said_fts", query_terms, types, limit, where)

    def matching(self, where: Where) -> set[str]:
        if not self.db_path.is_file():
            return set()
        also, given = _where_sql(where)
        with self._read() as conn:
            return {r[0] for r in conn.execute(f"SELECT n.id FROM node n WHERE 1 {also}", given)}

    def unknown(self, where: Where) -> dict[str, int]:
        """Field of a condition -> the rows that match all the rest and have no value for it."""
        out: dict[str, int] = {}
        if not self.db_path.is_file():
            return out
        with self._read() as conn:
            for c in where.conditions:
                also, given = _where_sql(replace(where, include_unknown=False, conditions=tuple(o for o in where.conditions if o.field != c.field)))
                sql = f"SELECT count(*) FROM node n WHERE {_UNKNOWN.replace('??', ', '.join('?' for _ in c.types))} {also}"
                out[c.field] = conn.execute(sql, [*c.types, c.field, *given]).fetchone()[0]
        return out

    def values(self, field: str, ids: Collection[str] | None = None) -> dict[str, Any]:
        """Row -> its value for a field that rows are filtered by; of the rows `ids`, or of every row that has one."""
        if not self.db_path.is_file():
            return {}
        sql, given = "SELECT node_id, val FROM node_attr WHERE field = ?", [field]
        if ids is not None:
            sql += " AND node_id IN (SELECT value FROM json_each(?))"
            given.append(json.dumps(sorted(ids), ensure_ascii=False))
        with self._read() as conn:
            return {r[0]: r[1] for r in conn.execute(sql, given)}

    def list_nodes(self, where: Where, page: Page, start: tuple[Any, str] | None = None) -> list[str]:
        """The ids of one page of what `where` leaves, and one more when there is more."""
        if not self.db_path.is_file():
            return []
        also, given = _where_sql(where)
        then, order, values = _order_sql(page, start)
        with self._read() as conn:
            return [r[0] for r in conn.execute(
                f"SELECT n.id FROM node n LEFT JOIN node_attr v ON v.field = ? AND v.node_id = n.id WHERE 1 {also}{then}{order}LIMIT ?",
                [page.by, *given, *values, page.limit + 1],
            )]

    def _search_rows(
        self, index: str, query_terms: list[str], types: list[str] | None, limit: int, where: Where,
        page: Page | None = None, start: tuple[Any, str] | None = None,
    ) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        with self._read() as conn:
            sql = (
                "SELECT n.id, n.type, n.label, n.summary, n.attrs_json, n.origin, n.confidence, "
                f"bm25({index}) AS rank "
                f"FROM {index} "
                f"JOIN node_fts_key k ON k.docid = {index}.rowid "
                "JOIN node n ON n.id = k.id "
                + ("LEFT JOIN node_attr v ON v.field = ? AND v.node_id = n.id " if page else "")
                + f"WHERE {index} MATCH ? "
            )
            params: list[Any] = [*([page.by] if page else []), expr]
            if types:
                placeholders = ", ".join("?" for _ in types)
                sql += f"AND n.type IN ({placeholders}) "
                params.extend(types)
            also, given = _where_sql(where)
            sql += also
            params.extend(given)
            then, order, values = _order_sql(page, start) if page else ("", "ORDER BY rank ASC, n.id ASC ", [])
            sql += f"{then}{order}LIMIT ?"
            params.extend(values)
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                out.append(d)
            return out

    def search_chunks(self, query_terms: list[str], limit: int = 20, where: Where = Where()) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        expr = match_expr(query_terms)
        if not expr:
            return []
        also, given = _where_sql(where)
        if where.passages:
            also, given = (f"AND c.source IN ({', '.join('?' for _ in where.sources)}) " if where.sources else ""), [*where.sources]
        elif also:  # a passage is found for the rows it is linked to
            # Worked out once and not for each passage: in a KB of 129,000 rows that is 0.1 s and not 10.
            one = f"c.chunk_id IN (SELECT l.chunk_id FROM %s l JOIN node n ON n.id = l.node_id WHERE 1 {also})"
            also, given = f"AND ({one % 'chunk_node'} OR {one % 'chunk_node_rule'}) ", [*given, *given]
        with self._read() as conn:
            rows = conn.execute(
                "SELECT c.chunk_id, c.source, c.locator_json, c.anchor_json, c.parent_id, c.text, "
                f"bm25(chunk_fts, {TITLE_WEIGHT}, 1.0) AS rank "
                "FROM chunk_fts "
                "JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid "
                "JOIN chunk c ON c.chunk_id = k.chunk_id "
                f"WHERE chunk_fts MATCH ? {also}"
                "ORDER BY rank ASC, c.chunk_id ASC LIMIT ?",
                (expr, *given, limit),
            ).fetchall()
            told = {
                r[0] for r in conn.execute(
                    "SELECT k.chunk_id FROM chunk_fts JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid WHERE chunk_fts MATCH ?",
                    (f"{{body}} : ({expr})",))
            }
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["score"] = round(-float(d.pop("rank")), 6)
                d["by_title"] = d["chunk_id"] not in told  # only the heading above it holds a word
                out.append(d)
            return out

    def holders(self, words: list[str], ids: list[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        out: dict[str, tuple[int, set[str]]] = {}
        if not self.db_path.is_file():
            return 0, out
        wanted = json.dumps(ids)
        with self._read() as conn:
            total = 0
            for name, key, also in (("node_fts", "id", " UNION SELECT rowid FROM said_fts WHERE said_fts MATCH ?" if said else ""), ("chunk_fts", "chunk_id", "")):
                total += int(conn.execute("SELECT value FROM build_info WHERE key = ?", (f"{name}_lines",)).fetchone()[0])
                docs = {
                    r[0]: r[1] for r in conn.execute(
                        f"SELECT docid, {key} FROM {name}_key WHERE {key} IN (SELECT value FROM json_each(?))", (wanted,))
                }
                # The row of a document repeats its first passage, so it does not make a word less rare.
                again = set() if name != "node_fts" else {
                    r[0] for r in conn.execute("SELECT docid FROM node_fts_key WHERE id >= ? AND id < ?", (f"{DOCUMENT}.", f"{DOCUMENT}/"))}
                total -= len(again)
                for word in words:
                    if not (expr := match_expr([word])):
                        continue
                    found = [r[0] for r in conn.execute(f"SELECT rowid FROM {name} WHERE {name} MATCH ?{also}", (expr, expr) if also else (expr,))]
                    if whole and found and len(word) == 1 and "가" <= word <= "힣":
                        texts = self._texts(conn, name, found, bool(also))
                        own = alone(word, KOREAN_PARTICLES)
                        found = [d for d in found if own.search(unicodedata.normalize("NFC", texts.get(d, "")))]
                    count, holding = out.get(word, (0, set()))
                    out[word] = (count + sum(d not in again for d in found), holding | {docs[d] for d in found if d in docs})
            return total, out

    def holding(self, asked: Sequence[tuple[Sequence[Sequence[str]], Callable[[str], str]]]) -> list[dict[str, str]]:
        out: list[dict[str, str]] = [{} for _ in asked]
        if not asked or not self.db_path.is_file():
            return out
        with self._read() as conn:
            for name, key in (("node_fts", "id"), ("chunk_fts", "chunk_id")):
                for (ways, written), mine in zip(asked, out):
                    expr = " OR ".join(side_by_side(parts[:FIRST_PARTS]) for parts in ways)  # `written` reads the whole name
                    found = {r[0]: r[1] for r in conn.execute(
                        f"SELECT k.docid, k.{key} FROM {name} JOIN {name}_key k ON k.docid = {name}.rowid WHERE {name} MATCH ?", (expr,))}
                    for doc, text in self._texts(conn, name, list(found), False).items():
                        if said := written(f"{found[doc]}\n{text}" if key == "id" else text):
                            mine[found[doc]] = said
            for (ways, written), mine in zip(asked, out):
                paths: dict[int, str] = {}
                for parts in ways:
                    letters = set().union(*map(letters_of, parts))
                    paths |= {r[0]: r[1] for r in conn.execute(
                        "SELECT no, path FROM document WHERE no IN (SELECT document FROM document_letters WHERE letters IN (SELECT value FROM json_each(?))"
                        " GROUP BY document HAVING count(*) = ?)", (json.dumps(sorted(letters)), len(letters)))
                        if all(p in r[1].lower() for p in parts)}
                there = {no: said for no, path in paths.items() if (said := written(path))}
                for chunk_id, no in conn.execute(
                    "SELECT chunk_id, document FROM chunk_fts_key WHERE document IN (SELECT value FROM json_each(?)) ORDER BY chunk_id", (json.dumps(list(there)),)):
                    mine.setdefault(chunk_id, there[no])
        return out

    def sharing(self, pairs: Collection[str], least: int) -> list[tuple[str, int, int]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            both = {r[0]: r[1] for r in conn.execute(
                "SELECT no, count(*) FROM word_pair WHERE pair IN (SELECT value FROM json_each(?)) GROUP BY no HAVING count(*) >= ?",
                (json.dumps(sorted(pairs)), least))}
            return [(r["word"], r["pairs"], both[r["no"]]) for r in conn.execute(
                "SELECT no, word, pairs FROM known_word WHERE no IN (SELECT value FROM json_each(?))", (json.dumps(list(both)),))]

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        with self._read() as conn:
            return [dict(r, score=0.0, by_title=False) for r in conn.execute(
                "SELECT chunk_id, source, locator_json, anchor_json, parent_id, text FROM chunk WHERE chunk_id IN (SELECT value FROM json_each(?)) ORDER BY chunk_id",
                (json.dumps(sorted(ids)),))]

    def words_held(self, words: Sequence[Sequence[str]], sources: Sequence[str] = ()) -> dict[str, int]:
        """`chunk:<id>` or `node:<id>` -> how many of these words it holds; the spellings of one word count once. Without the texts."""
        held: dict[str, int] = {}
        if not self.db_path.is_file():
            return held
        marks = ", ".join("?" for _ in sources)
        searches = [
            "SELECT 'chunk:' || k.chunk_id FROM chunk_fts JOIN chunk_fts_key k ON k.docid = chunk_fts.rowid WHERE chunk_fts MATCH ?"
            + (f" AND k.chunk_id IN (SELECT chunk_id FROM chunk WHERE source IN ({marks}))" if sources else ""),
            "SELECT 'node:' || k.id FROM node_fts JOIN node_fts_key k ON k.docid = node_fts.rowid WHERE node_fts MATCH ?"
            + (f" AND k.id IN (SELECT node_id FROM node_source WHERE source IN ({marks}))" if sources else ""),
        ]
        with self._read() as conn:
            for spellings in words:
                if expr := match_expr(list(spellings)):
                    for search in searches:
                        for (key,) in conn.execute(search, (expr, *sources)):
                            held[key] = held.get(key, 0) + 1
        return held

    @staticmethod
    def _texts(conn: sqlite3.Connection, index: str, found: list[int], said: bool) -> dict[int, str]:
        """What was indexed of each of these rows of a search table, which itself keeps no text."""
        these = " IN (SELECT value FROM json_each(?))"
        docs = json.dumps(found)
        if index == "chunk_fts":
            chunks = conn.execute(f"SELECT k.docid, c.* FROM chunk_fts_key k JOIN chunk c ON c.chunk_id = k.chunk_id WHERE k.docid{these}", (docs,))
            return {r["docid"]: f"{chunk_title(dict(r))}\n{r['text']}" for r in chunks}
        nodes = conn.execute(f"SELECT k.docid, n.id, n.label, n.summary FROM node_fts_key k JOIN node n ON n.id = k.id WHERE k.docid{these}", (docs,))
        texts = {r["docid"]: f"{node_id_tokens(r['id'])}\n{r['label']}\n{r['summary']}" for r in nodes}
        docs_of = {r["id"]: r["docid"] for r in conn.execute(f"SELECT docid, id FROM node_fts_key WHERE docid{these}", (docs,))}
        said_of = {r["concept"]: docs_of[r["node_id"]] for r in conn.execute(
            f"SELECT node_id, concept FROM node_concept WHERE node_id{these}", (json.dumps(list(docs_of)),)) if r["concept"].startswith(OWN_WORDS)}
        for r in conn.execute(f"SELECT term, concept, confidence FROM term WHERE concept{these} ORDER BY concept, term", (json.dumps(list(said_of)),)):
            if said or r["confidence"] == "confirmed":
                texts[said_of[r["concept"]]] += f"\n{r['term']}"
        return texts

    def neighbours(
        self,
        ids: list[str],
        rel: str | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if not self.db_path.is_file() or not ids:
            return [], []
        max_depth = min(max(depth, 0), 2)
        with self._read() as conn:
            visited: set[str] = set(ids)
            ring = list(dict.fromkeys(ids))  # the rows of one step; all their relations are read together
            edges_seen: dict[tuple[str, str, str], dict[str, Any]] = {}

            ends = [end for end, ways in (("src", ("out", "both")), ("dst", ("in", "both"))) if direction in ways]
            for _ in range(max_depth):
                further: dict[str, None] = {}
                for end in ends if ring else ():
                    sql = f"SELECT src, rel, dst, origin, confidence FROM edge WHERE {end} IN (SELECT value FROM json_each(?))"
                    for er in conn.execute(sql + (" AND rel = ?" if rel else ""), (json.dumps(ring), *([rel] if rel else ()))):
                        edges_seen[er["src"], er["rel"], er["dst"]] = dict(er)
                        further |= dict.fromkeys(nxt for nxt in (er["src"], er["dst"]) if nxt not in visited)
                visited |= further.keys()
                ring = list(further)

            if not visited:
                return [], []
            node_rows = conn.execute(
                "SELECT id, type, label, summary, attrs_json, origin, confidence "
                "FROM node WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
                (json.dumps(sorted(visited)),),
            ).fetchall()
            nodes = [dict(r) for r in node_rows]
            edges = [edges_seen[k] for k in sorted(edges_seen)]
            return nodes, edges

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those of these words that name a concept (True) or only stand as a whole word in the id or the text of a row."""
        if not words or not self.db_path.is_file():
            return {}
        with self._read() as conn:
            known = {r[0] for r in conn.execute("SELECT name FROM concept_name WHERE name IN (SELECT value FROM json_each(?))", (json.dumps(sorted(words)),))}
            held = "SELECT 1 FROM node_fts WHERE node_fts MATCH ? LIMIT 1"
            return dict.fromkeys(known, True) | {w: False for w in set(words) - known if (e := match_expr([w], longer_from=len(w) + 1)) and conn.execute(held, (e,)).fetchone()}

    def concepts_in(self, question: str) -> Rows:
        rows = Rows.empty()
        if not self.db_path.is_file():
            return rows
        among = "IN (SELECT value FROM json_each(?))"
        with self._read() as conn:
            longest = conn.execute("SELECT value FROM build_info WHERE key = 'longest_name'").fetchone()
            names = may_be_named(question, int(longest[0]) if longest else 0)
            new = {r[0] for r in conn.execute(f"SELECT concept FROM concept_name WHERE name {among}", (json.dumps(sorted(names)),))}
            reached: set[str] = set()
            relations: dict[tuple[str, str, str], dict[str, Any]] = {}
            while new:  # synonyms both ways, and from the general thing to its kinds
                reached |= new
                these, new = (json.dumps(sorted(new)),), set()
                for end in ("src", "dst"):
                    for r in conn.execute(f"SELECT src, rel, dst, evidence, confidence FROM concept_rel WHERE {end} {among}", these):
                        if r["rel"] == "synonym" or end == "dst" and r["rel"] == "isA":
                            relations[r["src"], r["rel"], r["dst"]] = dict(r)
                            new |= {r["src"], r["dst"]} - reached
            rows.set_table("concept_rel", list(relations.values()))
            for table, key in (("concept", "key"), ("term", "concept"), ("node_concept", "concept")):
                cols = ", ".join(f'"{c}"' for c in TABLE_SPECS[table][0])
                rows.set_table(table, [dict(r) for r in conn.execute(f"SELECT {cols} FROM {table} WHERE {key} {among}", (json.dumps(sorted(reached)),))])
        return rows

    def _rows(self, table: str, rest: str, given: Sequence[Any] = ()) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS[table][0])
        with self._read() as conn:
            return [dict(r) for r in conn.execute(f"SELECT {cols} FROM {table} {rest}", given)]

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        key = {"node": "id", "chunk": "chunk_id"}[table]
        return self._rows(table, f"WHERE {key} IN (SELECT value FROM json_each(?)) ORDER BY {key}", (json.dumps(sorted(ids)),)) if ids else []

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        of_source: dict[str, list[str]] = {}
        for source, document in sorted(documents):
            of_source.setdefault(source, []).append(document)
        return [row for source, names in of_source.items() for row in self._rows(
            "chunk", "WHERE source = ? AND json_extract(locator_json, '$.doc_id') IN (SELECT value FROM json_each(?)) ORDER BY chunk_id",
            (source, json.dumps(names)))]

    def sources_read(self) -> list[dict[str, Any]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT s.name AS source FROM source s WHERE EXISTS (SELECT 1 FROM chunk c WHERE c.source = s.name) ORDER BY s.name")]

    def links_of(self, end: str, ids: Collection[str]) -> list[tuple[str, str, bool]]:
        if end not in ("chunk_id", "node_id"):
            raise ValueError(f"no end of a link: {end!r}")
        if not ids or not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [(r["chunk_id"], r["node_id"], table == "chunk_node") for table in ("chunk_node", "chunk_node_rule") for r in conn.execute(
                f"SELECT chunk_id, node_id FROM {table} WHERE {end} IN (SELECT value FROM json_each(?)) ORDER BY chunk_id, node_id", (json.dumps(sorted(ids)),))]

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        if not names or not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [dict(r) for r in conn.execute(
                "SELECT id, type, label, summary, attrs_json, origin, confidence FROM node WHERE id IN"
                " (SELECT node_id FROM node_name WHERE name IN (SELECT value FROM json_each(?))) ORDER BY id", (json.dumps(sorted(names)),))]

    def terms_of(self, concept: str) -> list[dict[str, Any]]:
        cols = ", ".join(f'"{c}"' for c in TABLE_SPECS["term"][0])
        with self._read() as conn:
            return [dict(r) for r in conn.execute(f"SELECT {cols} FROM term WHERE concept = ? ORDER BY term", (concept,))]

    def term_rules(self, words: Collection[str] | None = None) -> list[dict[str, str]]:
        """All of them, or those of these words."""
        if not self.db_path.is_file():
            return []
        try:
            with self._read() as conn:
                return [
                    dict(r)
                    for r in conn.execute(
                        "SELECT term, node_id, rule_kind FROM term_rule"
                        + (" WHERE term IN (SELECT value FROM json_each(?))" if words is not None else "") + " ORDER BY term, node_id, rule_kind",
                        (json.dumps(sorted(words)),) if words is not None else ())
                ]
        except sqlite3.DatabaseError as exc:
            raise StoreUnreadableError(f"{self.db_path.name} cannot be read as a database of this program ({exc})") from exc

    def chunk_node_rules(self) -> list[dict[str, str]]:
        if not self.db_path.is_file():
            return []
        with self._read() as conn:
            return [
                dict(r)
                for r in conn.execute(
                    "SELECT chunk_id, node_id, matched_literal FROM chunk_node_rule ORDER BY chunk_id, node_id"
                ).fetchall()
            ]

    def row_times(self, keys: Collection[str]) -> RowTimes:
        """The times of these rows: None for one without times, and no entry for one that is not in the store."""
        with self._read() as conn:
            since = conn.execute("SELECT value FROM build_info WHERE key = 'times_since'").fetchone()
            return RowTimes(json.loads(since[0]) if since else None, {r[0]: None if r[3] is None else [r[1], r[2], bool(r[3])] for r in conn.execute(
                "SELECT i.row_key, t.created_at, t.updated_at, t.elsewhere FROM item i LEFT JOIN row_time t ON t.uid = i.uid"
                " WHERE i.row_key IN (SELECT value FROM json_each(?))", (json.dumps(sorted(keys)),))})

    def fingerprint(self) -> str | None:
        if not self.db_path.is_file():
            return None
        try:
            with self._read() as conn:
                row = conn.execute("SELECT value FROM build_info WHERE key = 'fingerprint'").fetchone()
                return str(row["value"]) if row else None
        except sqlite3.Error:
            return None

    def integrity_check(self) -> list[str]:
        if not self.db_path.is_file():
            return ["store db missing"]
        with self._read() as conn:
            fk = conn.execute("PRAGMA foreign_key_check").fetchall()
            return [f"fk violation in {r[0]} rowid={r[1]} target={r[2]}" for r in fk]


def faults_of(rows: Rows, pack: Pack) -> list[str]:
    """Every rule that these rows break, in sentences: looked at in a database in memory, without its search tables."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.execute("BEGIN")
        try:
            SqliteStore(":memory:").put_rows(conn, rows, pack, {})
        except faults.RowsRefused as exc:
            return list(exc.every)
    return []
