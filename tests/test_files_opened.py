"""Which SQL files a command opens for reading, counted by an audit hook. All names are invented.

`FilesOpened` is mixed into a TestCase whose `adapter(cache)` gives the adapter of the port `rows` as one command has
it, with its database in the folder `cache`. A test that today's adapter cannot fulfil carries `not_yet`.
git runs as a process of its own and is not seen.
"""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import unittest
from collections import Counter
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.domain.row_time import as_text  # noqa: E402
from kagkit.ports.rows import Why  # noqa: E402
from scripts import build, delete, fetch, migrate, query, restore, sync  # noqa: E402
from tests.living_codec import LivingCodec  # noqa: E402
from tests.test_deletion import _KB, X  # noqa: E402
from tests.test_peers import run  # noqa: E402
from tests.rows_contract import A, B, CLOCK, D, PACK, SEED, node  # noqa: E402

# A hook cannot be taken away again: it counts only while a test has put a counter here.
_COUNTING: list[tuple[str, Counter[str]]] = []


def _hook(event: str, args: tuple[Any, ...]) -> None:
    if not _COUNTING or event != "open":
        return
    path, flags = args[0], args[2]
    if not isinstance(path, (str, bytes)) or (isinstance(flags, int) and flags & os.O_WRONLY):
        return
    path = os.path.realpath(os.fsdecode(path))
    for folder, opened in _COUNTING:
        if path.startswith(folder) and path.endswith(".sql"):
            opened[os.path.basename(path)] += 1


sys.addaudithook(_hook)


@contextmanager
def reading(folder: Path) -> Iterator[Counter[str]]:
    """The names of the SQL files under `folder` that are opened for reading meanwhile, each with how often."""
    counted = (os.path.realpath(folder) + os.sep, Counter())
    _COUNTING.append(counted)
    try:
        yield counted[1]
    finally:
        _COUNTING.remove(counted)


def not_yet(test: Callable[[Any], None]) -> Callable[[Any], None]:
    """A test that the adapter of this class does not fulfil. The mark is on a copy, not on the test of all adapters."""
    @unittest.expectedFailure
    def marked(self: Any) -> None:
        test(self)
    return marked


class FilesOpened:
    """A knowledge base with its database up to date, and one deletion made: so there is a file of deleted rows."""

    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.cache = home / "kb", home / "cache"
        self.dir = str(self.kb / "dumps")
        Path(self.dir).mkdir(parents=True)
        with self.adapter(self.cache).change(self.dir) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())
        self.delete(D)
        self.question()  # an adapter with a database brings it up here

    def delete(self, node_id: str) -> None:
        with self.adapter(self.cache).change(self.dir) as unit:
            now = as_text(CLOCK.now())
            left, deletions = unit.deletions().delete(unit.everything(), [f"node:{node_id}"], now, "nothing calls it")
            unit.become(left)
            self.assertEqual(unit.keep(Why(deletions=deletions)), ())

    def question(self) -> tuple[Any, ...]:
        with self.adapter(self.cache).look(self.dir) as unit:
            return unit.get("node", (A,))["label"], [row["dst"] for row in unit.find("edge", src=A)], unit.mark()

    def write(self) -> None:
        with self.adapter(self.cache).change(self.dir) as unit:
            unit.put("node", [node(A, label="written")])
            self.assertEqual(unit.keep(), ())

    def pull(self) -> None:
        """One file changes as `git pull` changes it: another file takes its place."""
        path, beside = Path(self.dir) / "node.sql", self.kb.parent / "pulled"
        beside.write_bytes((Path(self.dir) / "node.sql").read_bytes().replace(b"'run'", b"'pulled'", 1))
        os.replace(beside, path)

    def files(self) -> Counter[str]:
        return Counter(path.name for path in Path(self.dir).glob("*.sql"))

    def two_commands(self) -> list[tuple[Any, ...]]:
        start, answers = threading.Barrier(2), []

        def command() -> None:
            start.wait()
            answers.append(self.question())

        both = [threading.Thread(target=command) for _ in range(2)]
        for one in both:
            one.start()
        for one in both:
            one.join()
        return answers

    def test_the_count_sees_a_file_that_is_opened(self) -> None:
        with reading(self.kb) as opened:
            (Path(self.dir) / "node.sql").read_bytes()
            with (Path(self.dir) / "edge.sql").open("ab"):
                pass
        self.assertEqual(opened, {"node.sql": 1})

    def test_a_question_opens_no_file(self) -> None:
        with reading(self.kb) as opened:
            self.assertEqual(self.question(), self.question())
        self.assertEqual(opened, {})

    def test_a_view_opens_no_file(self) -> None:
        with reading(self.kb) as opened, self.adapter(self.cache).look(self.dir) as unit:
            self.assertIn(B, [row["id"] for row in unit.everything().table("node")])
        self.assertEqual(opened, {})

    def test_a_status_opens_no_file(self) -> None:
        with reading(self.kb) as opened, self.adapter(self.cache).look(self.dir) as unit:
            self.assertTrue(unit.mark())
        self.assertEqual(opened, {})

    def test_a_write_that_deletes_nothing_opens_no_file(self) -> None:
        with reading(self.kb) as opened:
            self.write()
        self.assertEqual(opened, {})

    def test_a_write_and_then_a_question_open_no_file(self) -> None:
        with reading(self.kb) as opened:
            self.write()
            self.assertEqual(self.question()[0], "written")
        self.assertEqual(opened, {})

    def test_a_write_that_deletes_opens_only_the_deleted_rows(self) -> None:
        with reading(self.kb) as opened:
            self.delete(B)
        self.assertEqual(set(opened), {"deleted_row.sql"})

    def test_a_file_that_a_pull_changed_is_read(self) -> None:
        before = self.question()
        self.pull()
        with reading(self.kb) as opened:
            after = self.question()
        self.assertIn("node.sql", opened)
        self.assertEqual(after[0], "pulled")
        self.assertNotEqual(after[2], before[2])

    def test_a_pull_opens_the_changed_file_alone(self) -> None:
        self.pull()
        with reading(self.kb) as opened:
            self.question()
        self.assertEqual(opened, {"node.sql": 1})

    def test_a_touched_file_is_opened_once_and_then_no_more(self) -> None:
        path = Path(self.dir) / "node.sql"
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns - 10**10))
        with reading(self.kb) as first:
            self.question()
        with reading(self.kb) as then:
            self.question()
        self.assertEqual((first, then), ({"node.sql": 1}, {}))

    def test_without_a_database_each_file_is_opened_once(self) -> None:
        shutil.rmtree(self.cache, ignore_errors=True)
        with reading(self.kb) as opened:
            self.question()
        self.assertEqual(opened, self.files())

    def test_two_commands_after_a_pull_give_the_same_answer(self) -> None:
        self.pull()
        first, second = self.two_commands()
        self.assertEqual(first, second)
        self.assertEqual(first[0], "pulled")

    def test_two_commands_after_a_pull_open_the_changed_file_alone(self) -> None:
        self.pull()
        with reading(self.kb) as opened:
            self.two_commands()
        self.assertEqual(set(opened), {"node.sql"})


class TestFilesOpenedByCommands(_KB):
    """The scripts themselves, from the first line of the wiring on. A command before has made the database."""

    def setUp(self) -> None:
        super().setUp()
        self.start("a g m x z", "a>x")
        self.opened(build)
        self.opened(fetch)

    def opened(self, command: Any, *args: str) -> dict[str, int]:
        with reading(self.kb) as opened:
            code, out = run(command, *args, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        return dict(opened)

    def test_questions_open_no_file(self) -> None:
        self.opened(query, "x")  # the first one makes the checked view
        for args in (("x",), ("--quick", "x"), ("--include-refuted", "x")):
            with self.subTest(args):
                self.assertEqual(self.opened(query, *args), {})

    def test_a_first_question_and_a_build_open_no_file(self) -> None:
        self.assertEqual((self.opened(query, "x"), self.opened(build)), ({}, {}))

    def test_a_status_opens_no_file(self) -> None:
        self.assertEqual(self.opened(sync, "plan"), {})

    def test_a_deletion_and_a_restore_open_the_deleted_rows_alone(self) -> None:
        self.assertEqual(self.opened(delete, X, "--reason", "why", "--apply"), {})  # nothing was deleted before
        self.assertEqual(set(self.opened(restore, X, "--apply")), {"deleted_row.sql"})

    def test_a_purge_opens_the_deleted_rows_alone(self) -> None:
        self.opened(delete, X, "--reason", "why", "--apply")
        self.assertEqual(set(self.opened(delete, X, "--purge", "--apply")), {"deleted_row.sql"})
        self.assertNotIn("'x'", "".join(data.decode() for name, data in self.files().items() if name != "deleted_row.sql"))

    def test_ids_are_moved_by_reading_the_files_and_the_database_follows(self) -> None:
        self.assertEqual(self.opened(migrate, "--apply"), {})
        self.assertEqual(set(self.opened(migrate, "--ids", "--apply")), set(self.files()) & {f"{t}.sql" for t in SqlDumpCodec().tables})
        self.assertEqual(self.opened(query, "x"), {})

    def test_after_a_pull_a_question_opens_the_changed_file(self) -> None:
        self.opened(query, "x")
        path = Path(self.dumps) / "node.sql"
        path.write_bytes(path.read_bytes().replace(b"'m'", b"'mm'"))
        self.assertEqual(self.opened(query, "x"), {"node.sql": 1})
        self.assertEqual(self.opened(query, "x"), {})


class TestFilesOpenedOverTheFiles(FilesOpened, unittest.TestCase):
    def adapter(self, cache: Path) -> SqlDumpCodec:
        return SqlDumpCodec("sqldump-4", clock=CLOCK, first=RowsFirst(lambda: cache, PACK))

    # Every look reads and parses all files, for it has nothing else to answer from.
    test_a_question_opens_no_file = not_yet(FilesOpened.test_a_question_opens_no_file)
    test_a_view_opens_no_file = not_yet(FilesOpened.test_a_view_opens_no_file)
    test_a_status_opens_no_file = not_yet(FilesOpened.test_a_status_opens_no_file)
    test_a_pull_opens_the_changed_file_alone = not_yet(FilesOpened.test_a_pull_opens_the_changed_file_alone)
    test_a_touched_file_is_opened_once_and_then_no_more = not_yet(FilesOpened.test_a_touched_file_is_opened_once_and_then_no_more)
    test_two_commands_after_a_pull_open_the_changed_file_alone = not_yet(FilesOpened.test_two_commands_after_a_pull_open_the_changed_file_alone)
    # Every write loads all files and compares each with what it is to hold.
    test_a_write_that_deletes_nothing_opens_no_file = not_yet(FilesOpened.test_a_write_that_deletes_nothing_opens_no_file)
    test_a_write_and_then_a_question_open_no_file = not_yet(FilesOpened.test_a_write_and_then_a_question_open_no_file)
    test_a_write_that_deletes_opens_only_the_deleted_rows = not_yet(FilesOpened.test_a_write_that_deletes_opens_only_the_deleted_rows)


class TestFilesOpenedByTheDatabase(FilesOpened, unittest.TestCase):
    def adapter(self, cache: Path) -> Any:
        return LivingCodec(cache)


if __name__ == "__main__":
    unittest.main()
