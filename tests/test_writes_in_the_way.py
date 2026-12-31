"""Writes that git, a hand or another program gets in the way of. All names are invented."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.codec import journal  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from tests.rows_contract import CLOCK, SEED, evidence, node  # noqa: E402

NEW = "fn.app/ended.py::run"


class Killed(BaseException):
    pass


class _Wiki(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "kb"
        self.files, self.journal = self.kb / "dumps", self.kb / ".state" / "dumps-journal"
        self.files.mkdir(parents=True)
        self.codec = WikiCodec(clock=CLOCK)
        with self.codec.change(str(self.files)) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())
        # The write that waits is this machine's: as when the user has accepted it.
        self.enterContext(mock.patch.object(journal, "refuse_unknown_journal"))

    def write(self) -> None:
        """Changes node.sql, evidence.sql and row_time.sql."""
        with self.codec.change(str(self.files)) as unit:
            unit.put("node", [node(NEW)])
            unit.put("evidence", [evidence(f"node:{NEW}")])
            self.assertEqual(unit.keep(), ())

    def bytes(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in self.files.glob("*.sql")}

    def read(self) -> set[str]:
        return {row["id"] for row in self.codec.load(str(self.files)).rows.table("node")}


class TheJournalLeftBehindTest(_Wiki):
    def killed_after_the_mark(self) -> None:
        real = journal._recover

        def dies(base: Path, tables: tuple[str, ...], *, own: bool = False) -> None:
            if own:
                raise Killed
            real(base, tables, own=own)

        with mock.patch.object(journal, "_recover", dies), self.assertRaises(Killed):
            self.write()

    def pulled(self) -> None:
        path = self.files / "node.sql"
        path.write_bytes(path.read_bytes().replace(b"'run'", b"'pulled'", 1))

    def refused(self, telling: str) -> None:
        """Nothing moves, the journal stays, and reading and writing both tell why."""
        files, waiting = self.bytes(), sorted(self.journal.iterdir())
        for command in (self.read, self.write):
            with self.assertRaisesRegex(ValueError, telling):
                command()
        self.assertEqual((self.bytes(), sorted(self.journal.iterdir())), (files, waiting))

    def test_a_file_that_changed_since_is_not_written_over(self) -> None:
        self.killed_after_the_mark()
        self.pulled()
        self.refused(r"node\.sql .*changed after a write was stopped.*delete the folder")

    def test_a_staged_file_that_is_gone_is_told(self) -> None:
        self.killed_after_the_mark()
        (self.journal / "node.sql").unlink()
        self.refused(r"node\.sql .*staged copy is gone")

    def test_a_write_that_nobody_disturbed_is_finished_whatever_the_line_ends_are(self) -> None:
        self.killed_after_the_mark()
        path = self.files / "node.sql"
        path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        self.assertIn(NEW, self.read())
        self.assertFalse(self.journal.exists())

    def test_a_journal_of_the_program_before_is_finished_as_before(self) -> None:
        self.killed_after_the_mark()
        names = [line.split()[0] for line in (self.journal / "COMMIT").read_text(encoding="utf-8").splitlines()]
        (self.journal / "COMMIT").write_text("\n".join(names), encoding="utf-8")
        self.pulled()
        self.assertIn(NEW, self.read())
        self.assertFalse(self.journal.exists())


class AFileThatIsGoneTest(_Wiki):
    def git(self, *args: str) -> None:
        who = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *who, *args], cwd=self.kb, check=True, capture_output=True)

    def committed(self) -> None:
        (self.kb / ".gitignore").write_text(".state/\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-qm", "wiki")

    def assert_refused(self, name: str) -> None:
        files = self.bytes()
        for command in (self.read, self.write, lambda: self.codec.fingerprint(str(self.files)),
                        lambda: self.codec.look(str(self.files), "node").__enter__()):
            with self.assertRaisesRegex(ValueError, f"{name} is not there"):
                command()
        self.assertEqual(self.bytes(), files)

    def without(self, names: tuple[str, ...]) -> None:
        for name in names:
            with self.subTest(name):
                path = self.files / name
                content = path.read_bytes()
                path.unlink()
                self.assert_refused(name)
                path.write_bytes(content)

    def test_a_file_that_git_holds(self) -> None:
        self.committed()
        self.without(("review.sql", "node.sql"))

    def test_the_folder_of_the_files_that_git_holds(self) -> None:
        self.committed()
        os.replace(self.files, self.kb.parent / "away")
        with self.assertRaisesRegex(ValueError, "is not there although git holds it"):
            self.read()

    def test_a_file_that_git_was_told_to_remove(self) -> None:
        self.committed()
        self.git("rm", "-q", str(Path("dumps") / "review.sql"))
        self.assertEqual(len(self.read()), 3)

    def test_without_git_a_file_whose_rows_others_name(self) -> None:
        self.without(("node.sql", "source.sql", "chunk.sql", "concept.sql"))

    def test_without_git_a_file_that_nothing_names_is_as_it_was(self) -> None:
        for path in self.files.glob("*.sql"):
            if path.name != "node.sql" and not (path.name.startswith("node_") and path.name != "node_concept.sql"):
                path.unlink()
        self.assertEqual(len(WikiCodec(clock=CLOCK).read(str(self.files)).table("node")), 3)
        with self.assertRaisesRegex(ValueError, "had rows when it was read last"):  # a database that read them knows better
            self.read()

    def test_no_write_while_git_writes(self) -> None:
        self.committed()
        lock, files = self.kb / ".git" / "index.lock", self.bytes()
        lock.touch()
        with self.assertRaisesRegex(ValueError, "git is writing.*run this again"):
            self.write()
        self.assertEqual((self.bytes(), self.journal.exists()), (files, False))
        self.assertEqual(len(self.read()), 3)
        (self.files / "node.sql").unlink()  # as git does before it writes the file anew
        with self.assertRaisesRegex(ValueError, "git is writing.*run this again"):
            self.read()
        (self.files / "node.sql").write_bytes(files["node.sql"])
        lock.unlink()
        self.write()


class AFileThatAnotherProgramHoldsTest(_Wiki):
    def held(self, times: int) -> Any:
        """The second file of the write cannot be replaced, so many times."""
        real, moves = os.replace, []

        def replace(source: Path, target: Path) -> None:
            if Path(source).parent.name == "dumps-journal" and Path(target).parent.name == "dumps":
                moves.append(Path(target).name)
                if len(set(moves)) == 2 and moves.count(moves[-1]) <= times:
                    raise PermissionError(13, "the file is in use")
            real(source, target)

        return mock.patch.object(journal.os, "replace", replace)

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch("time.sleep"))  # no test waits

    def test_it_is_let_go_soon(self) -> None:
        with self.held(3):
            self.write()
        self.assertEqual(len(self.read()), 4)
        self.assertFalse(self.journal.exists())

    def test_it_is_not_let_go(self) -> None:
        with self.held(1000), self.assertRaisesRegex(ValueError, "the write is kept and the next command finishes it"):
            self.write()
        self.assertTrue((self.journal / "COMMIT").is_file())
        self.assertIn(NEW, self.read())
        self.assertFalse(self.journal.exists())


if __name__ == "__main__":
    unittest.main()
