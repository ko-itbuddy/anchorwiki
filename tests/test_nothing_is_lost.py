"""Rows that another branch brought, a deletion that was stopped, a lock that was deleted: no command of ours loses a stored row. All names are invented."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import unittest
from collections.abc import Callable, Collection
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters import state_lock as state_lock_  # noqa: E402
from gungye_wiki.adapters.codec import journal  # noqa: E402
from gungye_wiki.adapters.system.file_lock import try_lock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.adapters.store.unit import LivingChange  # noqa: E402
from gungye_wiki.adapters.vcs.state_folder import journal_question  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, restore_rows  # noqa: E402
from gungye_wiki.application.follow_renames_uc import write_renamed  # noqa: E402
from gungye_wiki.application.read_from_uc import Filled, fill_read_from  # noqa: E402
from gungye_wiki.domain.faults import ChangedMeanwhile  # noqa: E402
from gungye_wiki.domain.peers import Identity  # noqa: E402
from gungye_wiki.domain.removal import DELETED  # noqa: E402
from gungye_wiki.domain.renamed import Renames, take_along  # noqa: E402
from tests.rows_contract import A, B, CLOCK, D, PACK, node  # noqa: E402
from tests.test_ended_in_the_middle import Ended, moves_in, nth, stopped_at  # noqa: E402
from tests.test_living_codec import _Wiki  # noqa: E402

MATE, OTHER = "fn.app/mate.py::run", "fn.app/other.py::run"


class _WithABranch(_Wiki):
    def branch(self, name: str, **row: str) -> dict[str, bytes]:
        """The files as a branch has them that wrote this row."""
        folder = self.home / f"branch-{len(list(self.home.iterdir()))}" / "dumps"
        shutil.copytree(self.dir, folder)
        with self.codec(None).change(str(folder)) as unit:
            unit.put("node", [node(name, **row)])
            self.assertEqual(unit.keep(), ())
        return {path.name: path.read_bytes() for path in folder.glob("*.sql")}

    def merge(self, files: dict[str, bytes]) -> None:
        for name, data in files.items():
            (Path(self.dir) / name).write_bytes(data)

    def files(self) -> dict[str, bytes]:
        return {path.name: path.read_bytes() for path in Path(self.dir).glob("*.sql")}


class TestAMergeWhileACommandRuns(_WithABranch):
    """Git does not know our lock: a pull or a merge can come between the reading of the rows and their writing."""

    def fill(self, *merges: Callable[[], None]) -> Filled:
        left = list(merges)

        def repository_of(source: object) -> None:
            if left:
                left.pop(0)()

        return fill_read_from(self.codec(self.cache), self.dir, Identity(), {}, mock.Mock(), {"app": "main"}, repository_of)

    def test_its_rows_stay_and_the_command_does_its_work(self) -> None:
        mate = self.branch(MATE)
        self.assertEqual(self.fill(lambda: self.merge(mate)).sources, ["app"])
        with self.codec(self.cache).look(self.dir) as unit:
            app = unit.get("source", ("app",))
            self.assertEqual((unit.get("node", (MATE,)) is not None, app and app["main_branch"]), (True, "main"))

    def test_after_the_second_one_the_command_stops_and_writes_nothing(self) -> None:
        mate, other = self.branch(MATE), self.branch(OTHER)
        with self.assertRaisesRegex(ChangedMeanwhile, "run this again"):
            self.fill(lambda: None, lambda: self.merge(mate), lambda: None, lambda: self.merge(other))
        self.assertEqual(self.files(), other)

    def test_renamed_rows_are_no_exception(self) -> None:
        with self.codec(self.cache).look(self.dir) as unit:
            rows, mark = unit.everything(), unit.mark()
        self.merge(mate := self.branch(MATE))
        with self.assertRaises(ChangedMeanwhile):
            write_renamed(LocalFS(ROOT), self.codec(self.cache), str(self.kb), self.dir, rows, {}, {}, mark)
        self.assertEqual(self.files(), mate)

    def test_a_change_that_begins_again_stands_on_the_same_files(self) -> None:
        """The database fails in the middle, and the change is made in another place: a row that both wrote keeps what the branch said."""
        mate = self.branch(A, label="said by the branch")

        def fails(*_: object) -> None:
            self.merge(mate)
            raise sqlite3.OperationalError("disk I/O error")

        with self.codec(self.cache).change(self.dir) as unit, mock.patch.object(LivingChange, "_into_sqlite", fails):
            unit.put("node", [node(A, summary="ours")])
            with self.assertRaises(ChangedMeanwhile):
                unit.keep()
        self.assertEqual(self.files(), mate)


class TestAFolderOfAStoppedWriteIsDeleted(_WithABranch):
    """A command is ended between two files, and the person deletes the folder where the rest waits."""

    gone_row = f"node:{D}"

    def delete(self) -> bool:
        return delete_rows(self.codec(self.cache), self.dir, PACK, CLOCK, [self.gone_row], reason="nothing calls it", apply=True).ok

    def restore(self) -> bool:
        return restore_rows(self.codec(self.cache), self.dir, PACK, CLOCK, [self.gone_row], lambda rows, pack: [], apply=True).ok

    def stopped(self, work: Callable[[], bool]) -> None:
        folder, start, at = self.kb / ".state" / "dumps-journal", self.files(), 1
        while True:
            for path in Path(self.dir).glob("*.sql"):
                path.unlink()
            self.merge(start)
            try:
                with stopped_at(journal.os, "replace", nth(at, moves_in)):
                    self.assertTrue(work())
                break
            except Ended:
                asked = journal_question(self.kb)
            moved = {name for name, data in self.files().items() if data != start.get(name)}
            assert asked is not None
            self.assertEqual("the dumps stay as they are" in asked.why, not moved, asked.why)
            for name in moved:
                self.assertIn(name, asked.why)
            shutil.rmtree(folder)
            with self.subTest(moved=sorted(moved)), self.codec(None).look(self.dir) as unit:
                there, status = unit.get("node", (D,)), unit.deletions().status(self.gone_row)
                self.assertTrue(there or status == DELETED, "neither there nor deleted")
            at += 1
        self.assertGreater(at, 3)

    def test_a_deletion(self) -> None:
        self.stopped(self.delete)

    def test_a_restore(self) -> None:
        self.assertTrue(self.delete())
        self.stopped(self.restore)


class TestARenameThatIsStopped(_WithABranch):
    """The table of moved ids tells what the deletions mean now. It is there only if the rows have their new ids."""

    NEW = "fn.app/a.py::moved"

    def rename(self) -> None:
        with self.codec(self.cache).look(self.dir) as unit:
            rows, moved = take_along(unit.everything(), Renames(nodes={A: self.NEW}))
            mark = unit.mark()
        write_renamed(LocalFS(ROOT), self.codec(self.cache), str(self.kb), self.dir, rows, {A: self.NEW}, moved, mark)

    def stop(self, owner: object, name: str, when: Callable[..., bool]) -> bool:
        """Whether the rename came so far. The command after it finds both of them or neither."""
        cut_off = mock.patch.object(journal, "_throw_away")  # the process has ended: it takes nothing back
        try:
            with cut_off, stopped_at(owner, name, when):
                self.rename()
            return False
        except Ended:
            pass
        with mock.patch.object(journal, "refuse_unknown_journal"), self.codec(self.cache).change(self.dir):
            pass
        with self.codec(self.cache).look(self.dir) as unit:
            new, deleted = unit.get("node", (self.NEW,)) is not None, unit.deletions().keys()
        self.assertEqual([len(list(self.kb.glob("id-migration-*.json"))), unit_has(deleted, self.NEW)], [new, new])
        self.assertFalse((self.kb / ".state" / "dumps-journal").exists())
        return True

    def setUp(self) -> None:
        super().setUp()
        self.assertTrue(delete_rows(
            self.codec(self.cache), self.dir, PACK, CLOCK, [f"edge:{A}|calls|{B}"], reason="it does not", apply=True).ok)

    def test_while_it_is_staged(self) -> None:
        for step in range(1, 5):
            self.assertTrue(self.stop(journal, "_fsync_write", nth(step, lambda path, data: True)), step)

    def test_before_the_mark_and_between_the_files(self) -> None:
        self.assertTrue(self.stop(journal.os, "replace", nth(1, lambda source, target: str(source).endswith(".json.tmp"))))
        self.assertTrue(self.stop(journal.os, "replace", lambda source, target: str(source).endswith("COMMIT.tmp")))
        self.assertTrue(self.stop(journal.os, "replace", nth(2, moves_in)))

    def test_a_full_disk(self) -> None:
        before = self.files()
        with mock.patch.object(journal, "_fsync_write", side_effect=OSError(28, "No space left on device")), self.assertRaises(OSError):
            self.rename()
        self.assertEqual((self.files(), list(self.kb.glob("id-migration-*.json"))), (before, []))


@unittest.skipIf(os.name == "nt", "Windows deletes no folder with an open file in it")
class TestTheFolderOfTheLockIsDeleted(_WithABranch):
    """`git clean -fdx` while commands run: no two of them write at once, and each says whether its rows have arrived."""

    def clean(self) -> None:
        shutil.rmtree(self.kb / ".state")

    def test_who_waited_for_a_deleted_file_locks_the_new_one(self) -> None:
        taken = state_lock_.take_lock
        waits = [self.clean]

        def deleted_meanwhile(handle: object, shared: bool = False) -> None:
            taken(handle, shared)
            if waits:
                waits.pop()()

        with mock.patch.object(state_lock_, "take_lock", deleted_meanwhile), state_lock(self.kb):
            with (self.kb / ".state" / "dumps.lock").open("a+b") as other:
                self.assertFalse(try_lock(other), "two would hold it")

    def test_a_change_that_lost_its_lock_writes_nothing(self) -> None:
        before = self.files()
        with self.codec(self.cache).change(self.dir) as unit:
            unit.put("node", [node(MATE)])
            self.clean()
            with self.assertRaisesRegex(ChangedMeanwhile, "nothing was written"):
                unit.keep()
        self.assertEqual(self.files(), before)

    def test_deleted_under_the_write(self) -> None:
        """At each move of a file: nothing arrived, a part of it, all of it. The command says which."""
        before = self.files()
        for at, said in ((1, "nothing was written"), (2, "have the new rows")):
            real, moved = os.replace, [0]

            def replace(source: object, target: object) -> None:
                if moves_in(source, target):
                    moved[0] += 1
                    if moved[0] == at:
                        self.clean()
                real(source, target)  # type: ignore[call-overload]

            with self.subTest(at), mock.patch.object(journal.os, "replace", replace), self.codec(self.cache).change(self.dir) as unit:
                unit.put("node", [node(MATE)])
                with self.assertRaisesRegex(ValueError, said):
                    unit.keep()
            self.assertEqual(self.files() == before, at == 1)


def unit_has(deleted: Collection[str], node_id: str) -> bool:
    return any(node_id in key for key in deleted)


if __name__ == "__main__":
    unittest.main()
