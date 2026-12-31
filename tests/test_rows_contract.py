"""The port `rows` where no database may be kept on the disk: the contract, and what the SQL files say. All names are invented."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows  # noqa: E402
from tests.living_codec import WikiCodec, of_the_format_before, said_by_files  # noqa: E402
from tests.rows_contract import CLOCK, D, PACK, RowsContract  # noqa: E402


class TestRowsInMemory(RowsContract, unittest.TestCase):
    def codec(self) -> WikiCodec:
        return WikiCodec(clock=CLOCK)

    def today(self) -> WikiCodec:
        """A database that is made anew from the files, whole."""
        return WikiCodec(clock=CLOCK)

    def new_kb(self) -> str:
        """Its files hold the texts, so that a database made from them alone has the same rows."""
        dumps = self.empty_kb()
        of_the_format_before(Path(dumps).parent)
        return dumps

    def empty_kb(self) -> str:
        kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        pack = "packs/code-repo"
        init_kb(LocalFS(ROOT), TomlPackLoader(), self.codec(), CLOCK, kb_dir=str(kb), pack_rel=pack, pack_abs=str(ROOT / pack))
        for path in (kb / "dumps").glob("*.sql"):  # what a pack brings along: the contract begins with nothing
            path.unlink()
        return str(kb / "dumps")

    def stored(self, dump_dir: str) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in sorted(Path(dump_dir).glob("*.sql"))}

    def other_process(self) -> str:
        return "from tests.living_codec import WikiCodec\ncodec = WikiCodec()"

    def test_it_gives_what_the_files_say(self) -> None:
        self.seed()
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        for spoil in (b"", b"a row that no rule allows"):
            path = Path(self.dir) / "node.sql"
            path.write_bytes(path.read_bytes().replace(b"'function'", b"'no-such-type'", 1) if spoil else path.read_bytes())
            files = said_by_files(self.dir)
            with self.subTest(spoil), self.look() as unit:
                self.assertEqual(unit.everything().to_dict(), files.rows.to_dict())
                self.assertEqual((unit.mark(), unit.uids(), unit.times()), (files.fingerprint, files.uids, files.times))
                self.assertEqual((unit.notes(), unit.format_errors()), (files.notes, files.format_errors))
                self.assertEqual((unit.deletions().lines(), bool(unit.refused())), (files.deletions.lines(), bool(spoil)))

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

    def test_the_sources_are_read_alone_also_where_something_was_deleted(self) -> None:
        self.seed()
        with self.look() as unit:
            sources = unit.find("source")
        delete_rows(self.codec(), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        path = Path(self.dir) / "node.sql"
        path.write_bytes(path.read_bytes() + b"no line of ours\n")  # who reads all rows stops here
        with self.look("source") as unit:
            self.assertEqual(unit.find("source"), sources)
            self.assertEqual(unit.deletions().keys(), {f"node:{D}"})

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


if __name__ == "__main__":
    unittest.main()
