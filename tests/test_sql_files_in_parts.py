"""The files of a large table lie in parts: read, joined by git, looked up in the history."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.codec.on_disk import files_in  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec, files_apart, parse_line  # noqa: E402
from kagkit.adapters.peer_folder import read_folder  # noqa: E402
from kagkit.adapters.vcs.dump_history import GitDumpHistory  # noqa: E402
from kagkit.domain.model import DumpFormatError, Rows  # noqa: E402
from kagkit.domain.peers import ListedKB  # noqa: E402
from kagkit.domain.redaction import stored_values  # noqa: E402
from kagkit.domain.table_files import digits_of, name_of, names_of, path_of, table_of  # noqa: E402
from kagkit.domain.table_parts import divided  # noqa: E402
from tests.living_codec import said_by_files  # noqa: E402
from tests.old_form import git  # noqa: E402
from tests.test_living_database import invented  # noqa: E402
from tests.test_local_text import NODES, PASSAGES, without_texts  # noqa: E402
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
    read = Path.read_bytes

    def noted(path: Path) -> bytes:
        if path.suffix == ".sql":
            names.append(path.relative_to(path.parents[1]).as_posix())
        return read(path)

    with mock.patch.object(Path, "read_bytes", noted):
        yield names


class PartsCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.files = self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.here = Computer(self.home / "a", self.files)
        self.here.become(wiki())

    def there(self) -> Computer:
        """Another computer, which has not seen these files."""
        return Computer(Path(tempfile.mkdtemp(dir=self.home)), self.files)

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
        self.assertStops("evidence is there twice", "evidence.sql", "evidence/0.sql", "Undo the merge")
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

    def test_two_branches_joined(self) -> None:
        """Git joins each part by itself; what both sides brought is settled as in one file."""
        divide(self.files, "evidence", 1)
        self.here.bring_up()
        part = with_lines(self.files, "evidence")[0]
        lines = part.read_bytes().splitlines(keepends=True)
        part.write_bytes(b"".join([*lines, lines[0]]))  # out of order, and one stands there twice
        self.assertEqual(said(self.here.rows()), said(self.there().rows()))
        self.assertIn(f"evidence/{part.name}:{len(lines) + 1}: rows not strictly sorted", " ".join(self.errors()))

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
        (self.files / "node" / "3.sql").unlink()
        self.assertIn("node/3.sql is not there", read_folder(entry).peer.problem)


class HistoryTest(PartsCase):
    def commit(self, who: str) -> None:
        git(self.files.parent, "add", "-A", "dumps")
        subprocess.check_call(["git", "-c", f"user.name={who}", "-c", "user.email=x@example.invalid", "commit", "-qm", who], cwd=self.files.parent)

    def test_who_and_when_before_and_after_the_division(self) -> None:
        git(self.files.parent, "init", "-q", "-b", "main")
        self.commit("first")
        history = GitDumpHistory(self.files)
        lines = {line.text for line in history.now() if line.table == "node"}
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
