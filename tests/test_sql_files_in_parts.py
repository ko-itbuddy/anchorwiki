"""The files of a large table lie in parts: read, written, stopped half way, joined by git, looked up in the history."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.codec import compression, journal, settled, sqldump  # noqa: E402
from gungye_wiki.adapters.codec.on_disk import files_in  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec, files_apart, parse_line  # noqa: E402
from gungye_wiki.adapters.codec.with_git import merge_is_open  # noqa: E402
from gungye_wiki.adapters.peer_folder import read_folder  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import content_hash, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from gungye_wiki.adapters.vcs.state_folder import journal_question  # noqa: E402
from gungye_wiki.application import move_format_uc  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, purge_rows, restore_rows  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, DumpFormatError, Rows  # noqa: E402
from gungye_wiki.domain.peers import ListedKB  # noqa: E402
from gungye_wiki.domain.redaction import stored_values  # noqa: E402
from gungye_wiki.domain.row_time import with_merge_attributes  # noqa: E402
from gungye_wiki.domain.table_files import digits_of, fault, name_of, names_of, path_of, table_of  # noqa: E402
from gungye_wiki.domain.table_parts import divided, laid_out  # noqa: E402
from tests.living_codec import said_by_files  # noqa: E402
from tests.old_form import git  # noqa: E402
from tests.rows_contract import CLOCK  # noqa: E402
from tests.test_living_database import PACK, invented  # noqa: E402
from tests.test_local_text import NODES, PASSAGES, without_texts  # noqa: E402
from tests.test_move_format import _Wiki  # noqa: E402
from tests.test_no_text_in_files import Computer  # noqa: E402

FORM = "sqldump-5"
MORE = {f"n{n}": (f"n{n}", "") for n in range(20)}


def wiki() -> Rows:
    rows = invented(NODES | MORE, PASSAGES)
    for name in ("a", "b", "n1", "n2"):
        for seq in (1, 2):
            rows.upsert("evidence", {"row_key": f"node:fn.{name}", "seq": seq, "kind": "code", "source": "s",
                                     "locator_json": f'{{"path":"{name}{seq}.py"}}', "anchor_json": "{}"})
    return rows


def divide(folder: Path, table: str, digits: int) -> None:
    """By hand, without the code that writes."""
    old = [path for name, path in files_in(folder).items() if table_of(name) == table]
    lines = [line for path in old for line in path.read_text(encoding="utf-8").split("\n") if line]
    for path in old:
        path.unlink()
    for name, some in divided(table, sorted(((parse_line(line, table), line) for line in lines), key=lambda x: x[1]), digits).items():
        place = folder / path_of(name)
        place.parent.mkdir(exist_ok=True)
        place.write_bytes("".join(f"{line}\n" for line in some).encode("utf-8"))


def said(rows: Rows) -> dict[str, object]:
    """What the files say of the rows: no text of a passage."""
    return without_texts(rows).to_dict()


def long_ago(folder: Path) -> None:
    """A file that was just written is read once more."""
    for path in files_in(folder).values():
        os.utime(path, (1_700_000_000.5, 1_700_000_000.5))


def with_lines(folder: Path, table: str) -> list[Path]:
    return [path for name, path in files_in(folder).items() if table_of(name) == table and path.stat().st_size]


@contextmanager
def opened() -> Iterator[list[str]]:
    """The names of the SQL files that are read in the block."""
    names: list[str] = []
    read = compression.read_dump_with_mode

    def noted(path: Path, cap: int = compression.MAX_DUMP_BYTES) -> tuple[bytes, str]:
        if path.suffix == ".sql":
            names.append(path.relative_to(path.parents[1]).as_posix())
        return read(path, cap)

    with mock.patch.object(compression, "read_dump_with_mode", noted):
        yield names


class PartsCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.enterContext(mock.patch.object(journal.os, "fsync"))  # no test here cuts the power
        self.here = Computer(self.home / "a", self.files)
        self.here.become(wiki())

    def there(self) -> Computer:
        """Another computer, which has not seen these files."""
        return Computer(Path(tempfile.mkdtemp(dir=self.home)), self.files)

    def change(self, name: str = "a", summary: str = "another") -> None:
        with self.here.codec.change(str(self.files)) as unit:
            unit.put("node", [{**unit.get("node", (f"fn.{name}",)), "summary": summary}])
            self.assertEqual(unit.keep(), ())

    def errors(self) -> list[str]:
        return SqlDumpCodec(FORM).check_format(str(self.files))

    def assertStops(self, *words: str) -> None:  # noqa: N802 - as those of unittest
        """Every way to read these files stops and says so."""
        for read in (self.here.rows, self.there().rows, lambda: said_by_files(str(self.files), FORM)):
            with self.assertRaises(ValueError) as told:
                read()
            for word in words:
                self.assertIn(word, str(told.exception))
        self.assertIn(words[0], " ".join(self.errors()))


class NamesTest(unittest.TestCase):
    def test_a_name_and_its_place(self) -> None:
        for name, table, digits in (("node", "node", 0), ("node/0", "node", 1), ("node/ff", "node", 2)):
            self.assertEqual((name_of(path_of(name)), table_of(name), digits_of(name)), (name, table, digits))
        for path in ("old/node.sql", "node/0/1.sql", "node/0F.sql", "node/000.sql", "node/.sql", "node/0.txt", "kb.toml"):
            self.assertIsNone(name_of(path), path)
        self.assertEqual([len(names_of("node", digits)) for digits in (0, 1, 2)], [1, 16, 256])


class ReadingTest(PartsCase):
    def test_the_same_rows_however_they_are_divided(self) -> None:
        rows, texts = self.here.rows(), self.here.texts()
        before = said_by_files(str(self.files), FORM)
        for digits in (1, 2, 1):
            for table in ("evidence", "node", "chunk", "row_time"):
                divide(self.files, table, digits)
            with self.subTest(digits):
                self.assertEqual(self.here.bring_up(), "whole")
                self.assertEqual((self.here.rows().to_dict(), self.here.texts()), (rows.to_dict(), texts))
                self.assertEqual(self.here.bring_up(), "same")
                now = said_by_files(str(self.files), FORM)
                self.assertEqual((now.rows.to_dict(), now.uids, now.times), (before.rows.to_dict(), before.uids, before.times))
                self.assertEqual((self.errors(), sorted(row["id"] for row in files_apart(self.files.parent).rows("node")["node"])), ([], [row["id"] for row in rows.table("node")]))

    def test_a_changed_part_alone_is_read(self) -> None:
        divide(self.files, "node", 1)
        long_ago(self.files)
        self.here.bring_up()
        part = with_lines(self.files, "node")[0]
        part.write_bytes(part.read_bytes().replace(b"''", b"'new'", 1))
        with opened() as names:
            self.assertEqual(self.here.bring_up(), "changed")
        self.assertEqual(names, [f"node/{part.name}"])
        self.assertEqual(said(self.here.rows()), said(self.there().rows()))

    def test_what_is_no_whole_table(self) -> None:
        whole = (self.files / "evidence.sql").read_bytes()
        divide(self.files, "evidence", 1)
        self.here.bring_up()
        part = self.files / "evidence" / "7.sql"
        kept = part.read_bytes()
        part.unlink()
        self.assertStops("evidence/7.sql is not there")
        with self.assertRaisesRegex(ValueError, "evidence/7.sql is not there"):
            files_apart(self.files.parent)
        part.write_bytes(kept)
        (self.files / "evidence.sql").write_bytes(whole)
        self.assertStops("evidence is there twice", "evidence.sql", "evidence/0.sql", "No merge is open")
        (self.files / "evidence.sql").unlink()
        (self.files / "evidence" / "0a.sql").write_bytes(b"")
        self.assertStops("evidence is there twice", "evidence/0.sql", "evidence/0a.sql")
        (self.files / "evidence" / "0a.sql").unlink()
        self.assertEqual(self.errors(), [])

    def test_a_row_in_another_part_than_its_own(self) -> None:
        divide(self.files, "node", 1)
        self.here.bring_up()
        one, other = with_lines(self.files, "node")[:2]
        moved = one.read_bytes().splitlines(keepends=True)[0]
        one.write_bytes(one.read_bytes().removeprefix(moved))
        other.write_bytes(b"".join(sorted([moved, *other.read_bytes().splitlines(keepends=True)])))
        self.assertStops(f"the row belongs in node/{one.name}", f"node/{other.name}:")

    def test_the_present_format_has_no_parts(self) -> None:
        old, folder = Computer(self.home / "c", self.home / "old", "sqldump-4"), self.home / "old"
        old.become(wiki())
        divide(folder, "node", 1)
        for read in (old.rows, lambda: said_by_files(str(folder), "sqldump-4")):
            with self.assertRaisesRegex(DumpFormatError, "node/0.sql is a part of a table, and kb.toml names the format sqldump-4"):
                read()

    def test_a_copy_in_a_folder_below_is_no_part_and_a_link_is_refused(self) -> None:
        rows = self.here.rows()
        shutil.copytree(self.files, self.home / "copy")
        shutil.move(self.home / "copy", self.files / "old")
        self.assertEqual(said(self.there().rows()), said(rows))
        divide(self.files, "node", 1)
        shutil.move(self.files / "node", self.home / "elsewhere")
        try:
            (self.files / "node").symlink_to(self.home / "elsewhere", target_is_directory=True)
        except OSError:  # Windows lets not everybody make one
            self.skipTest("no links here")
        self.assertRaisesRegex(ValueError, "node is a link", self.there().rows)

    def test_a_folder_that_is_just_being_deleted_is_no_link(self) -> None:
        divide(self.files, "node", 1)
        real, left = Path.resolve, [0]

        def resolve(path: Path, strict: bool = False) -> Path:
            if path.name == "node" and left[0]:
                left[0] -= 1
                return self.home / "elsewhere"
            return real(path, strict)

        with mock.patch.object(Path, "resolve", resolve):
            left[0] = 2
            self.assertIn("node/0", files_in(self.files))
            left[0] = 1000
            self.assertRaisesRegex(ValueError, "node is a link", files_in, self.files)

    def test_a_waiting_file_that_is_just_being_deleted_is_looked_at_again(self) -> None:
        waits = self.files.parent / ".state" / "dumps-journal"
        waits.mkdir(parents=True, exist_ok=True)
        (waits / "COMMIT").write_text("node", encoding="utf-8")
        (waits / "node.sql").write_bytes((self.files / "node.sql").read_bytes())
        read, left = sqldump._read_dump, [2]

        def refused(path: Path) -> bytes:
            if path.parent == waits and left[0]:
                left[0] -= 1
                raise PermissionError(13, "being deleted")
            return read(path)

        with mock.patch.object(sqldump, "_read_dump", refused), mock.patch.object(settled.time, "sleep"):
            self.assertEqual(list(files_apart(self.files.parent).waiting), ["node"])

    def test_what_is_there_twice_while_a_write_waits_is_no_fault(self) -> None:
        """The new files are in place, the old one goes last."""
        rows = sorted(row["id"] for row in self.here.rows().table("node"))
        before = (self.files / "node.sql").read_bytes()
        divide(self.files, "node", 1)
        (self.files / "node.sql").write_bytes(before)
        self.assertRaisesRegex(ValueError, "node is there twice.*No merge is open in git", files_apart, self.files.parent)
        waits = self.files.parent / ".state" / "dumps-journal"
        waits.mkdir(parents=True, exist_ok=True)
        (waits / "COMMIT").write_text("node", encoding="utf-8")
        self.assertEqual(sorted({row["id"] for row in files_apart(self.files.parent).rows("node")["node"]}), rows)

    def test_a_merge_is_named_only_where_one_is_open(self) -> None:
        names = ("node", *names_of("node", 1))
        self.assertIn("migrate.py --merge", fault("node", names, FORM, merging=True))
        self.assertNotIn("migrate.py", fault("node", names, FORM))
        (self.home / ".git").mkdir()
        self.assertFalse(merge_is_open(self.files))
        (self.home / ".git" / "MERGE_HEAD").write_text("0" * 40, encoding="ascii")
        self.assertTrue(merge_is_open(self.files))

    def test_two_branches_joined(self) -> None:
        """Git joins each part by itself; what both sides brought is settled as in one file."""
        divide(self.files, "evidence", 1)
        self.here.bring_up()
        part = with_lines(self.files, "evidence")[0]
        lines = part.read_bytes().splitlines(keepends=True)
        part.write_bytes(b"".join([*lines, lines[0]]))  # out of order, and one stands there twice
        self.assertEqual(said(self.here.rows()), said(self.there().rows()))
        self.assertIn(f"evidence/{part.name}:{len(lines) + 1}: this row stands in an earlier line too", " ".join(self.errors()))

    def test_a_message_names_the_part_and_its_line(self) -> None:
        rows = self.here.rows()
        rows.upsert("node", {**rows.table("node")[5], "summary": "-----BEGIN RSA PRIVATE" + " KEY-----"})
        self.assertEqual([place.split(" ")[0] for place in stored_values(rows)], ["dumps/node.sql:6"])
        found, (place,) = divided("node", ((row, row["id"]) for row in rows.table("node")), 1), stored_values(rows, digits={"node": 1})
        name, _, line = place.split(" ")[0].removeprefix("dumps/").partition(".sql:")
        self.assertEqual(found[name][int(line) - 1], rows.table("node")[5]["id"])

    def test_a_wiki_of_somebody_else(self) -> None:
        (self.files.parent / "kb.toml").write_text(f'codec = "{FORM}"\n[kb]\nid = "0f8fad5bd9cb469fa16570867728950e"\n', encoding="utf-8")
        entry = ListedKB("other", str(self.files.parent), "0f8fad5bd9cb469fa16570867728950e")
        before = read_folder(entry)
        self.assertEqual((before.peer.problem, len(before.items)), ("", len(NODES | MORE)))
        for table in ("node", "evidence"):
            divide(self.files, table, 1)
        now = read_folder(entry)
        self.assertEqual((now.peer.problem, dict(now.items)), ("", dict(before.items)))
        gone, content = self.files / "node" / "3.sql", (self.files / "node" / "3.sql").read_bytes()
        gone.unlink()
        self.assertIn("node/3.sql is not there", read_folder(entry).peer.problem)
        with mock.patch.object(settled.time, "sleep", lambda _: gone.write_bytes(content)):  # a write brings it
            self.assertEqual(read_folder(entry).peer.problem, "")


class SettledTest(unittest.TestCase):
    def read(self, moments: list[tuple[bool, str]], found: list[str], looks: int = 9) -> tuple[str, int]:
        """What comes out, and how often it was read. An answer that begins with "no" is a fault; the last of each list stays."""
        def of(items: list[Any]) -> Any:
            return items.pop(0) if len(items) > 1 else items[0]

        reads = []

        def read(_: Any) -> str:
            reads.append(of(found))
            if reads[-1].startswith("no"):
                raise FileNotFoundError(reads[-1])
            return reads[-1]

        with mock.patch.object(settled.time, "sleep"):
            try:
                said = settled.settled(lambda: settled.Moment(*of(moments)), read, (FileNotFoundError,), looks=looks, pause=0)
            except (FileNotFoundError, settled.Unsettled) as exc:
                said = f"{type(exc).__name__} {getattr(exc, 'waits', exc)}"
        return said, len(reads)

    def test_when_a_fault_counts(self) -> None:
        rest, waits = (False, "a"), (True, "a")
        for what, moments, found, told in (
            ("nothing goes on", [rest], ["rows"], ("rows", 1)),
            ("a write was stopped and what waits is read too", [waits], ["rows"], ("rows", 1)),
            ("the files changed while they were read", [rest, (False, "b")], ["half", "rows"], ("rows", 2)),
            ("a file was gone for a moment", [rest, (False, "b")], ["no file", "rows"], ("rows", 2)),
            ("the same files, and one could not be read for a moment", [rest], ["no file", "no file", "rows"], ("rows", 3)),
            ("it stays", [rest], ["no file"], ("FileNotFoundError no file", 3)),
            ("a write waits for ever", [waits], ["no file"], ("Unsettled True", 9)),
            ("other files in every look", [(False, str(n)) for n in range(99)], ["no file"], ("Unsettled False", 9)),
        ):
            with self.subTest(what):
                self.assertEqual(self.read(list(moments), list(found)), told)


def limit(size: int) -> Any:
    return mock.patch("gungye_wiki.domain.table_parts.LIMIT", size)


SMALL = 1500  # bytes: nodes and times pass it, sources and passages do not


class SizesTest(unittest.TestCase):
    ROWS = [({"id": f"n{n}"}, "x" * 99) for n in range(64)]  # 100 bytes for each

    def digits(self, now: int, size: int, form: str = FORM) -> int:
        with limit(size):
            return digits_of(next(iter(laid_out("node", self.ROWS, now, form))))

    def test_when_a_table_is_divided_and_when_it_comes_together_again(self) -> None:
        self.assertEqual([self.digits(0, size) for size in (6400, 6399, 1000, 300)], [0, 1, 1, 2])
        self.assertEqual([self.digits(1, size) for size in (6400, 25600, 25604, 300)], [1, 1, 0, 2])
        self.assertEqual([self.digits(2, size) for size in (6400, 25600, 25604, 10)], [2, 2, 0, 2])
        self.assertEqual(self.digits(0, 10, "sqldump-4"), 0)


class WritingTest(PartsCase):
    def contents(self) -> dict[str, bytes]:
        return {name: path.read_bytes() for name, path in files_in(self.files).items()}

    def hash(self) -> str:
        with self.here.database.reading() as conn:
            return content_hash(conn)

    def test_one_file_becomes_many_and_the_other_way_round(self) -> None:
        self.change()
        rows, texts, content, before = self.here.rows(), self.here.texts(), self.hash(), self.contents()
        with limit(SMALL):
            self.change("b", "one more")
            self.change("b", "two")
            self.assertEqual(self.errors(), [])
            self.assertEqual({name for name in self.contents() if "/" not in name} & {"node", "row_time"}, set())
            self.assertEqual(len([name for name in self.contents() if table_of(name) == "node"]), 16)
            self.assertEqual((self.here.rows().to_dict(), self.here.texts(), self.hash()), (rows.to_dict(), texts, content))
            self.assertEqual((said(self.there().rows()), self.here.bring_up()), (said(rows), "same"))
        self.change("b", "one more")
        self.change("b", "two")
        after = self.contents()
        self.assertEqual({name: data for name, data in after.items() if name != "row_time"}, {name: data for name, data in before.items() if name != "row_time"})
        self.assertFalse((self.files / "node").exists())

    def test_one_changed_row_opens_and_writes_one_part_of_a_table(self) -> None:
        with limit(SMALL):
            self.change()
            long_ago(self.files)
            self.here.bring_up()
            before = self.contents()
            with opened() as names:
                self.change("n1")
            after = self.contents()
            self.assertEqual(after.keys(), before.keys())
            changed = [name for name in after if after[name] != before[name]]
            self.assertEqual(sorted(map(table_of, changed)), ["node", "row_time"])
            self.assertEqual({name for name in names if not name.startswith("dumps-journal")}, set(), "the database knows the others")
            long_ago(self.files)
            there = self.there()
            there.bring_up()
            for name in changed:  # as a pull does it
                (self.files / path_of(name)).write_bytes(before[name])
            with opened() as names:
                self.assertEqual(there.bring_up(), "changed")
            self.assertEqual(sorted(names), sorted(map(path_of, changed)))

    def test_a_new_row_moves_no_other(self) -> None:
        with limit(SMALL):
            self.change()
            before = self.contents()
            with self.here.codec.change(str(self.files)) as unit:
                unit.put("node", [{**unit.get("node", ("fn.a",)), "id": "fn.a0", "summary": ""}])
                self.assertEqual(unit.keep(), ())
            changed = {name for name, data in self.contents().items() if data != before[name]}
            self.assertEqual(Counter(map(table_of, changed)), {"node": 1, "row_time": 1})

    def test_deleted_restored_and_purged(self) -> None:
        key, word = "node:fn.a", b"apply_coupon"
        with limit(700):
            self.change()
            rows = self.here.rows()
            args = (self.here.codec, str(self.files), PACK, CLOCK, [key])
            self.assertTrue(delete_rows(*args, reason="nothing calls it", apply=True).ok)
            self.assertEqual({table_of(name) for name, data in self.contents().items() if word in data}, {"deleted_row"})
            self.assertGreater(len([name for name in self.contents() if table_of(name) == "deleted_row"]), 1)
            self.assertIsNone(self.there().rows().get("node", ("fn.a",)))
            self.assertTrue(restore_rows(*args, faults_of, apply=True).ok)
            self.assertEqual((said(self.here.rows()), said(self.there().rows()), self.errors()), (said(rows), said(rows), []))
            self.assertTrue(delete_rows(*args, reason="nothing calls it", apply=True).ok)
            self.assertTrue(purge_rows(self.here.codec, str(self.files), CLOCK, [key], apply=True).ok)
            self.assertEqual([name for name, data in self.contents().items() if word in data], [])
            self.assertEqual((self.errors(), self.here.bring_up()), ([], "same"))

    def stopped_at(self, step: int) -> bool:
        """A write that is ended before the file of this number has come to its place, or has gone. False: it has not so many."""
        left, act = step, journal._insist

        def insist(target: Path, does: Any) -> None:
            nonlocal left
            if not left:
                raise KeyboardInterrupt
            left -= 1
            act(target, does)

        with mock.patch.object(journal, "_insist", insist), limit(self.size):
            try:
                self.change("b", "stopped")
            except KeyboardInterrupt:
                return True
        return False

    def test_stopped_before_the_first_file_came(self) -> None:
        self.stopped_half_way(SMALL, 0)

    def test_stopped_after_some_files_came(self) -> None:
        self.stopped_half_way(SMALL, 5)

    def test_stopped_before_the_first_old_file_went(self) -> None:
        self.stopped_half_way(SMALL, 32)

    def test_stopped_before_the_last_old_file_went(self) -> None:
        self.stopped_half_way(SMALL, 33)

    def test_stopped_on_the_way_back(self) -> None:
        self.stopped_half_way(100_000, 3)

    def stopped_half_way(self, size: int, step: int) -> None:
        self.enterContext(mock.patch.object(journal, "refuse_unknown_journal"))  # as when the user has accepted what waits
        self.size = size
        with limit(100_000 if size == SMALL else SMALL):
            self.change("b", "before")
        self.assertTrue(self.stopped_at(step))
        waits, aside = self.files.parent / ".state" / "dumps-journal", self.home / "aside"
        waits.rename(aside)
        try:  # nobody takes a mixture for a whole table
            seen = said_by_files(str(self.files), FORM).rows.get("node", ("fn.b",))
            self.assertEqual((step, seen["summary"]), (0, "before"))
        except ValueError as exc:
            self.assertRegex(str(exc), "is there twice|is not there")
        aside.rename(waits)
        with limit(size):
            self.assertEqual(self.here.rows().get("node", ("fn.b",))["summary"], "stopped")
        self.assertEqual((self.errors(), waits.exists()), ([], False))

    def test_a_file_that_changed_while_a_write_waited(self) -> None:
        self.enterContext(mock.patch.object(journal, "refuse_unknown_journal"))
        self.size = SMALL
        self.assertTrue(self.stopped_at(17))
        whole = next(path for path in (self.files / "node.sql", self.files / "row_time.sql") if path.exists())
        kept = whole.read_bytes()
        whole.write_bytes(kept + b"\n")
        with self.assertRaisesRegex(ValueError, f"{whole.name} changed after a write was stopped"):
            self.here.rows()
        self.assertIn(whole.stem, journal_question(self.files.parent).why)
        whole.write_bytes(kept)
        self.assertEqual((len(self.here.rows().table("node")), whole.exists()), (len(NODES | MORE), False))

    def test_a_folder_that_is_a_link_is_not_written_through(self) -> None:
        elsewhere = self.home / "elsewhere"
        elsewhere.mkdir()
        try:
            (self.files / "node").symlink_to(elsewhere, target_is_directory=True)
        except OSError:  # Windows lets not everybody make one
            self.skipTest("no links here")
        before = {name: data for name, data in self.contents().items()}
        with limit(SMALL), self.assertRaisesRegex(ValueError, "node is a link"):
            self.change()
        self.assertEqual((list(elsewhere.iterdir()), self.contents()), ([], before))
        self.assertFalse((self.files.parent / ".state" / "dumps-journal").exists())


class MoveTest(_Wiki):
    def test_an_older_wiki_moves_straight_into_parts(self) -> None:
        old = {path.stem: path.read_text(encoding="utf-8").splitlines() for path in (self.kb / "dumps").glob("*.sql")}
        with limit(200), mock.patch.object(move_format_uc, "set_codec", side_effect=OSError("broken off")):
            self.assertEqual(self.move()[0], 1)  # the files are exchanged, kb.toml is not written
        with limit(200):
            code, out, err = self.move()
        self.assertEqual((code, err), (0, ""), out)
        names = files_in(self.kb / "dumps")
        self.assertEqual({table_of(name) for name in names if "/" in name} & {"node", "evidence", "row_time"}, {"node", "evidence", "row_time"})
        state = said_by_files(str(self.kb / "dumps"))
        self.assertEqual({table: len(old[table]) for table in ("node", "edge")}, {table: len(state.rows.table(table)) for table in ("node", "edge")})
        self.assertEqual(sum(len(path.read_bytes().splitlines()) for name, path in names.items() if table_of(name) == "row_time"), len(old["row_time"]))
        self.assertEqual(SqlDumpCodec(DEFAULT_FORMAT).check_format(str(self.kb / "dumps")), [])


class HistoryTest(PartsCase):
    def commit(self, who: str) -> None:
        git(self.files.parent, "add", "-A", "dumps")
        subprocess.check_call(["git", "-c", f"user.name={who}", "-c", "user.email=x@example.invalid", "commit", "-qm", who], cwd=self.files.parent)

    def test_git_joins_the_parts_that_two_branches_added_to(self) -> None:
        folder = self.files.parent
        (self.files / ".gitattributes").write_text(with_merge_attributes("", FORM), encoding="utf-8")
        git(folder, "init", "-q", "-b", "main")
        with limit(SMALL):
            self.change("b", "")
            self.commit("first")
            for branch, name in (("other", "b"), ("main", "n1")):
                git(folder, "checkout", "-q", *(["-b"] if branch == "other" else []), branch)
                self.change(name, branch)
                self.commit(branch)
            git(folder, "-c", "user.name=a", "-c", "user.email=a@example.invalid", "merge", "-q", "--no-edit", "other")
            nodes = self.here.rows()
            self.assertEqual([nodes.get("node", (f"fn.{name}",))["summary"] for name in ("b", "n1")], ["other", "main"])
            self.assertEqual(self.errors(), [])

    def test_the_lines_that_git_joins_by_are_those_of_the_format(self) -> None:
        said = with_merge_attributes("*.sql text\n", FORM).splitlines()
        self.assertIn("review/*.sql merge=union", said)
        self.assertNotIn("evidence/*.sql merge=union", said)
        self.assertEqual([line for line in with_merge_attributes("", "sqldump-4").splitlines() if "/" in line], [])

    def test_who_and_when_before_and_after_the_division(self) -> None:
        git(self.files.parent, "init", "-q", "-b", "main")
        self.commit("first")
        history = GitDumpHistory(self.files)
        lines = set((self.files / "node.sql").read_text(encoding="utf-8").splitlines())
        divide(self.files, "node", 1)
        self.commit("second")
        *_, change = history.changes()
        self.assertEqual((change.added, change.removed), ([], []))  # the same lines in other files
        part = with_lines(self.files, "node")[0]
        part.write_bytes(part.read_bytes().replace(b"''", b"'new'", 1))
        self.commit("third")
        *_, change = history.changes()
        self.assertEqual([(line.table, line.or_earlier) for line in (*change.added, *change.removed)], [("node", False)] * 2)
        who = history.authors("node")
        self.assertEqual({line: who[line] for line in who if line in lines}, dict.fromkeys(lines & who.keys(), "first"))
        self.assertEqual((len(who), who[change.added[0].text]), (len(lines), "third"))
        divide(self.files, "node", 0)
        self.commit("fourth")
        self.assertEqual(history.authors("node"), who)


if __name__ == "__main__":
    unittest.main()
