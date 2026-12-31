"""What stands in a database that was just made: the statements as SQLite keeps them, and each table in a few words."""

from __future__ import annotations

import sqlite3
from contextlib import closing

from gungye_wiki.adapters.store.built_tables import BUILT, VOCAB_CHILDREN, VOCAB_EVIDENCE_TYPE, VOCAB_REL_PAIR, VOCABULARIES
from gungye_wiki.adapters.store.models import STORED
from gungye_wiki.adapters.store.rows import Writing, make_tables
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.adapters.store.subtypes import detail_models
from gungye_wiki.adapters.store.tables import CORE_RULES
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import Pack

SHADOWS = "name NOT LIKE '%\\_fts\\_%' ESCAPE '\\' OR name LIKE '%\\_fts\\_key%' ESCAPE '\\'"  # what a search index makes for itself is left out


def make(conn: sqlite3.Connection, pack: Pack) -> None:
    db = Writing(conn)
    with db.atomic():
        SqliteStore(":memory:").put_rows(db, Rows.empty(), pack, {})


def make_core(conn: sqlite3.Connection) -> None:
    """The tables, and of the rules those of the stored rows alone: nothing that a pack says."""
    db = Writing(conn)
    make_tables(db, (*VOCABULARIES.values(), *VOCAB_CHILDREN, VOCAB_EVIDENCE_TYPE, VOCAB_REL_PAIR, *STORED, *BUILT, *detail_models()))
    for statement in CORE_RULES:
        conn.execute(statement)


def statements(pack: Pack) -> list[str]:
    with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
        make(conn, pack)
        return [sql for (sql,) in conn.execute(f"SELECT sql FROM sqlite_schema WHERE sql IS NOT NULL AND ({SHADOWS}) ORDER BY rowid")]


def outline(conn: sqlite3.Connection) -> dict[str, dict[str, object]]:
    """Table -> its columns (`!` is never empty, `*` is key), what it refers to, its indexes, its kind and the number of its CHECKs."""
    found: dict[str, dict[str, object]] = {}
    for name, sql in conn.execute(f"SELECT name, sql FROM sqlite_schema WHERE type = 'table' AND ({SHADOWS}) ORDER BY name").fetchall():
        kind = conn.execute("SELECT type, wr, strict FROM pragma_table_list WHERE name = ?", (name,)).fetchone()
        columns = conn.execute(f'PRAGMA table_info("{name}")').fetchall()
        indexes = []
        for _, index, unique, origin, partial in conn.execute(f'PRAGMA index_list("{name}")').fetchall():
            keyed = ",".join(c[2] or "(made)" for c in conn.execute(f'PRAGMA index_xinfo("{index}")') if c[5])
            indexes.append(f"{index if origin == 'c' else origin} {keyed}{' unique' * unique}{' partial' * partial}")
        found[name] = {
            "columns": " ".join(f"{c[1]}:{c[2]}{'!' * bool(c[3])}{'*' * bool(c[5])}" for c in columns),
            "refers": sorted(f"{r[3]}>{r[2]}.{r[4]} {r[6]}" for r in conn.execute(f'PRAGMA foreign_key_list("{name}")')),
            "indexes": sorted(indexes), "kind": f"{kind[0]}{' without rowid' * kind[1]}{' strict' * kind[2]}", "checks": sql.count("CHECK ("),
        }
    return found
