"""Whatever git makes of the SQL files, the living database says what the reader of all files says. All names are invented."""

from __future__ import annotations

import json
import os
import random
import re
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.row_ids import RowIds  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.adapters.store import import_files  # noqa: E402
from gungye_wiki.adapters.store.import_files import FileImport, deletions_in  # noqa: E402
from gungye_wiki.adapters.store.living import FORM_ERRORS, SAME, LivingDatabase, rows_in  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application import removal_uc  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER  # noqa: E402
from tests.rows_contract import PACK, concept, evidence, node, review, source  # noqa: E402
from tests.test_file_tables import linked  # noqa: E402

THEN = 1_700_000_000_000_000_000  # long before a test runs, so a stamp of such a file is trusted
Files = dict[str, bytes]


class Ticking:
    """Every look at it is a second later."""

    def __init__(self) -> None:
        self.at = datetime(2026, 12, 25, tzinfo=timezone.utc)

    def now(self) -> datetime:
        self.at += timedelta(seconds=1)
        return self.at


def fn(name: str, **more: Any) -> dict[str, Any]:
    return node(f"fn.app/{name}.py::run", **more)


def key(name: str) -> str:
    return f"node:{fn(name)['id']}"


def merged(base: bytes, ours: bytes, theirs: bytes, union: bool) -> bytes:
    """As git joins two versions of a file: a side that changed nothing gives way; else the lines of both, or ours at a conflict."""
    if base in (ours, theirs) or ours == theirs:
        return theirs if base == ours else ours
    if not union:
        return ours
    had, there = base.splitlines(True), theirs.splitlines(True)
    joined = [line for line in ours.splitlines(True) if line not in had or line in there]
    for at, line in enumerate(there):
        if line not in had and line not in joined:
            before = next((joined.index(x) + 1 for x in reversed(there[:at]) if x in joined), 0)
            joined.insert(before, line)
    return b"".join(joined)


class ImportWholeTest(unittest.TestCase):
    FORM = "sqldump-5"  # the newest format that is brought up in a short way; the class at the end asks the same of the files of today
    WAYS = {"changed", "whole"}

    def setUp(self) -> None:
        self.enterContext(mock.patch.object(RowIds.__init__, "__defaults__", ((), lambda n: bytes(n))))
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.files = self.home / "kb", self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.clock, self.ticks = Ticking(), 0
        self.codec = WikiCodec(clock=self.clock, dump_format=self.FORM)
        self.database = LivingDatabase(self.home / "cache", PACK)
        self.way = self.importer(self.database)
        self.put(source=[source("app")], node=[fn("x"), fn("y"), fn("z")], evidence=[evidence(key("x"))], review=[review(key("y"))])

    def importer(self, database: LivingDatabase) -> FileImport:
        return FileImport(database, self.files, lambda: state_lock(self.kb, shared=True), self.FORM)

    def put(self, **tables: list[dict[str, Any]]) -> None:
        rows = self.codec.load(str(self.files)).rows
        for table, items in tables.items():
            for row in items:
                rows.upsert(table, row)
        self.codec.write(str(self.files), rows)
        self.old()

    def old(self) -> None:
        """Every file that was written since is a second younger than all before."""
        for path in (*self.files.glob("*.sql"), *self.kb.glob("id-migration-*.json")):
            if path.stat().st_mtime_ns > THEN + 10**15:
                self.ticks += 1
                os.utime(path, ns=(THEN, THEN + self.ticks * 10**9))

    def delete(self, row_key: str) -> None:
        removal_uc.delete_rows(self.codec, str(self.files), PACK, self.clock, [row_key], reason="wrong", apply=True)
        self.old()

    def content(self) -> Files:
        return {path.stem: path.read_bytes() for path in self.files.glob("*.sql")}

    def become(self, files: Files) -> None:
        """As a checkout: only what is other is written. Without git only an empty file says that its rows are meant to be gone."""
        now = self.content()
        for table in now.keys() - files.keys():
            (self.files / f"{table}.sql").write_bytes(b"")
        for table, data in files.items():
            if now.get(table) != data:
                (self.files / f"{table}.sql").write_bytes(data)
        self.old()

    def held(self, database: LivingDatabase | None = None) -> dict[str, Any]:
        with (database or self.database).reading() as conn:
            rows, uids = rows_in(conn)
            found: dict[str, Any] = {t: rows.table(t) for t in TABLE_ORDER} | {"uids": uids, "hidden": deletions_in(conn).keys()}
            for name in ("note", "time_line", "gone", "row_time", "item"):
                found[name] = sorted(conn.execute(f"SELECT * FROM {name}"), key=repr)
            found["said"] = conn.execute("SELECT key, value FROM build_info WHERE key <> 'not_clean' ORDER BY key").fetchall()
            found["blobs"] = conn.execute("SELECT name, blob FROM dump_file ORDER BY name").fetchall()
        return found

    def says(self, name: str) -> str | None:
        return dict(self.held()["said"]).get(name)

    def same_as_the_reader(self, after: str) -> dict[str, Any]:
        """The rows of today's reader, and all that a database says which is filled from these files alone."""
        held, state = self.held(), self.codec.load(str(self.files))
        self.assertEqual({t: held[t] for t in TABLE_ORDER}, {t: state.rows.table(t) for t in TABLE_ORDER}, after)
        self.assertEqual((held["uids"], held["hidden"]), ({k: state.uids[k] for k in held["uids"]}, state.deletions.keys()), after)
        with tempfile.TemporaryDirectory(dir=self.home) as folder:
            other = LivingDatabase(Path(folder), PACK)
            self.assertEqual(self.importer(other).bring_up(), "whole")
            self.assertEqual(held, self.held(other), after)
        return held

    # Random states of two branches

    def one_change(self, r: random.Random, count: int) -> str:
        state = self.codec.load(str(self.files))
        rows, deleted = state.rows, sorted(state.deletions.keys())
        kind = r.choice(["add", "change", "delete", "delete", "restore", "link", "say"])
        some = r.choice([n for n in rows.table("node") if n["type"] == "function"] or [fn("x")])
        if kind == "add":
            self.put(node=[fn(f"f{r.randint(1, 6)}", summary=str(count))])
        elif kind == "change":
            self.put(node=[{**some, "summary": f"text {count}"}])
        elif kind == "say":
            self.put(concept=[concept(f"say.{some['id']}")])
        elif kind == "link":
            linked(rows, some["id"], f"rule{r.randint(1, 3)}", "a rule elsewhere")
            self.codec.write(str(self.files), rows)
        elif kind == "delete":
            self.delete(f"node:{some['id']}")
        elif deleted:
            check = lambda rows, pack: faults_of(rows, pack)  # noqa: E731
            removal_uc.restore_rows(self.codec, str(self.files), PACK, self.clock, [r.choice(deleted)], check, apply=True)
        self.old()
        return kind

    def faults(self) -> list[str]:
        try:
            return faults_of(self.codec.load(str(self.files)).rows, PACK)
        except ValueError as exc:
            return [str(exc)]

    def any_states(self, seed: int, steps: int = 14) -> None:
        r = random.Random(seed)
        self.way.bring_up()
        base = self.content()
        branches, seen = {"one": base, "two": base}, []
        for count in range(steps):
            what, branch, good = r.choice(["change", "change", "merge", "checkout", "hand"]), r.choice(["one", "two"]), self.content()
            if what == "change":
                try:
                    what = self.one_change(r, count)
                except ValueError:  # the write refuses, and nothing changed
                    continue
                branches[branch] = self.content()
            elif what == "checkout":
                self.become(branches[branch])
            elif what == "hand":  # one file, whatever the others are like
                self.become(good | {"source": re.sub(rb"/invented/\w+", b"/invented/%d" % count, good["source"])})
            else:
                other, union = branches[branch], r.random() < 0.6
                joined = {t: merged(base.get(t, b""), good.get(t, b""), other.get(t, b""), union) for t in good.keys() | other.keys()}
                self.become({t: data for t, data in joined.items() if data or t in good})
            if faults := self.faults():  # the whole way refuses it, with the words of today, and what was there stays
                before = self.held()
                with self.assertRaises(ValueError) as said:
                    self.way.bring_up()
                self.assertIn(faults[0], str(said.exception))
                self.assertEqual(self.held(), before)
                self.become(good)
            seen.append(self.way.bring_up())
            self.same_as_the_reader(f"seed {seed}, step {count}: {what}")
        self.assertLessEqual(self.WAYS, set(seen), seen)

    def test_any_states_of_two_branches(self) -> None:
        self.any_states(1)

    def test_other_states_of_two_branches(self) -> None:
        self.any_states(4)

    def test_more_states_of_two_branches(self) -> None:
        self.any_states(6)

    # What another file says of a row

    def test_only_the_deletions_change_both_ways(self) -> None:
        with_x = self.content()
        self.delete(key("x"))
        deletions = self.content()["deleted_row"]
        self.become(with_x)
        self.put(node=[fn("x", summary="a better text")])
        better = self.content()
        self.assertEqual(self.way.bring_up(), "whole")
        self.become(better | {"deleted_row": deletions})  # as a merge leaves it when a person took our node.sql
        self.assertEqual(self.way.bring_up(), "whole")
        held = self.same_as_the_reader("the deletion came")
        self.assertEqual(([n["id"] for n in held["node"]], held["evidence"], held["hidden"]), ([fn("y")["id"], fn("z")["id"]], [], {key("x")}))
        self.assertIsNone(self.says(SAME), "node.sql still has the line of x")
        now = self.content()
        self.become(now | {"source": now["source"].replace(b"/invented/app", b"/invented/there")})
        self.assertEqual(self.way.bring_up(), "whole", "another file changed, and the line of x is there still")
        self.same_as_the_reader("a source changed")
        self.become(better)
        self.assertEqual(self.way.bring_up(), "whole")
        self.assertEqual(self.same_as_the_reader("and went")["node"][0], fn("x", summary="a better text"))
        self.assertEqual(self.says(SAME), "1")

    def test_a_table_of_moved_ids_says_what_is_deleted(self) -> None:
        self.delete(key("x"))
        self.way.bring_up()
        moved = self.kb / "id-migration-1.json"
        moved.write_text(json.dumps({"moved_paths": {fn("x")["id"]: fn("y")["id"]}}), encoding="utf-8")
        self.old()
        fingerprint = self.says("fingerprint")
        self.assertEqual(self.way.bring_up(), "whole")
        held = self.same_as_the_reader("the table came")
        self.assertEqual((held["hidden"], [n["id"] for n in held["node"]]), ({key("y")}, [fn("z")["id"]]))
        self.assertEqual((self.says("fingerprint"), self.way.bring_up()), (fingerprint, "same"), "no SQL file changed")
        moved.unlink()
        self.assertEqual(self.way.bring_up(), "whole")
        self.assertEqual(len(self.same_as_the_reader("the table went")["node"]), 2)
        moved.write_text("{", encoding="utf-8")
        self.old()
        self.refused("id-migration-1.json cannot be read")

    def test_what_hangs_on_a_deleted_row_is_hidden_in_every_file(self) -> None:
        gap = {**fn("gap"), "id": "gap.one", "type": "gap", "label": "gap", "attrs_json": json.dumps({"from": fn("x")["id"], "state": "open"}, separators=(",", ":"))}
        before = self.content()
        self.put(node=[gap], concept=[concept(f"say.{fn('x')['id']}")])
        both = self.content()
        self.become(before)
        self.delete(key("x"))
        self.way.bring_up()
        without = self.content()
        line = next(line for line in both["node"].splitlines(True) if b"'gap.one'" in line)
        for table, data in (("concept", both["concept"]), ("node", without["node"] + line)):
            with self.subTest(table):
                more = {table: data}
                if table == "node" and "node_gap" in both:
                    more["node_gap"] = both["node_gap"]
                self.become(without | more)
                self.assertEqual(self.way.bring_up(), "whole")
                self.same_as_the_reader(table)
                self.become(without)
                self.way.bring_up()

    # What is wrong with the files

    def refused(self, said: str) -> None:
        """In the words of today's reader, and the state before stays."""
        before = self.held()
        with self.assertRaisesRegex(ValueError, said) as here:
            self.way.bring_up()
        with self.assertRaises(ValueError) as today:
            self.codec.load(str(self.files))
        self.assertEqual((str(here.exception), self.held()), (str(today.exception), before))

    def test_a_file_that_is_gone_is_refused_by_name(self) -> None:
        self.way.bring_up()
        for table in ("node", "source"):
            with self.subTest(table):
                path = self.files / f"{table}.sql"
                data = path.read_bytes()
                path.unlink()
                self.refused(f"{table}.sql is not there")
                path.write_bytes(data)
                self.old()
        review, before = self.files / "review.sql", self.held()
        review.unlink()  # no other file names its rows: the database alone knows that there were some
        with self.assertRaisesRegex(ValueError, "review.sql is not there although it had rows"):
            self.way.bring_up()
        self.assertEqual(self.held(), before)
        review.write_bytes(b"")
        self.assertIn(self.way.bring_up(), ("changed", "whole"))
        self.assertEqual(self.same_as_the_reader("no reviews")["review"], [])

    def test_faults_of_the_files_are_told_as_today(self) -> None:
        self.way.bring_up()
        path = self.files / "node.sql"
        good = path.read_bytes()
        for said, data in (("node.sql:2: ", good.splitlines(True)[0] + b"DROP TABLE node;\n"), ("utf-8", good.replace(b"'run'", b"'\xff'", 1))):
            with self.subTest(said):
                path.write_bytes(data)
                self.refused(said)
        path.write_bytes(good)
        for name in ("from_later", "two.parts"):
            more = self.files / f"{name}.sql"
            more.write_bytes(b"")
            self.refused(f"unknown dump table file: {name}.sql")
            more.unlink()
        path.unlink()
        (self.home / "elsewhere").write_bytes(good)
        try:
            path.symlink_to(self.home / "elsewhere")
        except OSError:  # Windows gives this right to some users only
            return
        self.refused("node.sql is a link")

    def test_a_form_that_no_write_leaves_goes_the_whole_way(self) -> None:
        self.way.bring_up()
        good = self.content()
        node_file = good["node"]
        self.become(good | {"node": node_file.rstrip(b"\n")})
        self.assertEqual(self.way.bring_up(), "whole")
        self.assertEqual((json.loads(self.says(FORM_ERRORS) or ""), self.says(SAME)), (["node.sql: missing trailing newline"], None))
        self.become(good)
        self.assertEqual((self.way.bring_up(), self.says(FORM_ERRORS), self.says(SAME)), ("whole", None, "1"))
        if self.FORM == DEFAULT_FORMAT:
            return  # no line holds JSON
        attrs = b'{"path":"app/x.py","symbol":"run"}'
        attrs = attrs if attrs in node_file else b'{"path":"x.py","symbol":"run"}'
        self.assertIn(attrs, node_file)
        self.become(good | {"node": node_file.replace(attrs, attrs.replace(b",", b", "))})
        self.assertEqual(self.way.bring_up(), "whole")
        self.assertEqual(self.same_as_the_reader("a space in the JSON")["node"][0], fn("x"))

    def test_a_fault_while_git_changes_the_files_is_looked_at_again(self) -> None:
        self.way.bring_up()
        path, real = self.files / "node.sql", import_files.state_in
        good = path.read_bytes()
        path.write_bytes(good[:40])

        def meanwhile(*given: Any) -> Any:
            if path.read_bytes() != good:
                path.write_bytes(good)
                self.old()
            return real(*given)

        with mock.patch.object(import_files, "state_in", meanwhile):
            self.assertEqual(self.way.bring_up(), "same")

    def test_a_stored_text_that_is_no_text_is_not_quoted(self) -> None:
        self.way.bring_up()
        with closing(sqlite3.connect(self.database.path, isolation_level=None)) as conn:
            conn.execute("UPDATE node SET summary = CAST(x'77686973706572ff' AS TEXT) WHERE id = ?", (fn("x")["id"],))  # "whisper", and no letter
            import_files.put_sum(conn)
        self.become(self.content() | {"node": self.content()["node"].replace(b"'run'", b"'runs'")})
        with self.assertRaises(sqlite3.OperationalError) as said:
            self.way.bring_up()
        self.assertIn("a stored text is not UTF-8: table node", str(said.exception))
        self.assertNotIn("whisper", str(said.exception))

    def test_an_empty_wiki(self) -> None:
        self.become({})
        self.assertEqual((self.way.bring_up(), self.says(SAME), self.way.bring_up()), ("whole", "1", "same"))
        self.put(source=[source("app")])
        self.assertIn(self.way.bring_up(), self.WAYS)
        self.same_as_the_reader("the first row")


class TodaysFormImportTest(ImportWholeTest):
    FORM = DEFAULT_FORMAT  # the rows of one kind stand in several files; core-file changes can take the short way
    WAYS = {"whole", "changed", "same"}


if __name__ == "__main__":
    unittest.main()
