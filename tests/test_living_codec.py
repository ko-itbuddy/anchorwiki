"""The codec of a command: where its database cannot serve, one that is made anew gives the same answer; other wikis are only looked at. All names are invented."""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters import peers  # noqa: E402
from gungye_wiki.adapters.cache._paths import default_cache_dir  # noqa: E402
from gungye_wiki.adapters.cache.view_cache import FolderViewCache  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import Apart, SqlDumpCodec, files_apart  # noqa: E402
from gungye_wiki.adapters.store import unit as unit_  # noqa: E402
from gungye_wiki.adapters.store.apart import StoredApart, rows_apart  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from gungye_wiki.adapters.store.living import NAME  # noqa: E402
from gungye_wiki.adapters.store.living_codec import LivingCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.application.follow_renames_uc import write_renamed  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER  # noqa: E402
from gungye_wiki.domain.record_date import record_dates  # noqa: E402
from gungye_wiki.domain.pack_schema import NO_PACK  # noqa: E402
from gungye_wiki.domain.peers import Identity, ListedKB  # noqa: E402
from tests.living_codec import said_by_files  # noqa: E402
from tests.rows_contract import A, B, CLOCK, D, PACK, SEED, node  # noqa: E402
from tests.test_files_opened import reading  # noqa: E402
from tests.links_here import LINKS, NO_LINKS  # noqa: E402


class _Wiki(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb, self.cache = self.home / "kb", self.home / "cache" / "rows"
        self.dir = str(self.kb / "dumps")
        Path(self.dir).mkdir(parents=True)
        with self.codec(self.cache).change(self.dir) as unit:
            for table, rows in SEED.items():
                unit.put(table, rows)
            self.assertEqual(unit.keep(), ())

    def codec(self, folder: Path | None) -> LivingCodec:
        first = RowsFirst(lambda: folder, PACK)
        return LivingCodec(SqlDumpCodec(DEFAULT_FORMAT, clock=CLOCK, first=first), first, CLOCK)

    def trace(self) -> dict[str, tuple[int, int]]:
        return {str(p.relative_to(self.kb)): (p.stat().st_mtime_ns, p.stat().st_size) for p in self.kb.rglob("*")}


class TestWithoutItsDatabase(_Wiki):
    def the_same(self, folder: Path | None, text: str | None = None) -> None:
        """What the codec says with this folder is what the parser of the files reads, after each of its changes. `text`: what this
        computer has of each passage beside them."""
        codec = self.codec(folder)
        for label in ("one", "two"):
            with codec.change(self.dir) as unit:
                unit.put("node", [node(A, label=label)])
                self.assertEqual(unit.keep(), ())
            wanted = said_by_files(self.dir)
            self.assertEqual([c["text"] for c in wanted.rows.table("chunk")], [None, None])
            wanted.rows.set_table("chunk", [{**c, "text": text} for c in wanted.rows.table("chunk")])
            with codec.look(self.dir) as unit:
                self.assertEqual(unit.get("node", (A,))["label"], label)
                self.assertEqual(
                    (unit.everything().to_dict(), unit.mark(), unit.uids(), unit.times(), unit.notes(), unit.format_errors()),
                    (wanted.rows.to_dict(), wanted.fingerprint, wanted.uids, wanted.times, wanted.notes, wanted.format_errors))
            keys = [f"node:{A}", f"node:{B}"]
            self.assertEqual(codec.fingerprint(self.dir), wanted.fingerprint)
            self.assertEqual(codec.record_dates(self.dir, keys, CLOCK.now()), record_dates(keys, wanted.rows, wanted.times, CLOCK.now()))

    def test_with_it(self) -> None:
        self.the_same(self.cache, "it runs")

    def test_nothing_may_be_kept(self) -> None:
        self.the_same(None)

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "getuid") or os.getuid() == 0, "rights keep nobody out here")
    def test_a_cache_that_nobody_can_write(self) -> None:
        self.cache.parent.chmod(0o500)
        self.addCleanup(self.cache.parent.chmod, 0o700)
        self.the_same(self.cache.parent / "other")

    def test_a_file_that_is_no_database(self) -> None:
        (self.cache / NAME).write_bytes(b"no database at all" * 500)
        self.the_same(self.cache)

    def test_a_page_that_something_changed(self) -> None:
        with closing(sqlite3.connect(self.cache / NAME)) as conn:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        path = self.cache / NAME
        data = path.read_bytes()
        self.assertIn(b"fn.app", data)
        path.write_bytes(data.replace(b"fn.app", b"fn.bad"))
        with self.codec(self.cache).look(self.dir) as unit:
            self.assertIsNotNone(unit.get("node", (A,)))
        self.the_same(self.cache)

    def test_another_version_of_the_program(self) -> None:
        with closing(sqlite3.connect(self.cache / NAME)) as conn, conn:
            conn.execute("UPDATE build_info SET value = 'another' WHERE key = 'made_by'")
        self.the_same(self.cache, "it runs")

    def test_files_that_go_back_after_a_write_of_another_place(self) -> None:
        with self.codec(self.cache).look(self.dir) as unit:
            label = unit.get("node", (A,))["label"]
        before = {path: path.read_bytes() for path in Path(self.dir).glob("*.sql")}
        with self.codec(None).change(self.dir) as unit:
            unit.put("node", [node(A, label="other")])
            self.assertEqual(unit.keep(), ())
        for path, data in before.items():
            path.write_bytes(data)
        with self.codec(self.cache).look(self.dir) as unit:
            self.assertEqual(unit.get("node", (A,))["label"], label)

    def test_a_fault_of_one_table_does_not_hide_another(self) -> None:
        path = Path(self.dir) / "node.sql"
        path.write_bytes(path.read_bytes() + b"no line of ours\n")
        for codec in (self.codec(self.cache), self.codec(None)):
            with codec.look(self.dir, "source") as unit:
                self.assertEqual(len(unit.find("source")), len(SEED["source"]))
            with self.assertRaisesRegex(ValueError, "node.sql:"), codec.look(self.dir):
                pass

    def test_the_sources_are_told_before_anybody_accepted_the_pack(self) -> None:
        delete_rows(self.codec(self.cache), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True)
        with self.codec(self.cache).look(self.dir) as unit:
            sources, mark = unit.find("source"), unit.mark()
        before, first = self.trace(), RowsFirst(lambda: None, NO_PACK)
        with LivingCodec(SqlDumpCodec(DEFAULT_FORMAT, clock=CLOCK), first, CLOCK).look_at_some(self.dir, "source") as unit:
            self.assertEqual((unit.find("source"), unit.mark(), unit.deletions().keys()), (sources, mark, {f"node:{D}"}))
            with self.assertRaises(ValueError):
                unit.find("node")
        self.assertEqual(self.trace(), before)

    def test_a_folder_that_is_not_there_has_no_rows_and_is_not_made(self) -> None:
        nowhere = self.home / "nowhere" / "dumps"
        for tables in ((), ("source",)):
            with self.codec(self.cache).look(str(nowhere), *tables) as unit:
                self.assertEqual(unit.find("source"), [])
        with self.codec(self.cache).look(str(nowhere)) as unit:
            self.assertEqual((unit.format_errors(), unit.mark()), (["empty input"], self.codec(self.cache).fingerprint(str(nowhere))))
        self.assertFalse(nowhere.parent.exists())

    def test_a_file_with_rows_that_is_gone_is_told_without_git(self) -> None:
        for name in ("evidence", "review", "row_time"):
            path = Path(self.dir) / f"{name}.sql"
            with self.codec(self.cache).look(self.dir) as unit:
                whole, data = unit.everything().to_dict(), path.read_bytes()
            self.assertTrue(data, name)
            path.unlink()
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"{name}.sql is not there although it had rows"):
                with self.codec(self.cache).change(self.dir) as unit:
                    unit.put("node", [node(A, label="without it")])
                    unit.keep()
            with self.subTest(name), self.assertRaisesRegex(ValueError, f"{name}.sql is not there although it had rows"), self.codec(self.cache).look(self.dir):
                pass
            self.assertFalse(path.exists())
            path.write_bytes(data)
            with self.codec(self.cache).look(self.dir) as unit:
                self.assertEqual(unit.everything().to_dict(), whole)

    def test_an_empty_file_says_that_its_rows_are_meant_to_be_gone(self) -> None:
        (Path(self.dir) / "review.sql").write_bytes(b"")
        with self.codec(self.cache).look(self.dir) as unit:
            self.assertEqual(unit.find("review"), [])

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_file_that_is_a_link_is_refused(self) -> None:
        path, elsewhere = Path(self.dir) / "node.sql", self.home / "elsewhere.sql"
        for folder in (self.cache, None):
            path.replace(elsewhere)
            path.symlink_to(elsewhere)
            before = elsewhere.read_bytes()
            with self.assertRaisesRegex(ValueError, "node.sql is a link"), self.codec(folder).look(self.dir):
                pass
            with self.assertRaisesRegex(ValueError, "node.sql is a link"), self.codec(folder).change(self.dir) as unit:
                unit.put("node", [node(A, label="through the link")])
                unit.keep()
            self.assertEqual(elsewhere.read_bytes(), before)
            path.unlink()
            elsewhere.replace(path)


class TestInMemory(_Wiki):
    """Where the cache does not serve, the same database is made in memory."""

    def labels(self, codec: LivingCodec) -> list[Any]:
        with codec.look(self.dir) as unit:
            return [row["label"] for row in unit.find("node", id=(A, B))]

    def test_nothing_may_be_kept(self) -> None:
        shutil.rmtree(self.cache)
        one = self.codec(None)
        for label, codec in (("one", one), ("two", one), ("three", one), ("four", self.codec(None))):
            with codec.change(self.dir) as unit:
                unit.put("node", [node(A, label=label)])
                self.assertEqual(unit.keep(), ())
            self.assertEqual(self.labels(codec)[0], label)
        self.assertEqual([path for path in self.home.rglob("*") if path.name.startswith(NAME) or path.name == ":memory:"], [])

    def test_two_that_write_in_turn_or_at_once_lose_no_row(self) -> None:
        """Each command has a memory of its own, and threads of one command share it."""
        one, two = self.codec(None), self.codec(None)
        failed: list[BaseException] = []

        def add(codec: LivingCodec, name: str) -> None:
            try:
                with codec.change(self.dir) as unit:
                    unit.put("node", [node(f"fn.app/{name}.py::run")])
                    self.assertEqual(unit.keep(), ())
            except BaseException as exc:
                failed.append(exc)

        add(one, "a1")
        add(two, "b1")
        add(one, "a2")
        threads = [threading.Thread(target=add, args=(codec, name)) for codec, name in ((one, "a3"), (one, "a4"), (two, "b2"))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failed, [])
        wanted = {f"fn.app/{name}.py::run" for name in ("a1", "a2", "a3", "a4", "b1", "b2")}
        for codec in (one, two, self.codec(None)):
            with codec.look(self.dir) as unit:
                self.assertLessEqual(wanted, {row["id"] for row in unit.find("node")})

    def looked_at_during_a_change(self, folder: Path | None) -> None:
        codec = self.codec(folder)
        before = self.labels(codec)
        with codec.change(self.dir) as unit:
            unit.put("node", [node(A, label="new")])
            self.assertEqual(self.labels(codec), before)
            self.assertEqual(unit.keep(), ())
        self.assertEqual(self.labels(codec), ["new", before[1]])

    def test_a_look_during_a_change_gives_the_stored_rows(self) -> None:
        self.looked_at_during_a_change(self.cache)

    def test_a_look_during_a_change_in_memory_gives_the_stored_rows(self) -> None:
        self.looked_at_during_a_change(None)

    def test_a_place_that_fails_during_a_change_loses_no_row_of_it(self) -> None:
        real, failed = unit_.apply, []

        def full(db: Any, *more: Any) -> None:
            if not failed:
                failed.append(real(db, *more))
                raise sqlite3.OperationalError("database or disk is full")
            real(db, *more)

        with mock.patch.object(unit_, "apply", full), self.codec(self.cache).change(self.dir) as unit:
            unit.put("node", [node(A, label="kept")])
            unit.take("edge", [(row["src"], row["rel"], row["dst"]) for row in unit.find("edge", src=B)])
            self.assertEqual(unit.keep(), ())
        self.assertEqual(len(failed), 1)
        for codec in (self.codec(self.cache), self.codec(None)):
            with codec.look(self.dir) as seen:
                self.assertEqual((seen.get("node", (A,))["label"], seen.find("edge", src=B)), ("kept", []))


class TestMovedIds(_Wiki):
    def renamed(self, new: str, **wrong: Any) -> None:
        with self.codec(self.cache).look(self.dir) as unit:
            rows, mark = unit.everything().copy(), unit.mark()
        rows.upsert("node", node(new, **wrong))
        write_renamed(LocalFS(ROOT), self.codec(self.cache), str(self.kb), self.dir, rows, {D: new}, {}, mark)

    def test_the_table_of_ids_that_a_change_writes(self) -> None:
        """A deletion follows it, by the files and by the database."""
        self.assertTrue(delete_rows(self.codec(self.cache), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True).ok)
        with self.assertRaises(ValueError):
            self.renamed("fn.app/first.py::run", attrs_json='{"no_field": "x"}')
        self.renamed("fn.app/moved.py::run")
        said = []
        for codec in (self.codec(self.cache), self.codec(None)):
            with codec.look(self.dir) as unit:
                said.append((unit.find("node"), unit.mark(), unit.deletions().keys(), unit.deletions().moves))
        self.assertEqual(*said)
        self.assertEqual(len(list(self.kb.glob("id-migration-*.json"))), 1, "the refused one gave its name to the next")


class TestAnotherWiki(_Wiki):
    def setUp(self) -> None:
        super().setUp()
        self.assertTrue(delete_rows(self.codec(self.cache), self.dir, PACK, CLOCK, [f"node:{D}"], reason="nothing calls it", apply=True).ok)
        with self.codec(self.cache).look(self.dir):  # its own command, and stamps that are old enough
            pass

    def both(self, kind: type) -> Apart | StoredApart:
        found, files = rows_apart(self.kb, self.cache), files_apart(self.kb)
        self.assertIsInstance(found, kind)
        self.assertEqual(found.mark(), files.mark())
        for only in ((), ("source",), ("node", "edge"), ("chunk",), ("evidence",)):
            told, wanted = ({t: [dict(row) for row in rows] for t, rows in one.rows(*only).items() if rows} for one in (found, files))
            if "chunk" in wanted:
                self.assertEqual({c.pop("text", None) for c in told["chunk"]}, {"it runs"} if kind is StoredApart else {None})
                self.assertEqual({c.pop("text", None) for c in wanted["chunk"]}, {None})  # the files hold none
            # the values of each row; the columns come in the order of their reader
            self.assertEqual(*({t: sorted(repr(sorted(row.items())) for row in rows) for t, rows in one.items()} for one in (told, wanted)))
        return found

    def of_deletions(self) -> set[str]:
        """The files that say what is deleted. A deleted row of the database is read there and nowhere else."""
        return {path.name for path in Path(self.dir).glob("deleted_row*.sql")}

    def test_its_database_says_what_its_files_say(self) -> None:
        before = self.trace()
        with reading(self.kb) as opened:
            found = rows_apart(self.kb, self.cache)
            found.mark()
        self.assertEqual(opened, {})
        with reading(self.kb) as opened:
            self.assertIn(D, [row["id"] for row in found.rows()["node"]], "what it deleted it still does not want to be told")
        self.assertEqual(opened, {name: 1 for name in self.of_deletions()})
        self.both(StoredApart)
        self.assertEqual(self.trace(), before)

    def files_answer(self, change: Callable[[], Any]) -> None:
        found = rows_apart(self.kb, self.cache)
        change()
        with self.assertRaisesRegex(ValueError, "changed while it was read"):
            found.rows()
        before, database = self.trace(), (self.cache / NAME).read_bytes()
        self.both(Apart)
        self.assertEqual((self.trace(), (self.cache / NAME).read_bytes()), (before, database))

    def test_files_that_changed_since_answer_themselves(self) -> None:
        path = Path(self.dir) / "node.sql"
        self.files_answer(lambda: path.write_bytes(path.read_bytes().replace(b"'run'", b"'pulled'", 1)))

    def test_a_write_that_waits_to_be_moved_is_read(self) -> None:
        journal = self.kb / ".state" / "dumps-journal"

        def wait() -> None:
            journal.mkdir()
            (journal / "node.sql").write_bytes((Path(self.dir) / "node.sql").read_bytes().replace(b"'run'", b"'waits'", 1))
            (journal / "COMMIT").write_text("node.sql", encoding="utf-8")

        self.files_answer(wait)

    def test_a_public_wiki_compares_with_a_private_one_and_keeps_no_row_of_it(self) -> None:
        self.cache = FolderViewCache(default_cache_dir() / "views", self.kb, self.kb).rows_folder() or self.cache
        with self.codec(self.cache).look(self.dir):
            pass
        (self.kb / "kb.toml").write_text(f'[kb]\nid = "{"a" * 32}"\nname = "shop"\nvisibility = "private"\n', encoding="utf-8")
        home = self.home / "home"
        home.mkdir()
        listed = (ListedKB("shop", str(self.kb), "a" * 32, True),)
        before = self.trace()
        with mock.patch.object(peers, "read_list", return_value=listed), reading(self.kb) as opened:
            guard = peers.PeersOfThisMachine(home, Identity("b" * 32, "home", "public"))
            state = guard.state()
            self.assertEqual((guard.blind(), set(opened)), ("", self.of_deletions()))
            self.assertIn(files_apart(self.kb).mark(), state)
        self.assertEqual(self.trace(), before)
        self.assertEqual(list(home.rglob("*")), [])
        self.assertFalse(FolderViewCache(default_cache_dir() / "views", home, home).kept.exists())

    def test_without_a_database_nothing_is_made(self) -> None:
        for folder in (None, self.home / "none"):
            self.assertIsInstance(rows_apart(self.kb, folder), Apart)
        self.assertFalse((self.home / "none").exists())
        self.assertEqual({t for t in rows_apart(self.kb, self.cache).rows() if t not in TABLE_ORDER}, set())


if __name__ == "__main__":
    unittest.main()
