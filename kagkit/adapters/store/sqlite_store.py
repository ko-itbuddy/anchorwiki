"""SQLite derived KnowledgeStore adapter (STRICT, WITHOUT ROWID, FTS5)."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Collection, Mapping
from contextlib import closing
from pathlib import Path
from typing import Any

from kagkit.adapters.store.bigram import index_text, letters_of
from kagkit.adapters.store.by_name import ByName
from kagkit.adapters.store.by_words import ByWords
from kagkit.adapters.store.stored import Stored
from kagkit.adapters.store.tables import generate_sqlite_ddl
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
from kagkit.domain.model import (
    CONFIDENCE_VALUES,
    ORIGIN_VALUES,
    TABLE_ORDER,
    TABLE_SPECS,
    VERDICT_VALUES,
    Rows,
    StoreDivergedError,
    row_pk_tuple,
)
from kagkit.domain.names import keys_of_row
from kagkit.domain.pack_schema import Pack
from kagkit.domain.passages import document_of
from kagkit.domain.record_date import RowTimes
from kagkit.domain.row_hash import KEY_SEP, node_verdicts, parse_row_key
from kagkit.domain.row_uids import key_of
from kagkit.domain.stored_tables import NAMED, REFERENCES, numbers_by_name, numbers_for
from kagkit.domain.validator import faults_without_sqlite, validate_attrs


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

def faults_of(rows: Rows, pack: Pack) -> list[str]:
    """Every rule that these rows break, in sentences: looked at in a database in memory, without its search tables."""
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        conn.execute("BEGIN")
        try:
            SqliteStore(":memory:").put_rows(conn, rows, pack, {})
        except faults.RowsRefused as exc:
            return list(exc.every)
    return []
