"""Which files of the dumps changed: none is opened that did not, and none that did is passed over."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.codec import compression  # noqa: E402
from gungye_wiki.adapters.codec.on_disk import files_in  # noqa: E402
from gungye_wiki.adapters.system.change_time import changed_ns  # noqa: E402
from gungye_wiki.adapters.store import stamps  # noqa: E402
from gungye_wiki.adapters.store.file_tables import DumpFile, keep_stamps  # noqa: E402
from gungye_wiki.adapters.store.rows import Writing, make_tables  # noqa: E402
from gungye_wiki.domain.table_files import path_of, staged_as  # noqa: E402

SECOND = 1_000_000_000
TICK = 100  # ns: the disks of Windows count in this step, so a time that differs by less is the same time there
THEN = 1_790_000_000 * SECOND + 1_234_567 * TICK  # the time of the files here
LATER = THEN + 3600 * SECOND
_OPENED: list[str] | None = None


def _note_opened(event: str, args: tuple[object, ...]) -> None:
    if _OPENED is not None and event == "open" and str(args[0]).endswith(".sql"):
        _OPENED.append(Path(str(args[0])).name)


sys.addaudithook(_note_opened)  # nothing takes a hook away again: it does nothing while no test counts


class StampsTest(unittest.TestCase):
    def setUp(self) -> None:
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.base = Path(home.name) / "dumps"
        self.base.mkdir()
        self.known: dict[str, stamps.Stamp] = {}
        self._write("node", b"one\n")
        self._write("edge", b"two\n")

    def _write(self, table: str, data: bytes, at: int = THEN) -> Path:
        path = self.base / f"{table}.sql"
        path.write_bytes(data)
        os.utime(path, ns=(at, at))
        return path

    def _look(self, now: int = LATER) -> tuple[stamps.Found, list[str]]:
        """What is found, and the files that were opened for it. The stamps are known from then on."""
        global _OPENED
        opened: list[str] = []
        _OPENED = opened
        try:
            found = stamps.look(self.base, self.known, lambda: now)
        finally:
            _OPENED = None
        self.known = found.stamps
        return found, opened

    def test_nothing_is_opened_while_nothing_changed(self) -> None:
        found, opened = self._look()
        self.assertEqual((found.contents, sorted(opened)), ({"node": b"one\n", "edge": b"two\n"}, ["edge.sql", "node.sql"]))
        before = self.known
        found, opened = self._look(LATER + SECOND)
        self.assertEqual((found.changed, opened, found.stamps), (frozenset(), [], before))

    def test_one_file_is_opened_when_one_changed(self) -> None:
        self._look()
        self._write("node", b"three\n", THEN + SECOND)
        found, opened = self._look()
        self.assertEqual((found.contents, opened), ({"node": b"three\n"}, ["node.sql"]))
        self.assertEqual(self._look()[1], [])

    def test_the_same_size_and_time_with_another_content(self) -> None:
        """`ctime_ns` tells it: nobody can set that one."""
        self._look()
        before = self.known["node"]
        time.sleep(stamps._STEP / SECOND)  # `ctime_ns` counts in steps, too: two writes within one have the same time
        self._write("node", b"eno\n")
        found, opened = self._look()
        self.assertEqual((self.known["node"].size, self.known["node"].mtime_ns), (before.size, before.mtime_ns))
        self.assertEqual((found.contents, opened), ({"node": b"eno\n"}, ["node.sql"]))

    def test_a_disk_that_does_not_tell_when_a_file_was_changed(self) -> None:
        """FAT and some network drives. The files are opened each time, and one import still sees that nothing moved under it."""
        with mock.patch.object(stamps, "changed_ns", lambda *_: 0):
            self._look()
            self.assertFalse(self.known["node"].trusted)
            self.assertTrue(stamps.still(self.base, self.known, []))
            self._write("node", b"eno\n")
            found, opened = self._look()
        self.assertEqual((found.contents, sorted(opened)), ({"node": b"eno\n"}, ["edge.sql", "node.sql"]))

    def test_a_look_stands_in_nobodys_way(self) -> None:
        path = self.base / "node.sql"
        with path.open("ab") as writer:
            writer.write(b"more\n")
            self.assertGreater(changed_ns(path, path.lstat()), 0)
        os.replace(path, self.base / "term.sql")
        self.assertEqual(set(self._look()[0].stamps), {"edge", "term"})

    def test_each_part_of_the_stamp_tells_a_change(self) -> None:
        self._look()
        stamp = self.known["node"]._replace(blob="x")
        for part, changed in (
            ("size", stamp._replace(size=5)),
            ("mtime_ns", stamp._replace(mtime_ns=THEN - 1)),
            ("ctime_ns", stamp._replace(ctime_ns=1)),
            ("inode", stamp._replace(inode="1")),
        ):
            with self.subTest(part):
                known = {**self.known, "node": changed}
                self.assertEqual(stamps.look(self.base, known, lambda: LATER).changed, {"node"})

    def test_a_copy_that_keeps_the_old_times(self) -> None:
        self._look()
        other = self.base / "other"
        other.write_bytes(b"eno\n")
        os.utime(other, ns=(THEN, THEN))
        os.replace(other, self.base / "node.sql")
        self.assertEqual(self._look()[0].contents, {"node": b"eno\n"})

    def test_a_change_within_the_step_of_the_clock(self) -> None:
        """Looked at just after a change, a file can change again and keep all its times: here none of them differs."""
        self._look(THEN + 19_999_999)
        self.assertFalse(self.known["node"].trusted)
        data = b"eno\n"
        with mock.patch.object(compression, "read_dump_with_mode", return_value=(data, "none")):
            found, _ = self._look(THEN + 20_000_000)
        self.assertEqual(found.contents, {"node": data, "edge": data})
        self.assertTrue(self.known["node"].trusted)

    def test_from_which_moment_a_stamp_is_trusted(self) -> None:
        whole = 1_790_000_000 * SECOND
        for at, step in ((THEN, 20_000_000), (whole, 2 * SECOND), (whole + 1, 20_000_000)):
            for seen, trusted in ((at + step - 1, False), (at + step, True), (at - SECOND, False), (0, False)):
                with self.subTest(at=at, seen=seen):
                    self.assertEqual(stamps.Stamp(1, at, 1, "1", "x", seen).trusted, trusted)

    def test_a_rename_does_not_make_a_file_fresh(self) -> None:
        """Each file that we write is renamed into its place, and that renews `ctime_ns` alone."""
        stamp = stamps.Stamp(1, THEN, THEN + SECOND, "1", "x", THEN + SECOND)
        self.assertTrue(stamp.trusted)
        self.assertFalse(stamp.same_file(stamp._replace(ctime_ns=THEN)), "a time that was put back shows")

    def test_a_time_to_come_is_never_trusted(self) -> None:
        self._write("node", b"one\n", LATER + SECOND)
        self._look()
        self.assertEqual(self._look()[1], ["node.sql"])

    def test_the_same_content_under_other_times_only_renews_the_stamp(self) -> None:
        self._look()
        blob = self.known["node"].blob
        for data in (b"one\n", b"one\r\n"):
            with self.subTest(data=data):
                self._write("node", data, THEN + len(data) * TICK)
                found, opened = self._look()
                self.assertEqual((found.changed, opened, self.known["node"].blob), (frozenset(), ["node.sql"], blob))
                self.assertEqual(self._look()[1], [])

    def test_a_file_that_is_gone_or_new(self) -> None:
        self._look()
        os.unlink(self.base / "node.sql")
        self._write("term", b"")
        found, opened = self._look()
        self.assertEqual((found.changed, found.gone, found.contents, opened), ({"node", "term"}, {"node"}, {"term": b""}, ["term.sql"]))
        os.unlink(self.base / "edge.sql")
        os.unlink(self.base / "term.sql")
        self.base.rmdir()
        self.assertEqual(self._look()[0].gone, {"edge", "term"})

    def test_a_link_is_refused_and_a_folder_is_no_file(self) -> None:
        (self.base / "folder.sql").mkdir()
        self.assertNotIn("folder", self._look()[0].stamps)
        path = self.base / "term.sql"
        try:
            path.symlink_to(self.base / "node.sql")
        except OSError:
            self.skipTest("this machine lets nobody make links")
        with self.assertRaisesRegex(ValueError, "^term.sql is a link; a dump must be a file of its own$"):
            self._look()

    def test_a_missing_dump_folder_has_no_files(self) -> None:
        self.assertEqual(files_in(self.base.parent / "missing"), {})

    def test_a_dump_folder_link_is_refused_with_or_without_its_target(self) -> None:
        link = self.base.parent / "linked"
        try:
            link.symlink_to(self.base, target_is_directory=True)
        except OSError:
            self.skipTest("this machine lets nobody make links")
        with self.assertRaisesRegex(ValueError, "^linked is a link"):
            files_in(link)
        self.base.rename(self.base.with_name("moved"))
        self.assertFalse(link.exists())
        with self.assertRaisesRegex(ValueError, "^linked is a link"):
            files_in(link)

    def test_the_number_of_a_content_is_that_of_git(self) -> None:
        for data in (b"", b"one\n", "한글 '\n".encode()):
            git = subprocess.run(["git", "hash-object", "--no-filters", "--stdin"], input=data, capture_output=True, check=True, cwd=self.base)
            self.assertEqual(stamps.blob_of(data), git.stdout.decode().strip())
        self.assertEqual(stamps.blob_of(b"a\r\nb\r"), stamps.blob_of(b"a\nb\r"))

    def test_the_fingerprint_names_the_contents_alone(self) -> None:
        self._look()
        state = stamps.state_of(self.known)
        self.assertEqual(stamps.state_of(dict(reversed(self.known.items()))), state)
        self._write("term", b"")
        self._write("node", b"one\r\n", THEN + SECOND)
        self._look()
        self.assertEqual(stamps.state_of(self.known), state, "an empty file and other line ends say nothing")
        self._write("term", b"one\n")
        os.unlink(self.base / "node.sql")
        self._look()
        self.assertNotEqual(stamps.state_of(self.known), state, "the same content under another name is another state")

    def test_the_stamps_are_kept(self) -> None:
        with closing(sqlite3.connect(":memory:", isolation_level=None)) as conn:
            db = Writing(conn)
            make_tables(db, [DumpFile])
            self._look()
            self.known["node"] = self.known["node"]._replace(inode=str(2**127))
            keep_stamps(db, self.known)
            self.assertEqual(stamps.kept(conn), self.known)
            before = conn.total_changes
            keep_stamps(db, self.known)
            self.assertEqual(conn.total_changes, before, "nothing is written while nothing differs")
            other = {"edge": self.known["edge"]._replace(seen_ns=1), "term": self.known["node"]}
            keep_stamps(db, other)
            self.assertEqual(stamps.kept(conn), other)

    def test_other_files_beside_the_tables(self) -> None:
        beside = self.base.parent / "id-migration-1.json"
        beside.write_bytes(b"{}")
        os.utime(beside, ns=(THEN, THEN))
        alone = stamps.look(self.base, {}, lambda: LATER)
        found = stamps.look(self.base, {}, lambda: LATER, stamps.migrations(self.base))
        self.assertEqual(found.contents.keys() - alone.contents.keys(), {"id-migration-1.json"})
        self.assertEqual(stamps.state_of(found.stamps), stamps.state_of(alone.stamps))
        self.assertTrue(stamps.still(self.base, found.stamps, [beside]))
        self.assertFalse(stamps.still(self.base, found.stamps, []))

    def test_whether_all_files_are_still_the_same(self) -> None:
        self._look()
        self.assertTrue(stamps.still(self.base, self.known, []))
        self._write("term", b"")
        self.assertFalse(stamps.still(self.base, self.known, []))
        os.unlink(self.base / "term.sql")
        self.assertTrue(stamps.still(self.base, self.known, []))
        self._write("node", b"one\n", THEN + TICK)
        self.assertFalse(stamps.still(self.base, self.known, []))

    def test_the_clock_is_that_of_the_file_system(self) -> None:
        path = self.base.parent / "clock"
        now = stamps.clock_at(path)
        first = now()
        os.utime(path, ns=(THEN, THEN))
        self.assertGreaterEqual(now(), first)
        self.assertEqual(stamps.clock_at(self.base.parent / "no folder" / "clock")(), 0)
        path.unlink()
        try:
            path.symlink_to(self.base / "node.sql")
        except OSError:
            return
        with self.assertRaisesRegex(ValueError, "is a link"):
            now()

    def test_staged_retries_until_coarse_clock_passes_step(self) -> None:
        staged_path = self.base / staged_as(path_of("node"))
        staged_path.parent.mkdir(parents=True, exist_ok=True)
        staged_path.write_bytes(b"one\n")
        os.utime(staged_path, ns=(THEN, THEN))
        ticks = iter([THEN + 5_000_000, THEN + 16_000_000, THEN + 19_000_000, THEN + stamps._STEP])
        with mock.patch.object(stamps.time, "sleep") as slept:
            found = stamps.staged(self.base, {"node": stamps.blob_of(b"one\n")}, lambda: next(ticks))
        self.assertEqual(slept.call_count, 3)
        self.assertTrue(found["node"].trusted)

    def test_staged_stops_waiting_when_clock_stalls(self) -> None:
        staged_path = self.base / staged_as(path_of("node"))
        staged_path.parent.mkdir(parents=True, exist_ok=True)
        staged_path.write_bytes(b"one\n")
        os.utime(staged_path, ns=(THEN, THEN))
        with mock.patch.object(stamps.time, "sleep") as slept:
            found = stamps.staged(self.base, {"node": stamps.blob_of(b"one\n")}, lambda: THEN + 1_000_000)
        self.assertEqual(slept.call_count, 10)
        self.assertFalse(found["node"].trusted)


if __name__ == "__main__":
    unittest.main()
