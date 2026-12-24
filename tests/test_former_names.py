"""What was written under an old name of a row still finds the row, after every rename and in every command."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from scripts import build, delete, query, record, restore, review  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.domain.former_names import Found, find, find_in_key, settled  # noqa: E402
from kagkit.domain.renamed import Renames, take_along  # noqa: E402
from kagkit.domain.shell_words import quoted  # noqa: E402
from tests.test_living_database import node  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.test_sync_of_rows import SHOP  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
OLD, NEW, NEWEST = (f"fn.s/P.java::P.{n}" for n in ("of", "of(int)", "from(int)"))
OTHER, CALLER = "fn.s/P.java::P.of(String)", "fn.s/P.java::P.main()"


class FormerNames(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = str(self.home / "kb" / "dumps")
        rows = SqlDumpCodec().read(str(SHOP))
        for one in (OLD, CALLER):
            rows.upsert("node", node(one))
        rows.upsert("edge", {"src": CALLER, "rel": "calls", "dst": OLD, "origin": "extract", "confidence": "heuristic"})
        SqlDumpCodec("sqldump-4").write(self.files, rows)
        self.codec = SqlDumpCodec("sqldump-4", first=RowsFirst(lambda: self.home / "rows", PACK))

    def rename(self, old: str, new: str) -> None:
        rows, moved = take_along(self.codec.load(self.files).rows, Renames({old: new}))
        self.codec.write(self.files, rows, moved=moved)

    def stored(self) -> list[tuple[str, str]]:
        """As the files have it, and the database the same."""
        rows = [(r["name"], r["node"]) for r in self.codec.load(self.files).rows.table("former_name")]
        with closing(sqlite3.connect(self.home / "rows" / "rows.db")) as conn:
            self.assertEqual(conn.execute("SELECT name, node FROM former_name ORDER BY name, node").fetchall(), rows)
        return rows

    def number(self, name: str) -> int:
        return self.codec.load(self.files).uids[("node", (name,))]

    def test_a_wiki_without_former_names_has_no_file_and_no_count_for_them(self) -> None:
        self.assertFalse((Path(self.files) / "former_name.sql").exists())
        without = self.codec.fingerprint(self.files)
        (Path(self.files) / "former_name.sql").write_bytes(b"")
        self.assertEqual(self.codec.fingerprint(self.files), without)
        self.rename(OLD, NEW)
        self.assertNotEqual(self.codec.fingerprint(self.files), without)

    def test_two_renames_lead_to_the_row_of_today(self) -> None:
        number = self.number(OLD)
        self.rename(OLD, NEW)
        self.rename(NEW, NEWEST)
        self.assertEqual(self.stored(), [(OLD, NEWEST), (NEW, NEWEST)])
        self.assertEqual(self.number(NEWEST), number)
        rows = self.codec.load(self.files).rows
        self.assertEqual(find(rows, OLD), Found((NEWEST,), True))
        self.assertEqual(find_in_key(rows, f"edge:{CALLER}|calls|{NEW}").ids, (f"edge:{CALLER}|calls|{NEWEST}",))
        self.assertEqual(find_in_key(rows, f"node:{NEWEST}").ids, (f"node:{NEWEST}",))

    def test_a_row_that_goes_takes_its_names_along_and_one_renamed_back_has_none_of_its_own(self) -> None:
        self.rename(OLD, NEW)
        self.rename(NEW, OLD)
        self.assertEqual(self.stored(), [(NEW, OLD)])
        rows = self.codec.load(self.files).rows
        rows.set_table("edge", [e for e in rows.table("edge") if OLD != e["dst"]])
        rows.set_table("node", [n for n in rows.table("node") if n["id"] != OLD])
        self.codec.write(self.files, rows)
        self.assertEqual(self.stored(), [])

    def test_a_name_that_another_has_today(self) -> None:
        self.rename(OLD, NEW)
        rows = self.codec.load(self.files).rows
        rows.upsert("node", node(OTHER))
        self.codec.write(self.files, rows)
        rows = self.codec.load(self.files).rows
        self.assertEqual(find(rows, OLD), Found((NEW,), True, (OTHER,)), "the old one is meant, and the other is told")
        rows.upsert("node", node(OLD))
        self.assertEqual(find(rows, OLD), Found((OLD,)), "a name of today comes first")
        self.assertEqual(find(rows, "fn.s/P.java::P.main"), Found((CALLER,)))
        self.assertEqual(find(rows, "fn.s/P.java::P.none"), Found(()))

    def test_a_refused_rename_keeps_the_names_and_a_sensitive_name_is_not_kept(self) -> None:
        self.rename(OLD, NEW)
        rows = self.codec.load(self.files).rows
        kept = settled(rows, {f"node:{NEWEST}": (f"node:{NEW}",)})  # no row is called NEWEST
        self.assertEqual(kept.table("former_name"), [{"name": OLD, "node": NEW}])
        made_up = "ghp_" + "a1B2" * 9
        hidden = f"fn.s/P.java::P.{made_up}"
        kept = settled(rows, {f"node:{NEW}": (f"node:{hidden}",)})
        self.assertEqual(kept.table("former_name"), [{"name": OLD, "node": NEW}])


class OldNamesInCommands(unittest.TestCase):
    """`P.of` is called `P.of(int)` now, and `P.of(String)` is beside it."""

    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        self.files = str(self.kb / "dumps")
        rows = SqlDumpCodec().read(str(SHOP))
        for one in (OLD, CALLER, OTHER):
            rows.upsert("node", node(one))
        rows.upsert("edge", {"src": CALLER, "rel": "calls", "dst": OLD, "origin": "extract", "confidence": "heuristic"})
        codec = SqlDumpCodec("sqldump-4")
        codec.write(self.files, rows)
        (self.kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-4"\ncache = "sqlite-cache"\n', encoding="utf-8")
        self.rename(OLD, NEW)

    def rename(self, old: str, new: str) -> None:
        codec = SqlDumpCodec("sqldump-4")
        rows, moved = take_along(codec.load(self.files).rows, Renames({old: new}))
        codec.write(self.files, rows, moved=moved)

    def ran(self, command, *args: str) -> tuple[int, str, str]:  # noqa: ANN001
        return run(command.main, *args, "--kb", str(self.kb))

    def test_a_command_that_reads_takes_a_former_name_and_says_so(self) -> None:
        code, out, err = self.ran(record, "show", "--row", f"node:{OLD}")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"node:{OLD} is called node:{NEW} now", err)
        self.assertIn("P.of", out)
        code, out, err = self.ran(review, "next", "--row-key", f"edge:{CALLER}|calls|{OLD}")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"is called edge:{CALLER}|calls|{NEW} now", err)
        self.assertNotIn("is not in this knowledge base", out)

    def test_a_filter_takes_a_former_name(self) -> None:
        self.assertEqual(self.ran(build)[0], 0)
        code, out, err = self.ran(query, "--type", "function", "--after", OLD)
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{OLD} is called {NEW} now", err)

    def test_a_name_that_two_rows_have_had_lists_them(self) -> None:
        rows = SqlDumpCodec("sqldump-4").load(self.files).rows
        rows.upsert("node", node(OLD))
        SqlDumpCodec("sqldump-4").write(self.files, rows)
        self.rename(OLD, NEWEST)
        code, out, err = self.ran(record, "show", "--row", f"node:{OLD}")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"node:{OLD} can mean more than one row:", err)
        self.assertIn(f"  node:{NEW}", err)
        self.assertIn(f"  node:{NEWEST}", err)

    def test_a_former_name_that_another_row_bears_today_is_said(self) -> None:
        rows = SqlDumpCodec("sqldump-4").load(self.files).rows
        self.assertEqual(find(rows, "fn.s/P.java::P.of"), Found((NEW,), True, (OTHER,)))
        code, out, err = self.ran(record, "show", "--row", f"node:{OLD}")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"others are called node:{OLD} today: node:{OTHER}", err)

    def test_a_command_that_writes_takes_the_one_row_of_a_copied_relation_key(self) -> None:
        code, out, err = self.ran(delete, f"edge:{CALLER}|calls|{OLD}", "--reason", "gone", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"is called edge:{CALLER}|calls|{NEW} now", err)
        self.assertEqual(SqlDumpCodec("sqldump-4").load(self.files).rows.table("edge").count(
            {"src": CALLER, "rel": "calls", "dst": NEW, "origin": "extract", "confidence": "heuristic"}), 0)
        code, out, err = self.ran(restore, f"edge:{CALLER}|calls|{NEW}", "--apply")
        self.assertEqual(code, 0, out + err)

    def test_a_command_that_writes_does_nothing_where_a_name_is_not_clear(self) -> None:
        before = {p.name: p.read_bytes() for p in Path(self.files).glob("*.sql")}
        code, out, err = self.ran(delete, f"node:{OLD}", "--reason", "gone", "--apply")
        self.assertEqual(code, 2, out + err)
        self.assertIn(f"node:{OLD} can mean more than one row, nothing is written:", err)
        for one in (NEW, OTHER):
            self.assertIn(f"uv run scripts/delete.py {quoted(f'node:{one}')} --reason gone --apply --kb", err)
        self.assertEqual({p.name: p.read_bytes() for p in Path(self.files).glob("*.sql")}, before)

    def test_a_deleted_key_is_meant_as_it_is_written(self) -> None:
        rows = SqlDumpCodec("sqldump-4").load(self.files).rows
        rows.upsert("node", node(OLD))
        SqlDumpCodec("sqldump-4").write(self.files, rows)
        self.assertEqual(self.ran(delete, f"node:{OLD}", "--reason", "gone", "--apply")[0], 0)
        code, out, err = self.ran(restore, f"node:{OLD}", "--apply")
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("is called", err)


if __name__ == "__main__":
    unittest.main()
