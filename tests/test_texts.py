"""Texts of passages go into the database of this computer without a file, and what is missing is found by an index."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from gungye_wiki.adapters.store import look as look_module, opened, stamps  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from gungye_wiki.adapters.store.living_codec import LivingCodec  # noqa: E402
from gungye_wiki.adapters.store.opened import ask  # noqa: E402
from gungye_wiki.adapters.store.read_models import CHUNK, cols  # noqa: E402
from gungye_wiki.domain.faults import RowsRefused  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.ports.rows import Tried, Why  # noqa: E402
from tests.living_codec import WikiCodec, said_by_files  # noqa: E402
from tests.test_living_codec import CLOCK  # noqa: E402
from tests.test_living_database import PACK, invented, one_file  # noqa: E402
from tests.test_local_text import NODES, PASSAGES, without_texts  # noqa: E402
from tests.test_sync_of_rows import told  # noqa: E402

KNOWN = {name: text for name, (_, text) in PASSAGES.items()}
TRIED = Tried("s", "commit a", "its folder is not on this computer", 4)


class TextsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.rows = invented(NODES, PASSAGES)
        WikiCodec().write(str(self.files), self.rows)
        self.codec, self.database = self.made("cache")
        self.hold(without_texts(self.rows))

    def made(self, cache: str) -> tuple[LivingCodec, object]:
        first = RowsFirst(lambda: self.home / cache, PACK)
        return LivingCodec(SqlDumpCodec(clock=CLOCK, first=first), first, CLOCK), first.databases()[0]

    def hold(self, rows: Rows, keep_refused: bool = False) -> None:
        """The database has these rows and says that they are those of the files."""
        way, state = self.codec.way(self.database, str(self.files)), said_by_files(str(self.files))
        found = stamps.look(self.files, {}, way.clock, stamps.migrations(self.files))
        with self.database.become(rows, state.uids, None, lambda db: way.say(db, found.stamps, "1"), keep_refused=keep_refused)[0]:
            pass

    def missing(self) -> list[str]:
        with self.codec.look(str(self.files)) as unit:
            return [row["chunk_id"] for row in unit.missing_texts()]

    def tried(self) -> list[Tried]:
        with self.codec.look(str(self.files)) as unit:
            return unit.texts_tried()

    def test_text_alone_is_kept_without_a_file(self) -> None:
        before = {path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.files.iterdir()}
        self.assertEqual(self.missing(), sorted(KNOWN))
        self.assertEqual(self.codec.keep_texts(str(self.files), {"p1": KNOWN["p1"], "nobody": "x"}), 1)
        self.assertEqual(self.missing(), ["p0", "p2", "p3"])
        self.assertEqual(self.codec.keep_texts(str(self.files), KNOWN | {"p1": "another one"}), 3)
        with self.codec.look(str(self.files)) as unit:
            self.assertEqual({row["chunk_id"]: row["text"] for row in unit.everything().table("chunk")}, KNOWN)
        self.assertEqual({path: (path.read_bytes(), path.stat().st_mtime_ns) for path in self.files.iterdir()}, before)
        self.assertTrue(self.database.agrees_with(self.files))

    def test_a_text_that_came_later_is_found_as_one_that_was_there(self) -> None:
        self.codec.keep_texts(str(self.files), KNOWN)
        one_file(self.database.path)
        now = told(self.database.path)
        _, self.database = self.made("other")
        self.hold(self.rows)
        self.assertEqual(now, told(self.database.path))

    def test_a_passage_without_its_text_here_can_change_in_everything_else(self) -> None:
        def write(name: str, **new: object) -> None:
            with self.codec.change(str(self.files)) as unit:
                rows = unit.everything()
                rows.set_table("chunk", [{**c, **new} if c["chunk_id"] == name else c for c in rows.table("chunk")])
                unit.become(rows, of=unit.mark())
                unit.keep(Why())

        write("p0", anchor_json='{"sha256":"new"}')
        (row,) = (c for c in said_by_files(str(self.files)).rows.table("chunk") if c["chunk_id"] == "p0")
        self.assertEqual((row["anchor_json"], row["text"]), ('{"sha256":"new"}', None))
        self.assertEqual(self.missing(), sorted(KNOWN))
        with self.assertRaisesRegex(RowsRefused, "Passage p9: text is empty"):  # a new passage that brings none
            write("p1", chunk_id="p9")

    def test_an_empty_text_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "an empty text is none: p0"):
            self.codec.keep_texts(str(self.files), {"p0": "", "p1": "x"})
        self.assertEqual(self.missing(), sorted(KNOWN))

    def test_a_refused_passage_gets_its_text(self) -> None:
        rows = without_texts(self.rows)
        rows.upsert("chunk", {**rows.table("chunk")[0], "source": "nowhere"})
        self.hold(rows, keep_refused=True)
        self.assertEqual(self.missing(), sorted(KNOWN))
        self.assertEqual(self.codec.keep_texts(str(self.files), KNOWN), 4)
        self.assertEqual(self.missing(), [])

    def test_what_was_tried_is_said_until_nothing_is_missing(self) -> None:
        self.codec.keep_texts(str(self.files), {}, [TRIED])
        self.assertEqual(self.tried(), [TRIED])
        later = Tried("s", "commit b", "the text there is another one now", 1)
        self.codec.keep_texts(str(self.files), {k: KNOWN[k] for k in ("p0", "p1", "p2")}, [later, Tried("whole", "x", "y", 0)])
        self.assertEqual(self.tried(), [later])
        self.codec.keep_texts(str(self.files), KNOWN)
        self.assertEqual(self.tried(), [])

    def test_no_copy_tells_what_was_tried(self) -> None:
        self.codec.keep_texts(str(self.files), KNOWN | {}, [])
        self.assertTrue(self.database.copy_to(self.home / "copy.db"))
        self.assertNotIn(b"text_tried", (self.home / "copy.db").read_bytes())

    def test_no_text_is_kept_inside_a_change(self) -> None:
        with self.codec.change(str(self.files)), self.assertRaisesRegex(RuntimeError, "a change of this knowledge base is open"):
            self.codec.keep_texts(str(self.files), KNOWN)

    def test_missing_text_is_found_by_index(self) -> None:
        asked = []

        def looked(conn, query):
            asked.append(query)
            return ask(conn, query)

        with mock.patch.object(look_module, "ask", looked), mock.patch.object(opened, "ask", looked):
            self.missing()
        others = [q for q in asked if "chunk" in str(q) and 'FROM "chunk"' not in q.sql()[0]]  # what was refused of the passages
        queries = [q for q in asked if 'FROM "chunk"' in q.sql()[0]] + [CHUNK.select(CHUNK.uid, *cols("chunk")).where(CHUNK.text.is_null()), CHUNK.select(CHUNK.source).where(CHUNK.text.is_null()).distinct()]
        self.assertEqual(len(queries), 3)
        with self.database.reading() as conn:
            for query in queries + others:
                sql, given = query.sql()
                plan = [line[3] for line in conn.execute("EXPLAIN QUERY PLAN " + sql.replace("%s", "?"), given)]
                if not any(query is other for other in others):
                    self.assertTrue(any("chunk_without_text" in step for step in plan), plan)
                self.assertFalse([step for step in plan if step.startswith("SCAN") and "INDEX" not in step], plan)


if __name__ == "__main__":
    unittest.main()
