"""Several processes read and write one living database at the same time: nobody is refused, nobody sees half a change, no row is lost."""

from __future__ import annotations

import ast
import json
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Iterator
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store import living  # noqa: E402
from gungye_wiki.adapters.store.living import LivingDatabase, NotLiving, rows_in  # noqa: E402
from gungye_wiki.domain.faults import RowsRefused  # noqa: E402
from gungye_wiki.domain.model import TABLE_SPECS, Rows  # noqa: E402
from gungye_wiki.domain.record_date import all_times  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
ROUNDS, READERS, WRITERS = 12, 1, 2  # two that write are enough to lose a row
# A process that is ended with all its work done and nothing committed; its small cache has written pages into the side file by then.
ENDED = """
import os, sys
sys.path.insert(0, sys.argv[1])
import tests
from gungye_wiki.adapters.store import living
from tests.test_living_database import PACK, loaded
connect = living.LivingDatabase._connect
def small(self, checks=True):
    conn = connect(self, checks)
    conn.execute("PRAGMA cache_size = 1")
    return conn
living.LivingDatabase._connect = small
living.LivingDatabase.note_state = lambda *given: os._exit(9)
if sys.argv[4] == "whole":
    living.WHOLE = 10 ** 9
database = living.LivingDatabase(living.Path(sys.argv[2]), PACK)
database.bring_up("another state", lambda: loaded(living.Path(sys.argv[3])))
"""


def loaded(files: Path):
    state = WikiCodec().load(str(files))
    return state.rows, state.fingerprint, state.uids, all_times(state.rows, state.times)


def one_file(path: Path) -> bytes:
    """The database with nothing left in its side file."""
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    conn.close()
    return path.read_bytes()


def roots(whole: bytes) -> dict[str, int]:
    """The first page of every table and index."""
    with tempfile.TemporaryDirectory() as home:
        place = Path(home) / "x.db"
        place.write_bytes(whole)
        with closing(sqlite3.connect(place)) as conn:
            return {"sqlite_schema": 1, **dict(conn.execute("SELECT name, rootpage FROM sqlite_master WHERE rootpage > 0"))}


def leaves(whole: bytes, no: int, size: int) -> Iterator[int]:
    """The pages below this one that hold rows, by the file format of SQLite. Its table `dbstat` is not in every build."""
    page, head = whole[(no - 1) * size:no * size], 100 if no == 1 else 0
    if page[head] in (10, 13):
        yield no
        return
    cells = [int.from_bytes(page[at:at + 2], "big") for at in range(head + 12, head + 12 + 2 * int.from_bytes(page[head + 3:head + 5], "big"), 2)]
    for at in (*cells, head + 8):
        yield from leaves(whole, int.from_bytes(page[at:at + 4], "big"), size)


def with_a_changed_letter(whole: bytes, name: str) -> bytes:
    """The database as a disk gives it that changed one letter in a page of this table or index."""
    size = {1: 65536}.get(said := int.from_bytes(whole[16:18], "big"), said)
    for no in leaves(whole, roots(whole)[name], size):
        if found := re.search(rb"[a-z]{4}", whole[(no - 1) * size:no * size]):
            at = (no - 1) * size + found.start()
            return whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1:]
    raise AssertionError(f"no letter in {name}")


def node(name: str) -> dict:
    return {"id": name, "type": "function", "label": name, "summary": "", "attrs_json": json.dumps({"path": "a.py", "symbol": name}), "origin": "extract", "confidence": "heuristic"}


def invented(nodes: dict, passages: dict) -> Rows:
    """Rows of one source: `nodes` name -> (label, summary), `passages` name -> (path, text)."""
    rows = Rows.empty()
    rows.set_table("source", [{"name": "s", "kind": "code", "location": "../x", "main_branch": None, "settings_json": "{}"}])
    rows.set_table("node", [{**node(f"fn.{n}"), "label": label, "summary": summary} for n, (label, summary) in sorted(nodes.items())])
    cols = TABLE_SPECS["chunk"][0]
    rows.set_table("chunk", [
        {c: "" for c in cols} | {"chunk_id": name, "source": "s", "anchor_json": "{}", "locator_json": json.dumps({"path": path, "section": "root"}), "text": text, "parent_id": None}
        for name, (path, text) in sorted(passages.items())
    ])
    return rows


def parts_of(data: bytes, words: set[str]) -> int:
    """How many places hold the last ten letters of one of these words: a search table keeps only the end of a word that
    begins as the one before it."""
    ends = {w[-10:].encode() for w in words}
    return sum(run[i:i + 10] in ends for run in re.findall(rb"[a-z]{10,}", data.lower()) for i in range(len(run) - 9))


def work(kind: str, name: str, home: Path) -> dict:
    """What one process does, `ROUNDS` times."""
    codec, database = WikiCodec(), LivingDatabase(home / "cache", PACK)
    files, done = home / "kb" / "dumps", 0
    seen: list = []
    while done < ROUNDS:
        if kind == "write":
            with codec.locked(str(files)):  # the outer lock; it is given back before the database is asked
                rows = codec.load(str(files)).rows
                rows.upsert("node", node(f"fn.new::{name}_{done}"))
                codec.write(str(files), rows)
        database.bring_up(codec.fingerprint(str(files)), lambda: loaded(files))
        with database.reading() as conn:
            fingerprint = conn.execute("SELECT value FROM build_info WHERE key = 'fingerprint'").fetchone()[0]
            first = conn.execute("SELECT count(*) FROM node").fetchone()[0]
            time.sleep(0.01)  # time for a writer to come in between
            seen.append([fingerprint, first, conn.execute("SELECT count(*) FROM node").fetchone()[0],
                         conn.execute("SELECT count(*) FROM node_attr WHERE field = 'symbol'").fetchone()[0]])
        done += 1
    return {"kind": kind, "name": name, "done": done, "seen": seen}


class LivingDatabaseTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = self.home / "kb" / "dumps"
        shutil.copytree(ROOT / "examples" / "shop" / "kb", self.home / "kb", ignore=tests.AS_IN_GIT)
        self.database = LivingDatabase(self.home / "cache", PACK)
        self.codec = WikiCodec()

    def bring_up(self) -> str:
        return self.database.bring_up(self.codec.fingerprint(str(self.files)), lambda: loaded(self.files))

    def add(self, name: str, **more) -> None:
        rows = self.codec.load(str(self.files)).rows
        rows.upsert("node", {**node(name), **more})
        self.codec.write(str(self.files), rows)

    def test_it_follows_the_files(self) -> None:
        self.assertEqual([self.bring_up(), self.bring_up()], ["whole", "same"])
        self.add("fn.new::a")
        self.assertEqual([self.bring_up(), self.bring_up()], ["changed", "same"])
        with self.database.reading() as conn:
            rows, uids = rows_in(conn)
        state = self.codec.load(str(self.files))
        self.assertEqual(rows.table("node"), state.rows.table("node"))
        self.assertEqual({k: v for k, v in uids.items() if k in state.uids}, {k: v for k, v in state.uids.items()})
        with mock.patch.object(living, "INDEX_VERSION", -1):
            self.database = LivingDatabase(self.home / "cache", PACK)
            self.assertEqual(self.bring_up(), "whole")

    def test_broken_rows_leave_the_state_before(self) -> None:
        self.bring_up()
        rows = Rows.empty()
        rows.set_table("node", [{**node("fn.x"), "type": "nosuch"}])
        with self.assertRaisesRegex(RowsRefused, "'nosuch' is no type"):
            self.database.bring_up("other", lambda: (rows, "other", {}, None))
        self.assertEqual(self.bring_up(), "same")

    def test_a_file_that_is_no_database_is_made_anew_and_a_place_that_holds_none_is_told(self) -> None:
        self.bring_up()
        self.database.path.write_bytes(b"no database " * 1000)
        self.assertEqual(self.bring_up(), "whole")
        (self.home / "file").write_text("x")
        with self.assertRaises(NotLiving):
            LivingDatabase(self.home / "file" / "below", PACK).bring_up("x", lambda: loaded(self.files))

    def test_who_finds_it_up_to_date_needs_no_peewee(self) -> None:
        self.bring_up()
        with mock.patch.dict(sys.modules, {"peewee": None, "gungye_wiki.adapters.store.rows": None, "gungye_wiki.adapters.store.sync": None}):
            self.assertEqual(self.bring_up(), "same")
            with self.assertRaises(ImportError):  # what writes does need it
                self.database.bring_up("other", lambda: loaded(self.files), anew=True)

    def test_a_place_without_a_write_ahead_log_holds_none(self) -> None:
        """SQLite answers a wish for WAL with the way it keeps then, without an error."""
        connect = sqlite3.connect
        with mock.patch.object(living.sqlite3, "connect", lambda place, **options: connect(":memory:", **options)), \
                self.assertRaisesRegex(NotLiving, "write-ahead log"):
            self.database.bring_up("x", lambda: loaded(self.files))

    def test_a_copy_is_one_plain_file(self) -> None:
        self.bring_up()
        place = self.home / "plain.db"
        self.assertFalse(self.database.copy_to(place, "another state"))
        self.assertFalse(place.exists())
        self.assertTrue(self.database.copy_to(place, self.codec.fingerprint(str(self.files))))
        conn = sqlite3.connect(place)
        self.assertEqual((conn.execute("PRAGMA journal_mode").fetchone()[0], conn.execute("PRAGMA integrity_check").fetchone()[0]), ("delete", "ok"))
        conn.close()
        self.assertEqual(sorted(p.name for p in self.home.iterdir() if p.name.startswith("plain")), ["plain.db"])

    def test_a_process_that_is_ended_in_the_middle_leaves_the_state_before(self) -> None:
        self.bring_up()
        code = "import sys, os, sqlite3; c = sqlite3.connect(sys.argv[1], isolation_level=None); c.execute('BEGIN IMMEDIATE'); c.execute('DELETE FROM build_info'); os._exit(9)"
        self.assertEqual(subprocess.run([sys.executable, "-c", code, str(self.database.path)], check=False).returncode, 9)
        self.assertEqual(self.bring_up(), "same")

    def test_a_process_that_is_ended_before_it_commits_leaves_the_state_before(self) -> None:
        self.bring_up()
        before = told(self.database.path)
        self.add("fn.new::a")
        for how in ("changed", "whole"):
            with self.subTest(how):
                ended = subprocess.run([sys.executable, "-c", ENDED, str(ROOT), str(self.home / "cache"), str(self.files), how], check=False)
                self.assertEqual(ended.returncode, 9)
                self.assertEqual(told(self.database.path), before)
        self.assertEqual(self.bring_up(), "changed")

    def test_a_text_that_was_taken_out_is_in_no_file(self) -> None:
        words = ("qzxvjword", "뷁쀍")
        for how, whole in (("changed", living.WHOLE), ("whole", 10 ** 9)):
            with self.subTest(how), mock.patch.object(living, "WHOLE", whole):
                self.bring_up()
                self.add("fn.new::gone", label="Qzxvjword", summary="Qzxvjword 뷁쀍")
                self.bring_up()
                other = sqlite3.connect(self.database.path)  # keeps the side files from going away
                self.addCleanup(other.close)
                other.execute("SELECT 1 FROM build_info").fetchall()
                rows = self.codec.load(str(self.files)).rows
                rows.set_table("node", [n for n in rows.table("node") if n["id"] != "fn.new::gone"])
                self.codec.write(str(self.files), rows)
                self.assertEqual(self.bring_up(), how)
                self.assertTrue(living.holds_only(self.home / "cache", self.codec.fingerprint(str(self.files))))
                files = [p for p in (self.home / "cache").iterdir() if p.is_file()]
                self.assertIn("rows-2.db-wal", [p.name for p in files])
                self.assertEqual([(p.name, w) for p in files for w in words if w.encode() in p.read_bytes().lower()], [])
                other.close()

    def test_words_that_the_file_moved_from_page_to_page_leave_with_their_rows(self) -> None:
        r = random.Random(11)
        mark = lambda: "zq" + "".join(r.choice("bcdfghjklmnpqrstvwxz") for _ in range(14))
        nodes: dict = {}
        passages: dict = {}

        def add(many: int) -> None:
            for _ in range(many):
                nodes[mark()] = (mark(), mark())
                passages[mark()] = (mark() + ".py", " ".join(mark() for _ in range(r.choice([3, 30, 200]))))

        add(250)
        database, ever = LivingDatabase(self.home / "many", PACK), set()
        for state in "012":
            now = {w for n, (label, summary) in nodes.items() for w in (n, label, summary)}
            now |= {w for n, (path, text) in passages.items() for w in (n, path.removesuffix(".py"), *text.split())}
            ever |= now
            database.bring_up(state, lambda: (invented(nodes, passages), state, {}, None))
            self.assertTrue(database.copy_to(self.home / "kb.db", state))
            self.assertTrue(living.holds_only(self.home / "many", state))
            for place in [self.home / "kb.db", *(p for p in (self.home / "many").iterdir() if p.is_file())]:
                self.assertEqual(parts_of(place.read_bytes(), ever - now), 0, f"{place.name} at state {state}")
            for name in r.sample(sorted(nodes), 250 // 15):
                del nodes[name]
            for name in r.sample(sorted(passages), 250 // 15):
                del passages[name]
            for name in r.sample(sorted(nodes), 250 // 40):
                nodes[name] = (mark(), mark())
            add(250 // 15)

    def test_no_damaged_page_reaches_a_copy(self) -> None:
        """One changed letter in every table and index that has letters: the build finds it, and a small write does not take it for good."""
        self.bring_up()
        whole = one_file(self.database.path)
        good = told(self.database.path)
        tried = 0
        for name in sorted(roots(whole)):
            try:
                damaged = with_a_changed_letter(whole, name)
            except AssertionError:
                continue
            tried += 1
            with self.subTest(name):
                self.database.path.write_bytes(damaged)
                self.assertTrue(name == "build_info" or not self.copied())
                self.bring_up_and_change()
                self.assertTrue(self.copied())
                self.assertEqual(told(self.home / "copy.db"), self.after_the_change)
        self.assertGreater(tried, 30)
        self.assertNotEqual(good, self.after_the_change)

    def copied(self) -> bool:
        return self.copied_from(self.database)

    def copied_from(self, database: LivingDatabase) -> bool:
        return database.copy_to(self.home / "copy.db") and living.sound(self.home / "copy.db")

    def bring_up_and_change(self) -> None:
        """One small write, always the same, into a database that holds the files as they are."""
        rows, state, uids, dates = loaded(self.files)
        rows.upsert("node", node("fn.new::after"))
        self.database.bring_up("after", lambda: (rows, "after", uids, dates))
        if not hasattr(self, "after_the_change"):
            anew = LivingDatabase(self.home / "anew", PACK)
            anew.bring_up("after", lambda: (rows, "after", uids, dates))
            self.after_the_change = told(anew.path)

    def test_every_way_to_write_leaves_a_database_that_is_found_whole(self) -> None:
        self.assertEqual((self.bring_up(), self.copied()), ("whole", True))
        self.add("fn.new::a")
        self.assertEqual((self.bring_up(), self.copied()), ("changed", True))
        self.add("fn.new::a", label="another label")  # a row is replaced: the file is written anew
        self.assertEqual((self.bring_up(), self.copied()), ("changed", True))
        self.assertEqual((self.bring_up(), self.copied()), ("same", True))
        fingerprint = self.codec.fingerprint(str(self.files))
        self.assertEqual((self.database.bring_up(fingerprint, lambda: loaded(self.files), anew=True), self.copied()), ("whole", True))

    def test_until_the_words_are_gone_the_database_says_so(self) -> None:
        database = LivingDatabase(self.home / "held", PACK, wait=0.2)
        nodes = {f"n{i}": (f"label {i}", "") for i in range(30)}
        bring = lambda state: database.bring_up(state, lambda: (invented(nodes, {}), state, {}, None))
        nodes["gone"] = ("qzxvjword", "qzxvjword")
        bring("a")
        reader = sqlite3.connect(database.path, isolation_level=None)  # holds the state before while the word is taken out
        self.addCleanup(reader.close)
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM node").fetchall()
        del nodes["gone"]
        self.assertEqual(bring("b"), "changed")
        self.assertFalse(living.holds_only(self.home / "held", "b"))
        self.assertFalse(database.copy_to(self.home / "kb.db", "b"), "no copy of a file that may hold the word")
        self.assertFalse((self.home / "kb.db").exists())
        reader.close()
        self.assertEqual(bring("b"), "same")  # who comes next cleans up
        self.assertTrue(living.holds_only(self.home / "held", "b"))
        self.assertTrue(database.copy_to(self.home / "kb.db", "b"))
        for place in [self.home / "kb.db", *(p for p in (self.home / "held").iterdir() if p.is_file())]:
            self.assertNotIn(b"zxvjword", place.read_bytes(), place.name)

    def test_a_reader_does_not_hold_up_who_takes_text_out(self) -> None:
        database = LivingDatabase(self.home / "held", PACK)  # with the waiting time of a command
        nodes = {f"n{i}": (f"label {i}", "") for i in range(30)}
        bring = lambda state: database.bring_up(state, lambda: (invented(nodes, {}), state, {}, None))
        bring("a")
        with closing(sqlite3.connect(database.path, isolation_level=None)) as reader:
            reader.execute("BEGIN")
            reader.execute("SELECT count(*) FROM node").fetchall()
            del nodes["n7"]
            connect, said = sqlite3.connect, []

            def traced(*args, **kwargs) -> sqlite3.Connection:
                conn = connect(*args, **kwargs)
                conn.set_trace_callback(said.append)
                return conn

            with mock.patch.object(sqlite3, "connect", traced):
                self.assertEqual(bring("b"), "changed")
            self.assertIn(f"PRAGMA busy_timeout = {int(living.CLEANING_WAIT * 1000)}", said, "it waits as long as cleaning may")
            self.assertLess(living.CLEANING_WAIT, database._wait / 2, "not as long as a write")
            self.assertFalse(database.copy_to(self.home / "copy.db"), "the mark stays")
        self.assertEqual(bring("b"), "same")
        self.assertTrue(living.holds_only(self.home / "held", "b"))
        self.assertTrue(self.copied_from(database))

    def test_a_program_that_makes_the_tables_otherwise_fills_it_anew(self) -> None:
        def bring_up() -> str:  # as a new run of the program does
            return LivingDatabase(self.home / "cache", PACK).bring_up(self.codec.fingerprint(str(self.files)), lambda: loaded(self.files))

        self.assertEqual(bring_up(), "whole")
        self.assertEqual(bring_up(), "same")
        with mock.patch.object(living, "_program", return_value="with other files"):
            self.assertEqual(bring_up(), "whole")
            self.assertEqual(bring_up(), "same")
        with mock.patch.object(sqlite3, "sqlite_version", "3.0.0"):
            self.assertEqual(bring_up(), "whole")

    def test_tables_with_other_rules_are_made_anew(self) -> None:
        def rules(database: LivingDatabase) -> str:
            with database.reading() as conn:
                return str(conn.execute("SELECT sql FROM sqlite_schema WHERE name = 'former_name_row'").fetchone()[0])

        with mock.patch.object(living, "_program", return_value="with a rule less"):
            before = LivingDatabase(self.home / "cache", PACK)
            before.bring_up(self.codec.fingerprint(str(self.files)), lambda: loaded(self.files))
        with closing(sqlite3.connect(before.path)) as conn:
            conn.execute("DROP VIEW former_name")
            conn.execute("DROP TABLE former_name_row")
            conn.execute("CREATE TABLE former_name_row (uid INTEGER PRIMARY KEY, name TEXT NOT NULL, node INTEGER NOT NULL) STRICT")
            conn.commit()
        self.assertNotIn("key_form", rules(before))
        after = LivingDatabase(self.home / "cache", PACK)
        self.assertEqual(after.bring_up(self.codec.fingerprint(str(self.files)), lambda: loaded(self.files)), "whole")
        self.assertIn("key_form", rules(after))

    def test_names_that_cannot_stand_are_told_with_every_other_fault(self) -> None:
        """Also when the database is brought up by the changed rows alone, with the times of all rows."""
        self.bring_up()
        state = self.codec.load(str(self.files))
        rows = state.rows
        rows.set_table("node", [*rows.table("node"), node("fn.a|b"), {**node("fn.c"), "origin": "guess"}])
        with self.assertRaises(RowsRefused) as caught:
            self.database.bring_up("other", lambda: (rows, "other", state.uids, all_times(rows, state.times)))
        self.assertEqual([said.partition(":")[0] for said in caught.exception.every], ["Row fn.a|b", "Row fn.c"])
        self.assertEqual(self.bring_up(), "same")

    def test_every_file_that_makes_the_tables_is_looked_at(self) -> None:
        seen, waiting = set(), ["gungye_wiki/adapters/store/sqlite_store.py", "gungye_wiki/adapters/store/sync.py"]
        while waiting:
            name = waiting.pop()
            if name in seen:
                continue
            seen.add(name)
            for part in ast.walk(ast.parse((ROOT / name).read_text(encoding="utf-8"))):
                if isinstance(part, ast.ImportFrom) and part.module:
                    modules = [part.module, *(f"{part.module}.{a.name}" for a in part.names)]
                else:
                    modules = [a.name for a in part.names] if isinstance(part, ast.Import) else []
                found = [m.replace(".", "/") + ".py" for m in modules if m.startswith("gungye_wiki.")]
                waiting += [f for f in found if (ROOT / f).is_file()]
        self.assertIn("gungye_wiki/domain/derived.py", seen)
        self.assertEqual(sorted(name for name in seen if Path(name).parent.as_posix() not in living.MADE_IN), [])

    def test_a_database_that_is_damaged_further_in_is_made_anew(self) -> None:
        self.bring_up()
        conn = sqlite3.connect(self.database.path)
        page, root = conn.execute("PRAGMA page_size").fetchone()[0], conn.execute("SELECT rootpage FROM sqlite_schema WHERE name = 'node'").fetchone()[0]
        conn.close()
        data = self.database.path.read_bytes()
        self.database.path.write_bytes(data[:(root - 1) * page] + b"\xa5" * page + data[root * page:])
        self.add("fn.new::a")
        self.assertEqual(self.bring_up(), "whole")
        with self.database.reading() as conn:
            self.assertEqual(conn.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_one_reads_while_two_write(self) -> None:
        self.bring_up()
        start = len(self.codec.load(str(self.files)).rows.table("node"))
        jobs = [("read", str(n)) for n in range(READERS)] + [("write", str(n)) for n in range(WRITERS)]
        running = [subprocess.Popen([sys.executable, "-B", __file__, *job, str(self.home)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for job in jobs]
        ended = [p.communicate() for p in running]
        self.assertEqual([(p.returncode, err) for p, (_, err) in zip(running, ended)], [(0, "")] * len(jobs), "nobody is refused")
        told = [json.loads(out) for out, _ in ended]
        written = sum(t["done"] for t in told if t["kind"] == "write")
        self.assertEqual(written, WRITERS * ROUNDS)
        self.bring_up()
        with self.database.reading() as conn:
            self.assertEqual(conn.execute("SELECT count(*) FROM node").fetchone()[0], start + written, "no row is lost")
        states: dict[str, int] = {}
        for fingerprint, first, second, fields in (one for t in told for one in t["seen"]):
            self.assertEqual(first, second, "one read sees one state")
            self.assertEqual(states.setdefault(fingerprint, first), first, "one state says one thing")
            self.assertLessEqual(fields, first)
        self.assertLessEqual(len(states), written + 1)


if __name__ == "__main__":
    if len(sys.argv) > 3:
        print(json.dumps(work(sys.argv[1], sys.argv[2], Path(sys.argv[3]))))
    else:
        unittest.main()
