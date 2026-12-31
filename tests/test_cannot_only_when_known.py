"""What stands in the committed files against "no way found". One small repository for each row, read by the real readers, without a wiki."""

from __future__ import annotations

import unittest
from collections.abc import Collection

from gungye_wiki.adapters.route_map.source_tree import skip_reason
from gungye_wiki.application.can_it_be_uc import Beside, SqlReading, look_beside
from gungye_wiki.application.db_kb_uc import DdlSetting
from gungye_wiki.domain.code_files import map_reads
from gungye_wiki.domain.route_map import Unread
from gungye_wiki.domain.table_access import EITHER, WRITE
from gungye_wiki.domain.table_named import runs
from gungye_wiki.ports.route_map import SourceFiles
from tests.test_table_access import needs_parsers

SCHEMA = "CREATE TABLE orders (id BIGINT NOT NULL, name VARCHAR(40));\nCREATE TABLE score (\n  order_id BIGINT NOT NULL,\n  name VARCHAR(40)\n);\n"
FILL = 'def fill(db):\n    db.execute("INSERT INTO score (order_id, name) SELECT id, name FROM orders WHERE name IS NOT NULL")\n'
WIPE = "UPDATE score SET name = NULL"
FREE = "ALTER TABLE score ALTER COLUMN name DROP NOT NULL"
IN_PHP = "<?php\nclass T { function w($db, $q) {\n %s\n} }\n"
IN_JAVA = "package a;\nimport org.springframework.jdbc.core.JdbcTemplate;\nclass T { JdbcTemplate j; void w(String s) {\n %s\n} }\n"
IN_TS = "export async function w(pool: any) {\n  %s\n}\n"


def py(line: str) -> dict[str, str]:
    return {"b.py": f"def two(db, sql, f):\n    {line}\n"}


# What is added to SCHEMA and FILL -> the places that have to be open. Files of `batch/` are a second repository without a setting for definitions.
OPEN: tuple[tuple[str, dict[str, str], set[str]], ...] = (
    ("more than one statement", py(f'db.execute("BEGIN; {WIPE}; COMMIT")'), {"shop:b.py:2"}),
    ("a load", py('db.execute("COPY score (order_id, name) FROM STDIN")'), {"shop:b.py:2"}),
    ("a procedure", py('db.execute("CALL wipe()")'), {"shop:b.py:2"}),
    ("a function", py('db.execute("SELECT wipe()")'), {"shop:b.py:2"}),
    ("a function in a statement that only reads", py('db.execute("SELECT wipe(id) FROM orders")'), {"shop:b.py:2"}),
    ("a table that is a field of the connection", py("db.score.update(name=None)"), {"shop:b.py:2"}),
    ("the same in TypeScript", {"src/w.ts": IN_TS % "await pool.score.update({ name: null });"}, {"shop:src/w.ts:2"}),
    ("SQL from a variable, no driver in sight", py("db.execute(sql)"), {"shop:b.py:2"}),
    ("SQL from a file", {**py('db.execute(open("wipe.txt").read())'), "wipe.txt": WIPE}, {"shop:b.py:2", "shop:wipe.txt:1"}),
    ("a call that fills a table", py('f.to_sql("score", db)'), {"shop:b.py:2"}),
    ("a table that only a variable names", py("db.copy_from(f, sql)"), {"shop:b.py:2"}),
    ("a definition changed in code", py(f'db.execute("{FREE}")'), {"shop:b.py:2"}),
    ("Alembic", {"alembic/1.py": 'def upgrade():\n    op.alter_column("score", "name", nullable=True)\n'}, {"shop:alembic/1.py:2"}),
    ("Django, by the name of the model", {"m/models.py": 'class Points(models.Model):\n    class Meta:\n        db_table = "score"\n',
     "m/migrations/2.py": 'x = [\n    migrations.AlterField("points", "name", field)]\n'}, {"shop:m/models.py:3", "shop:m/migrations/2.py:2"}),
    ("Knex", {"src/w.ts": IN_TS % "await pool('score').update({ name: null });"}, {"shop:src/w.ts:2"}),
    ("TypeScript, a variable", {"src/w.ts": IN_TS % "await pool.query(process.env.SQL);"}, {"shop:src/w.ts:2"}),
    ("Java, a definition", {"src/T.java": IN_JAVA % f'j.execute("{FREE}");'}, {"shop:src/T.java:4"}),
    ("PHP, a definition", {"src/T.php": IN_PHP % f'$db->exec("{FREE}");'}, {"shop:src/T.php:3"}),
    ("PHP, a variable", {"src/T.php": IN_PHP % "$db->exec($q);"}, {"shop:src/T.php:3"}),
    ("Java, a variable", {"src/T.java": IN_JAVA % "s.connection().prepareStatement(s);"}, {"shop:src/T.java:4"}),
    ("a folder that the map skips", {"build/b.py": f'db.execute("{WIPE}")\n'}, {"shop:build/b.py:1"}),
    ("a shell script", {"wipe.sh": f'# daily\npsql -c "{WIPE}"\n'}, {"shop:wipe.sh:2"}),
    ("a file without an ending", {"bin/wipe": f"#!/bin/sh\npsql -c '{WIPE}'\n"}, {"shop:bin/wipe:2"}),
    ("a notebook", {"a.ipynb": '{"source": ["db.execute(\\"UPDATE\\nscore SET name = NULL\\")"]}'.replace("\n", "\\n")}, {"shop:a.ipynb:1"}),
    ("Liquibase", {"c.yaml": "- dropNotNullConstraint:\n    tableName: score\n"}, {"shop:c.yaml:2"}),
    ("Vue", {"w.vue": f"<script>\nexport default {{ f(p) {{ p.query('{WIPE}') }} }}\n</script>\n"}, {"shop:w.vue:2"}),
    ("SQL that is no definition file", {"ops/V2.sql": f"{FREE};\n"}, {"shop:ops/V2.sql:1"}),
    ("a statement in a second repository", {"batch/x.sql": f"{WIPE};\n"}, {"batch:x.sql:1"}),
    ("a definition in a second repository", {"batch/x.sql": f"{FREE};\n"}, {"batch:x.sql:1"}),
    ("a trigger in a second repository", {"batch/x.sql": "CREATE TRIGGER t BEFORE INSERT ON score FOR EACH ROW EXECUTE FUNCTION f();\n"}, {"batch:x.sql:1"}),
    ("a column added later", {"db/V2.sql": "ALTER TABLE score ADD COLUMN name VARCHAR(9);\n"}, {"shop:db/V2.sql:1"}),
)
# Here "cannot" is right, and nothing may stand against it.
CLOSED: tuple[tuple[str, dict[str, str]], ...] = (
    ("nothing else", {}),
    ("statements that only read", py('return db.execute("SELECT name FROM score"), db.execute("SELECT DATE_FORMAT(id, 1), COUNT(*) FROM orders")')),
    ("a statement kept in a name", {"q.py": 'ALL = "SELECT name FROM score"\n', **py("import q; db.execute(q.ALL)")}),
    ("a transaction, another table", py('db.execute("BEGIN"); db.execute("ALTER TABLE orders ADD x INT"); db.execute("COMMIT")')),
    ("words for people, a comment, an address", {**py('log.info("the score is ready", "/api/score")  # score'), "README.md": f"`{WIPE}`\n"}),
    ("a longer name, a variable", {"src/w.ts": IN_TS % "const score = 1; await pool('score_log').update({ name: null });"}),
    ("a test", {"tests/b.py": f'db.execute("{WIPE}")\n'}),
    ("a column added with a value", {"db/V2.sql": "ALTER TABLE score ADD COLUMN name VARCHAR(9) DEFAULT '-' NOT NULL;\n"}),
)


class Files:
    def __init__(self, repos: dict[str, dict[str, str]]) -> None:
        self.repos = repos

    def load(self, repo: str, root: str, readers: tuple[object, ...]) -> SourceFiles:
        found = SourceFiles()
        for path, text in self.repos[repo].items():
            language, reason = skip_reason(path, readers)  # type: ignore[arg-type]
            if reason:
                found.unread.append(Unread(repo, path, reason))
            else:
                found.files[path], found.languages[path] = text, language
        return found

    def naming(self, repo: str, words: Collection[str]) -> dict[str, str]:
        return {path: text for path, text in self.repos[repo].items() if runs(path) and any(word.lower() in text.lower() for word in words)}


def look(more: dict[str, str]) -> tuple[Beside, set[str]]:
    """What stands beside the table, and the open places of the readers that name no table."""
    from gungye_wiki.adapters.ddl.by_file import DefinitionReader
    from gungye_wiki.adapters.table_access.java import JavaTableReader
    from gungye_wiki.adapters.table_access.php import PhpTableReader
    from gungye_wiki.adapters.table_access.python import PythonTableReader
    from gungye_wiki.adapters.table_access.texts_in_code import texts_in
    from gungye_wiki.adapters.table_access.typescript import TypeScriptTableReader

    repos: dict[str, dict[str, str]] = {"shop": {"db/V1.sql": SCHEMA, "app.py": FILL}, "batch": {}}
    for path, text in more.items():
        repos["batch" if path.startswith("batch/") else "shop"][path.removeprefix("batch/")] = text
    read: dict[tuple[str, str], list[tuple[int, int]]] = {}
    unsure: set[str] = set()
    for reader in (PythonTableReader(), JavaTableReader(), PhpTableReader(), TypeScriptTableReader()):
        use = reader.read({path: text for path, text in repos["shop"].items() if map_reads(path) and reader.language(path)})
        for access in use.accesses:
            if access.table.name == "score":
                read.setdefault(("shop", access.spot.file), []).append((access.spot.line, access.spot.line_end))
        unsure |= {f"shop:{one.spot.file}:{one.spot.line}" for one in use.unsure if one.rel in (EITHER, WRITE)}
    settings = {"shop": DdlSetting("shop", "main", ("db",), "postgres"), "batch": None}
    return look_beside("score", "name", "varchar(40)", Files(repos), settings, SqlReading(lambda pinned: Files(repos), DefinitionReader, texts_in), read), unsure


@needs_parsers
class CannotOnlyWhenKnownTest(unittest.TestCase):
    def test_whatever_nobody_read_is_open_with_its_line(self) -> None:
        for name, more, places in OPEN:
            with self.subTest(name):
                found, unsure = look(more)
                self.assertEqual({*found.others, *found.unread, *found.added, *unsure}, places)
        for name, more in CLOSED:
            with self.subTest(name):
                self.assertEqual(look(more), (Beside(()), set()))

    def test_what_may_refuse_it_all_the_same(self) -> None:
        for more in ({"db/V2.sql": "ALTER TABLE score ADD CONSTRAINT k CHECK (name IS NOT NULL);\n"}, {"db/V2.sql": "CREATE DOMAIN varchar AS TEXT NOT NULL;\n"}):
            self.assertEqual(look(more)[0].limits, ("shop:db/V2.sql:1",), more)
        self.assertTrue(look({"b.py": "import sqlite3\n"})[0].sqlite)


if __name__ == "__main__":
    unittest.main()
