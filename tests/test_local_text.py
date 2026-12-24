"""The text of a passage stays in the database of this computer when rows come in that do not say it, and goes with its row."""

from __future__ import annotations

import random
import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.store import living  # noqa: E402
from kagkit.adapters.store.living import LivingDatabase  # noqa: E402
from kagkit.domain.model import DumpFormatError, Rows  # noqa: E402
from tests.test_living_database import PACK, invented, one_file, parts_of, with_a_changed_letter  # noqa: E402
from tests.test_sync_of_rows import SHOP, Changes, told  # noqa: E402

NODES = {"a": ("apply_coupon", "one"), "b": ("refund", "two")}
PASSAGES = {f"p{n}": (f"f{n}.py", f"{word} apply_coupon") for n, word in enumerate(("elephantine", "crocodilian", "hippopotamus", "rhinocerotic"))}


def without_texts(rows: Rows) -> Rows:
    """The rows as files say them that hold no text."""
    bare = rows.copy()
    bare.set_table("chunk", [{**c, "text": None} for c in rows.table("chunk")])
    return bare


class LocalTextCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.database, self.states = LivingDatabase(self.home / "cache", PACK), 0

    def bring(self, rows: Rows, anew: bool = False, database: LivingDatabase | None = None) -> str:
        self.states += 1
        said = f"state {self.states}"
        return (database or self.database).bring_up(said, lambda: (rows, said, {}, None), anew)

    def texts(self, database: LivingDatabase | None = None) -> dict[str, str | None]:
        with (database or self.database).reading() as conn:
            return dict(conn.execute("SELECT chunk_id, text FROM chunk"))


class LocalTextTest(LocalTextCase):
    def setUp(self) -> None:
        super().setUp()
        self.rows = invented(NODES | {f"n{n}": (f"n{n}", "") for n in range(20)}, PASSAGES)
        self.known = {name: text for name, (_, text) in PASSAGES.items()}
        self.bring(self.rows)

    def test_an_import_keeps_local_text(self) -> None:
        rows = without_texts(self.rows)
        self.assertEqual(self.bring(rows), "changed")
        self.assertEqual(self.texts(), self.known)
        rows.upsert("chunk", {**rows.table("chunk")[0], "anchor_json": '{"commit":"b"}'})
        rows.upsert("chunk", {**rows.table("chunk")[1], "chunk_id": "p9"})
        self.assertEqual(self.bring(rows), "changed")
        self.assertEqual(self.texts(), {**self.known, "p9": None})  # missing, not empty

    def test_a_refill_keeps_local_text(self) -> None:
        self.assertEqual(self.bring(without_texts(self.rows), anew=True), "whole")
        self.assertEqual(self.texts(), self.known)

    def test_another_version_of_the_program_keeps_local_text(self) -> None:
        with mock.patch.object(living, "made_here", return_value="another program "):
            newer = LivingDatabase(self.home / "cache", PACK)
        self.assertEqual(self.bring(without_texts(self.rows), database=newer), "whole")
        self.assertEqual(self.texts(newer), self.known)

    def test_a_refused_row_keeps_its_text(self) -> None:
        rows = self.rows.copy()
        rows.upsert("chunk", {**rows.table("chunk")[0], "source": "nowhere"})
        for given in (rows, without_texts(rows), without_texts(self.rows)):
            self.states += 1
            with self.database.become(given, {}, None, lambda db: self.database.note_state(db, f"state {self.states}", None), keep_refused=True)[0]:
                pass
            with self.database.reading() as conn:
                self.assertEqual({c["chunk_id"]: c["text"] for c in living.rows_in(conn)[0].table("chunk")}, self.known)

    def test_text_of_a_removed_row_goes(self) -> None:
        for anew in (False, True):
            with self.subTest(anew=anew):
                self.bring(self.rows)
                left = without_texts(self.rows)
                left.leave("chunk", lambda c: c["chunk_id"] != "p0")
                self.bring(left, anew)
                self.assertEqual(parts_of(one_file(self.database.path), {"elephantine"}), 0)
                self.bring(without_texts(self.rows))
                self.assertEqual(self.texts(), {**self.known, "p0": None})

    def test_a_missing_text_is_found_by_no_word(self) -> None:
        fresh = LivingDatabase(self.home / "other", PACK)
        self.bring(without_texts(self.rows), database=fresh)
        self.assertEqual(set(self.texts(fresh).values()), {None})
        found = told(fresh.path)
        self.assertEqual((found["chunk_fts_key"], found["chunk_node_rule"]), ([], []))

    def test_a_damaged_database_loses_text_but_tells_no_other(self) -> None:
        whole = one_file(self.database.path)
        for name in ("chunk_row", "node"):
            for made_by in (self.database.made_by, "another program"):
                with self.subTest(name, made_by=made_by):
                    self.database.path.write_bytes(with_a_changed_letter(whole, name))
                    after = LivingDatabase(self.home / "cache", PACK)
                    after.made_by = made_by
                    self.bring(without_texts(self.rows), database=after)
                    self.assertEqual(self.texts(after), dict.fromkeys(self.known))


    def test_an_ended_cleaning_loses_no_text(self) -> None:
        """The file was written anew, and the process was ended before it wrote the sum."""
        for made_by in (self.database.made_by, "another program"):
            with self.subTest(made_by=made_by):
                with closing(sqlite3.connect(self.database.path)) as conn:
                    conn.execute("PRAGMA user_version = 5")
                after = LivingDatabase(self.home / "cache", PACK)
                after.made_by = made_by
                self.assertEqual(self.bring(without_texts(self.rows), database=after), "whole")
                self.assertEqual(self.texts(after), self.known)


class RandomChanges(LocalTextCase):
    """`known`: the texts that this computer has. After every step each passage has its own, or none where it never had one."""

    def any_changes(self, seeds: range) -> None:
        done = set()
        for seed in seeds:
            self.database = LivingDatabase(self.home / f"cache{seed}", PACK)
            rows, r = SqlDumpCodec().read(str(SHOP)), random.Random(seed)
            changes, version = Changes(rows, seed), 0
            self.bring(rows)
            known: dict[str, str | None] = {c["chunk_id"]: c["text"] for c in rows.table("chunk")}
            for at in range(8):
                kinds = [changes.step() for _ in range(r.choice([1, 1, 3]))]
                rows.set_table("chunk", [{**c, "text": known.get(c["chunk_id"], c["text"])} for c in rows.table("chunk")])  # an id stands for one text
                if r.random() < 0.3:
                    version += 1
                    self.database = LivingDatabase(self.database.path.parent, PACK)
                    self.database.made_by = f"program {version}"
                if r.random() < 0.5:  # what other people wrote: no text comes with it
                    done.add(self.bring(without_texts(rows), anew=r.random() < 0.3))
                    known = {c["chunk_id"]: known.get(c["chunk_id"]) for c in rows.table("chunk")}
                else:  # what was cut here: a new passage brings its text
                    done.add(self.bring(rows))
                    known = {c["chunk_id"]: c["text"] for c in rows.table("chunk")}
                self.assertEqual(self.texts(), known, f"seed {seed}, step {at}, {kinds}")
                rows.set_table("chunk", [{**c, "text": known[c["chunk_id"]]} for c in rows.table("chunk")])
        self.assertEqual(done, {"changed", "whole"})

    def test_no_text_goes_or_stands_with_another_row(self) -> None:
        self.any_changes(range(1))

    def test_no_text_goes_after_other_changes(self) -> None:
        self.any_changes(range(1, 2))

    def test_no_text_goes_after_more_changes(self) -> None:
        self.any_changes(range(2, 3))


class PresentFormatTest(unittest.TestCase):
    def test_a_line_without_the_text_is_refused(self) -> None:
        from kagkit.adapters.store import dump_lines

        with tempfile.TemporaryDirectory() as home:
            codec, rows = SqlDumpCodec(), invented(NODES, PASSAGES)
            codec.write(home, rows)
            place = Path(home) / "chunk.sql"
            place.write_text(place.read_text(encoding="utf-8").replace("'elephantine apply_coupon'", "NULL"), encoding="utf-8")
            for read in (lambda: codec.read(home), lambda: dump_lines.read("chunk", place.read_bytes())):
                with self.assertRaisesRegex(DumpFormatError, "chunk.sql:1: the text of the passage is missing"):
                    read()


if __name__ == "__main__":
    unittest.main()
