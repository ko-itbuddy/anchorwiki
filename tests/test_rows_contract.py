"""The port `rows` served from the SQL files: the contract, and what only files can show. All names are invented."""

from __future__ import annotations

import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.codec.staged import Staged  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.state_lock import state_lock  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.application.gateway import init_kb  # noqa: E402
from kagkit.application.removal_uc import delete_rows  # noqa: E402
from kagkit.domain.removal import Deletions  # noqa: E402
from kagkit.ports.rows import Why  # noqa: E402
from tests.rows_contract import CLOCK, D, PACK, RowsContract, concept, node  # noqa: E402


class TestRowsFromFiles(RowsContract, unittest.TestCase):
    def codec(self) -> SqlDumpCodec:
        return SqlDumpCodec("sqldump-4", clock=CLOCK, first=RowsFirst(lambda: None, PACK))  # with the rules, as the program writes

    def today(self) -> SqlDumpCodec:
        return self.codec()

    def new_kb(self) -> str:
        kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        pack = "packs/code-repo"
        init_kb(LocalFS(ROOT), TomlPackLoader(), self.codec(), CLOCK, kb_dir=str(kb), pack_rel=pack, pack_abs=str(ROOT / pack), codec_name="sqldump-4")
        for path in (kb / "dumps").glob("*.sql"):  # what a pack brings along: the contract begins with nothing
            path.unlink()
        return str(kb / "dumps")

    def stored(self, dump_dir: str) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(Path(dump_dir).glob("*.sql"))}

    def other_process(self) -> str:
        return ("from kagkit.adapters.codec.sqldump import SqlDumpCodec\n"
                "codec = SqlDumpCodec('sqldump-4')")

    def units(self) -> Iterator[tuple[str, Any]]:
        yield "files", self.codec()
        yield "batch", Staged(self.codec(), self.dir)

    def test_a_batch_refuses_what_it_cannot_carry(self) -> None:
        self.seed()
        before, codec, key = self.stored(self.dir), self.codec(), f"node:{D}"
        with codec.locked(self.dir):
            batch = Staged(codec, self.dir)
            for why in (Why(moved={key: [key]}), Why(restored={key: (None, None)}), Why(deletions=Deletions([]))):
                with batch.change(self.dir) as unit:
                    unit.put("node", [node("fn.app/batch.py::run")])
                    with self.assertRaisesRegex(RuntimeError, "a batch cannot carry"):
                        unit.keep(why)
            with batch.change(self.dir) as unit:  # nothing that moved: nothing to carry
                self.assertEqual(unit.keep(Why(moved={})), ())
            self.assertEqual(batch.commit(), ())
        self.assertEqual(self.stored(self.dir), before)

    def test_a_row_that_a_merge_brought_back_is_hidden(self) -> None:
        self.seed()
        folder = Path(self.dir)
        before: dict[str, Any] = {name: (folder / name).read_bytes() for name in ("node.sql", "evidence.sql")}
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        for name, content in before.items():  # as after two branches were joined: the line of the deletion and the row
            (folder / name).write_bytes(content)
        for tables in ((), ("node",), ("evidence",)):
            with self.subTest(tables=tables), self.look(*tables) as unit:
                for table in tables or ("node", "evidence"):
                    self.assertFalse([row for row in unit.find(table) if D in str(row)], table)

    def test_a_fault_of_the_form_is_told(self) -> None:
        self.seed()
        path = Path(self.dir) / "node.sql"
        path.write_bytes(path.read_bytes().rstrip(b"\n"))
        with self.look() as unit:
            self.assertEqual(unit.format_errors(), ["node.sql: missing trailing newline"])

    def test_no_change_while_the_files_are_held_for_reading(self) -> None:
        with state_lock(Path(self.dir).resolve().parent, shared=True):
            with self.assertRaises(RuntimeError), self.change():
                pass

    def test_a_batch_serves_the_port_and_writes_at_its_end(self) -> None:
        self.seed()
        before, codec = self.stored(self.dir), self.codec()
        with codec.locked(self.dir):
            batch = Staged(codec, self.dir)
            with batch.change(self.dir) as unit:
                unit.put("node", [node("fn.app/batch.py::run")])
                self.assertEqual(unit.keep(), ())
            with batch.look(self.dir, "node") as unit:
                self.assertEqual(len(unit.find("node")), 4)
            with batch.look(self.dir) as unit:
                self.assertEqual(unit.deletions().keys(), frozenset())
            self.assertEqual(self.stored(self.dir), before)
            with batch.change(self.dir) as unit:
                unit.put("concept", [concept("late")])
                unit.keep()
            self.assertEqual(batch.commit(), ())
        self.assertEqual((self.got("node", ("fn.app/batch.py::run",))["id"], self.got("concept", ("late",))), ("fn.app/batch.py::run", concept("late")))


if __name__ == "__main__":
    unittest.main()
