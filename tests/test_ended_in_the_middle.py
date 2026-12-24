"""A write that is stopped at each of its steps leaves the files and the database equal after the next command.
All names are invented. A stop is an exception at a named step: no process is ended and nothing is waited for.

`EndedInTheMiddle` is mixed into a TestCase that gives `adapter(cache)`, the adapter of the port `rows` with its database
in the folder `cache`, and `at_the_commit(after)`, which stops just before or just after that database commits. A test
that today's adapter cannot fulfil carries `not_yet`.
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager, ExitStack, contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.codec import journal  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.store import unit  # noqa: E402
from kagkit.adapters.store.first import RowsFirst  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase, Taken  # noqa: E402
from kagkit.adapters.store.sync import compare  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.record_date import all_times  # noqa: E402
from tests.living_codec import LivingCodec  # noqa: E402
from tests.rows_contract import CLOCK, PACK, SEED, evidence, node  # noqa: E402
from tests.test_files_opened import not_yet  # noqa: E402

NEW = "fn.app/ended.py::run"


class Ended(BaseException):
    """Not an Exception: nothing on the way takes it for a fault that it can put right."""


@contextmanager
def stopped_at(owner: Any, name: str, when: Callable[..., bool]) -> Iterator[None]:
    """`owner.name` stops the command in the first call that `when` picks, before it does anything."""
    real = getattr(owner, name)

    def step(*args: Any, **more: Any) -> Any:
        if not when(*args):
            return real(*args, **more)
        raise Ended

    with mock.patch.object(owner, name, step):
        yield


def nth(number: int, of: Callable[..., bool]) -> Callable[..., bool]:
    """Picks the call with this number among those that `of` picks."""
    seen: list[None] = []

    def when(*args: Any) -> bool:
        if of(*args):
            seen.append(None)
            return len(seen) == number
        return False

    return when


def marks(source: Any, target: Any) -> bool:
    return Path(source).name == "COMMIT.tmp"


def moves_in(source: Any, target: Any) -> bool:
    return Path(source).parent.name == "dumps-journal" and Path(target).parent.name == "dumps"


class EndedInTheMiddle:
    # The step -> whether the write holds from there on.
    STEPS = {"a file is staged": False, "the mark": False, "the first file moves": True, "the second file moves": True,
             "the journal goes": True, "the database commits": True, "the database has committed": True}

    def stop(self, step: str) -> AbstractContextManager[None]:
        if step == "a file is staged":
            return stopped_at(journal, "_fsync_write", nth(2, lambda path, data: True))
        if step == "the mark":
            return stopped_at(journal.os, "replace", marks)
        if step == "the first file moves":
            return stopped_at(journal.os, "replace", moves_in)
        if step == "the second file moves":
            return stopped_at(journal.os, "replace", nth(2, moves_in))
        if step == "the journal goes":
            return stopped_at(journal.shutil, "rmtree", lambda path, *_: Path(path).name == "dumps-journal")
        return self.at_the_commit(after=step == "the database has committed")

    def setUp(self) -> None:
        # The write that waits is this machine's: as when the user has accepted it.
        self.enterContext(mock.patch.object(journal, "refuse_unknown_journal"))

    def begin(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.cache, self.dir = home / "cache", str(home / "kb" / "dumps")
        Path(self.dir).mkdir(parents=True)
        with self.adapter(self.cache).change(self.dir) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())
        self.bring_up()
        self.assertEqual(self.behind(), 0)

    def bring_up(self) -> None:
        """The database as a command before the write left it: up to date."""
        with self.adapter(self.cache).look(self.dir):
            pass

    def behind(self) -> int:
        """How many rows of the database differ from what the files say."""
        state = SqlDumpCodec("sqldump-4").load(self.dir)
        with LivingDatabase(self.cache, PACK).reading() as conn:
            return len(compare(conn, state.rows, state.uids, all_times(state.rows, state.times)))

    def files(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in Path(self.dir).glob("*.sql")}

    def write(self, node_id: str) -> None:
        """Changes node.sql, evidence.sql and row_time.sql."""
        with self.adapter(self.cache).change(self.dir) as unit:
            unit.put("node", [node(node_id)])
            unit.put("evidence", [evidence(f"node:{node_id}")])
            self.assertEqual(unit.keep(), ())

    def end(self, step: str) -> dict[str, bytes]:
        """A write that is stopped at `step`; the files as they were before it."""
        self.begin()
        before = self.files()
        with self.stop(step), self.assertRaises(Ended):
            self.write(NEW)
        return before

    def test_the_next_question_finds_the_files_whole(self) -> None:
        for step, holds in self.STEPS.items():
            with self.subTest(step):
                before = self.end(step)
                with self.adapter(self.cache).look(self.dir) as unit:
                    answer = unit.get("node", (NEW,)), unit.get("evidence", (f"node:{NEW}", 1))
                self.assertEqual([row is not None for row in answer], [holds, holds])
                after = self.files()
                changed = {name for name in after if after[name] != before.get(name)}
                self.assertEqual(changed, {"node.sql", "evidence.sql", "row_time.sql"} if holds else set())
                self.assertFalse((Path(self.dir).parent / ".state" / "dumps-journal").exists())

    def test_the_next_write_leaves_both_equal(self) -> None:
        for step, holds in self.STEPS.items():
            with self.subTest(step):
                self.end(step)
                self.write("fn.app/next.py::run")
                self.assertEqual(self.behind(), 0)
                self.assertEqual(NEW.encode() in self.files()["node.sql"], holds)

    def equal_after_a_question(self, step: str) -> None:
        self.end(step)
        with self.adapter(self.cache).look(self.dir):
            pass
        self.assertEqual(self.behind(), 0)

    def test_a_file_that_somebody_changed_after_the_stop_is_refused(self) -> None:
        self.end("the first file moves")
        path = Path(self.dir) / "node.sql"
        path.write_bytes(path.read_bytes().replace(b"'run'", b"'mine'", 1))
        before = self.files()
        for ask in (self.adapter(self.cache).look, self.adapter(self.cache).change):
            with self.assertRaisesRegex(ValueError, "node.sql changed after a write was stopped"), ask(self.dir):
                pass
        self.assertEqual(self.files(), before)

    def test_stopped_while_staging(self) -> None:
        self.equal_after_a_question("a file is staged")

    def test_stopped_before_the_mark(self) -> None:
        self.equal_after_a_question("the mark")

    def test_stopped_before_the_first_file_moves(self) -> None:
        self.equal_after_a_question("the first file moves")

    def test_stopped_with_one_file_moved(self) -> None:
        self.equal_after_a_question("the second file moves")

    def test_stopped_before_the_journal_goes(self) -> None:
        self.equal_after_a_question("the journal goes")

    def test_stopped_before_the_database_commits(self) -> None:
        self.equal_after_a_question("the database commits")

    def test_stopped_after_the_database_committed(self) -> None:
        self.equal_after_a_question("the database has committed")


class TestEndedOverTheFiles(EndedInTheMiddle, unittest.TestCase):
    def adapter(self, cache: Path) -> SqlDumpCodec:
        return SqlDumpCodec("sqldump-4", clock=CLOCK, first=RowsFirst(lambda: cache, PACK))

    def at_the_commit(self, after: bool) -> AbstractContextManager[None]:
        real = LivingDatabase.take

        @contextmanager
        def ended(transaction: AbstractContextManager[Any]) -> Iterator[None]:
            with transaction:
                yield
                if not after:
                    raise Ended  # takes everything back, as SQLite does with the transaction of a process that has ended
            raise Ended

        def take(*given: Any) -> Taken:
            transaction, done = real(*given)
            return ended(transaction), done

        return mock.patch.object(LivingDatabase, "take", take)

    def bring_up(self) -> None:
        """A look of this adapter leaves the database alone: it is brought up as a command that asks it does."""
        state = self.adapter(self.cache).load(self.dir)
        wanted = compute_fingerprint(PACK.raw_fingerprint, state.fingerprint)
        LivingDatabase(self.cache, PACK).bring_up(wanted, lambda: (state.rows, wanted, state.uids, all_times(state.rows, state.times)))

    # A look of this adapter reads the files and leaves the database behind until a command asks the database.
    test_stopped_before_the_first_file_moves = not_yet(EndedInTheMiddle.test_stopped_before_the_first_file_moves)
    test_stopped_with_one_file_moved = not_yet(EndedInTheMiddle.test_stopped_with_one_file_moved)
    test_stopped_before_the_journal_goes = not_yet(EndedInTheMiddle.test_stopped_before_the_journal_goes)
    test_stopped_before_the_database_commits = not_yet(EndedInTheMiddle.test_stopped_before_the_database_commits)


class TestEndedOverTheDatabase(EndedInTheMiddle, unittest.TestCase):
    STEPS = {"the rows are in SQLite": False, "the files are looked at again": False, **EndedInTheMiddle.STEPS, "the stamps are taken": True}

    def adapter(self, cache: Path) -> Any:
        return LivingCodec(cache)

    def stop(self, step: str) -> AbstractContextManager[None]:
        names = {"the rows are in SQLite": "side_files", "the files are looked at again": "untouched", "the stamps are taken": "placed"}
        return stopped_at(unit, names[step], lambda *_: True) if step in names else super().stop(step)

    def at_the_commit(self, after: bool) -> AbstractContextManager[None]:
        real = LivingDatabase.ready

        def ready(self: LivingDatabase, begun: Any, db: Any) -> Any:
            transaction = real(self, begun, db)

            @contextmanager
            def ended() -> Iterator[None]:
                with transaction:
                    yield
                    if not after:
                        raise Ended
                raise Ended

            given = ExitStack()
            given.enter_context(ended())
            return given

        return mock.patch.object(LivingDatabase, "ready", ready)

    def test_stopped_with_the_rows_in_the_database(self) -> None:
        self.equal_after_a_question("the rows are in SQLite")

    def test_stopped_before_the_mark_and_after_the_look(self) -> None:
        self.equal_after_a_question("the files are looked at again")

    def test_stopped_before_the_stamps(self) -> None:
        self.equal_after_a_question("the stamps are taken")


if __name__ == "__main__":
    unittest.main()
