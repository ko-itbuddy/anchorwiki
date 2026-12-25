"""Several sessions use one KB at once: adds do not fail, readers do not wait for each other, a write is alone."""

from __future__ import annotations

import shutil
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters import state_lock as lock  # noqa: E402
from kagkit.adapters.codec import settled, sqldump  # noqa: E402
from kagkit.adapters.codec.sqldump import files_apart  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from kagkit.adapters.state_lock import state_lock  # noqa: E402
from kagkit.adapters.vcs.state_folder import journal_question, refuse_foreign_state  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402

SOON = 120  # seconds: only what hangs waits so long


def rows(*labels: str) -> Rows:
    made = Rows.empty()
    for label in labels:
        made.upsert("node", {
            "id": f"n.{label}", "type": "policy_rule", "label": label, "summary": label, "attrs_json": "{}",
            "origin": "agent", "confidence": "heuristic",
        })
    return made


class Case(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "kb"
        self.dumps, self.journal = self.kb / "dumps", self.kb / ".state" / "dumps-journal"
        self.dumps.mkdir(parents=True)
        self.codec = WikiCodec()
        self.codec.write(str(self.dumps), rows("old"))

    def stage(self) -> None:
        """A write that is committed and not in place yet."""
        other = self.kb.parent / "other"
        (other / "dumps").mkdir(parents=True)
        self.codec.write(str(other / "dumps"), rows("old", "new"))
        self.journal.mkdir(parents=True)
        shutil.copy(other / "dumps" / "node.sql", self.journal / "node.sql")
        (self.journal / "COMMIT").write_text("node.sql", encoding="utf-8")

    def finish(self) -> None:
        (self.journal / "node.sql").replace(self.dumps / "node.sql")
        shutil.rmtree(self.journal)


class TestTheTurnOfAWrite(Case):
    def test_a_reader_that_comes_later_does_not_pass_a_waiting_writer(self) -> None:
        order: list[str] = []

        def take(shared: bool, who: str) -> None:
            with state_lock(self.kb, shared=shared):
                order.append(who)

        writer, later = threading.Thread(target=take, args=(False, "writer")), threading.Thread(target=take, args=(True, "reader"))
        with state_lock(self.kb, shared=True):
            writer.start()
            writer.join(0.3)
            later.start()
            later.join(0.3)
            self.assertEqual(order, [], "readers that keep coming would hold the writer off for ever")
        writer.join(SOON)
        later.join(SOON)
        self.assertEqual(order, ["writer", "reader"])

    def test_a_link_in_its_place_is_refused(self) -> None:
        turn, elsewhere = self.kb / ".state" / "dumps.turn", self.kb.parent / "elsewhere"
        turn.unlink()
        try:
            turn.symlink_to(elsewhere)
        except OSError:
            self.skipTest("this system lets nobody make a link")
        with self.assertRaises(ValueError), state_lock(self.kb):
            pass
        self.assertFalse(elsewhere.exists())


class TestWhileAnotherSessionWrites(Case):
    def test_its_write_is_not_taken_for_an_abandoned_one(self) -> None:
        inside, looking, asked = threading.Event(), threading.Event(), []

        def writes() -> None:
            with self.codec.locked(str(self.dumps)):
                self.stage()
                inside.set()
                looking.wait(SOON)
                looks.join(0.3)
                self.finish()

        writer = threading.Thread(target=writes)
        looks = threading.Thread(target=lambda: asked.append(journal_question(self.kb)))
        writer.start()
        self.assertTrue(inside.wait(SOON))
        looks.start()
        looking.set()
        for thread in (looks, writer):
            thread.join(SOON)
        self.assertEqual(asked, [None])

    def test_an_abandoned_one_is_still_asked_about(self) -> None:
        self.stage()
        self.assertIsNotNone(journal_question(self.kb))

    def test_the_state_folder_changes_while_it_is_looked_through(self) -> None:
        self.stage()
        with mock.patch("kagkit.adapters.vcs.state_folder.is_inside", side_effect=lambda *_: shutil.rmtree(self.journal, ignore_errors=True) or True):
            refuse_foreign_state(self.kb)

    def test_another_kb_is_read_with_the_row_that_moves_into_place(self) -> None:
        self.stage()
        real, first = sqldump._read_dump, [True]

        def gone(path: Path) -> bytes:
            if first and path.parent == self.journal:
                first.clear()
                self.finish()
            return real(path)

        with mock.patch.object(sqldump, "_read_dump", gone):
            told = {row["id"] for row in files_apart(self.kb).rows()["node"]}
        self.assertEqual(told, {"n.old", "n.new"})

    def test_it_says_so_when_the_other_does_not_come_to_an_end(self) -> None:
        self.stage()
        with (
            mock.patch.object(sqldump, "_read_dump", side_effect=FileNotFoundError), mock.patch.object(settled.time, "sleep"),
            self.assertRaisesRegex(ValueError, "another session is writing .* run this again"),
        ):
            files_apart(self.kb).rows()


class TestTheLock(Case):
    def test_readers_are_inside_together(self) -> None:
        together = threading.Barrier(2, timeout=SOON)
        real = sqldump._files

        def files(base: Path) -> dict[str, bytes]:
            together.wait()
            return real(base)

        with mock.patch.object(sqldump, "_files", files), ThreadPoolExecutor(2) as pool:
            marks = {f.result() for f in [pool.submit(self.codec.fingerprint, str(self.dumps)) for _ in range(2)]}
        self.assertEqual(len(marks), 1)

    def test_a_write_waits_for_a_reader_and_a_reader_for_a_write(self) -> None:
        for first, then in ((self.codec.reading, self.codec.locked), (self.codec.locked, self.codec.reading)):
            order: list[str] = []

            def second() -> None:
                with then(str(self.dumps)):
                    order.append("second")

            with first(str(self.dumps)):
                thread = threading.Thread(target=second)
                thread.start()
                thread.join(0.3)
                order.append("first")
            thread.join(SOON)
            self.assertEqual(order, ["first", "second"])

    def test_a_folder_that_is_just_being_deleted_stops_nobody(self) -> None:
        for said in (ValueError("leads out"), PermissionError("being deleted"), FileExistsError("no folder"), FileNotFoundError("gone")):
            with (
                self.subTest(type(said).__name__),
                mock.patch.object(lock, "refuse_kb_link", side_effect=[said, said, None]) as asked,
                state_lock(self.kb) as taken,
            ):
                self.assertTrue(taken)
                self.assertEqual(asked.call_count, 3)

    def test_a_refusal_that_stays_is_said(self) -> None:
        for said in (ValueError("leads out"), PermissionError("not yours")):
            with (
                self.subTest(type(said).__name__), mock.patch.object(lock, "refuse_kb_link", side_effect=said),
                self.assertRaisesRegex(type(said), str(said)), state_lock(self.kb),
            ):
                self.fail("the lock was given")

    def test_a_reader_does_not_become_a_writer(self) -> None:
        with self.codec.reading(str(self.dumps)), self.assertRaises(RuntimeError), self.codec.locked(str(self.dumps)):
            pass

    def test_a_reader_finishes_what_a_cut_off_command_left(self) -> None:
        self.stage()
        with mock.patch("kagkit.adapters.codec.journal.refuse_unknown_journal"):
            self.assertEqual(set(self.codec.read(str(self.dumps)).by_key("node")), {("n.old",), ("n.new",)})
        self.assertFalse(self.journal.exists())

    def test_an_add_that_comes_during_another_is_stored_too(self) -> None:
        def add(number: int, meanwhile: threading.Thread | None = None) -> None:
            codec = WikiCodec()
            self.assertIsNone(journal_question(self.kb))
            with codec.locked(str(self.dumps)):
                now = codec.read(str(self.dumps))
                if meanwhile:
                    meanwhile.start()
                    meanwhile.join(0.3)  # it waits for the lock; without one it is done by now, and then lost
                now.upsert("node", rows(f"m{number}").table("node")[0])
                codec.write(str(self.dumps), now)
            files_apart(self.kb).rows()

        other = threading.Thread(target=add, args=(2,))
        add(1, other)
        other.join(SOON)
        self.assertEqual(len(self.codec.read(str(self.dumps)).table("node")), 3)


if __name__ == "__main__":
    unittest.main()
