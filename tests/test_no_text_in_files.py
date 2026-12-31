"""The files of `sqldump-5` name the passages and their places; the texts stand in the database of each computer."""

from __future__ import annotations

import random
import shutil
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
from gungye_wiki.adapters.store import dump_lines, living  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from gungye_wiki.adapters.store.living_codec import LivingCodec  # noqa: E402
from gungye_wiki.domain.model import DumpFormatError, Rows  # noqa: E402
from tests.living_codec import example_rows, said_by_files, WikiCodec  # noqa: E402
from tests.rows_contract import CLOCK  # noqa: E402
from tests.test_living_database import PACK, invented, one_file, with_a_changed_letter  # noqa: E402
from tests.test_local_text import NODES, PASSAGES  # noqa: E402
from tests.test_sync_of_rows import Changes  # noqa: E402

FORM = "sqldump-5"
KNOWN: dict[str, str | None] = {name: text for name, (_, text) in PASSAGES.items()}
MORE = {f"n{n}": (f"n{n}", "") for n in range(20)}


class Computer:
    """One computer with its clone of the files and a database of its own."""

    def __init__(self, home: Path, files: Path, dump_format: str = FORM) -> None:
        self.files, self.cache = str(files), home / "cache"
        first = RowsFirst(lambda: self.cache, PACK)
        self.codec, self.database = LivingCodec(SqlDumpCodec(dump_format, clock=CLOCK, first=first), first, CLOCK), first.databases()[0]

    def become(self, rows: Rows) -> None:
        with self.codec.change(self.files) as unit:
            unit.become(rows, of=unit.mark())
            assert unit.keep() == ()

    def rows(self) -> Rows:
        with self.codec.look(self.files) as unit:
            return unit.everything().copy()

    def texts(self) -> dict[str, str | None]:
        return {row["chunk_id"]: row["text"] for row in self.rows().table("chunk")}

    def bring_up(self) -> str:
        return self.codec.way(self.database, self.files).bring_up()


class _Files(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.files = self.home / "kb" / "dumps"
        self.files.mkdir(parents=True)
        self.here, self.there = Computer(self.home / "a", self.files), Computer(self.home / "b", self.files)

    @property
    def chunk(self) -> Path:
        return self.files / "chunk.sql"


class NoTextInFilesTest(_Files):
    def setUp(self) -> None:
        super().setUp()
        self.here.become(invented(NODES | MORE, PASSAGES))

    def test_a_line_of_chunk_has_no_text(self) -> None:
        data = self.chunk.read_bytes()
        self.assertEqual(data.count(b"\n"), len(KNOWN))
        for word in (b'"text"', *(str(text).encode() for text in KNOWN.values())):
            self.assertNotIn(word, b"".join(path.read_bytes() for path in self.files.glob("*.sql")))
        self.assertEqual({row["text"] for row in dump_lines.read("chunk", data, dump_format=FORM).rows}, {None})
        self.assertEqual(SqlDumpCodec(FORM).check_format(str(self.files)), [])
        self.assertEqual(self.here.texts(), KNOWN)

    def test_a_change_and_a_first_write_write_the_same_line(self) -> None:
        data = self.chunk.read_bytes()
        other = self.home / "other"
        rows, uids = self.here.rows(), said_by_files(str(self.files), FORM).uids
        with mock.patch("gungye_wiki.adapters.codec.sqldump.assign", return_value=uids):
            WikiCodec(clock=CLOCK, dump_format=FORM).write(str(other), rows)
        self.assertEqual((other / "chunk.sql").read_bytes(), data)

    def test_a_file_with_text_is_refused(self) -> None:
        shutil.rmtree(self.files)
        Computer(self.home / "old", self.files, "sqldump-4").become(invented(NODES, PASSAGES))
        before = self.chunk.read_bytes()
        for read in (self.there.rows, lambda: said_by_files(str(self.files), FORM), lambda: dump_lines.read("chunk", before, dump_format=FORM)):
            with self.assertRaisesRegex(DumpFormatError, "chunk.sql:1: the line holds the text of a passage") as told:
                read()
            self.assertNotIn("apply_coupon", str(told.exception))
        self.assertIn("holds the text", SqlDumpCodec(FORM).check_format(str(self.files))[0])
        self.assertEqual(self.chunk.read_bytes(), before)

    def test_the_present_format_refuses_a_file_without_text(self) -> None:
        for read in (lambda: said_by_files(str(self.files), "sqldump-4"), lambda: dump_lines.read("chunk", self.chunk.read_bytes())):
            with self.assertRaises(ValueError):
                read()

    def test_beside_a_broken_file_the_passages_are_read_by_their_format(self) -> None:
        other, line = self.home / "old", "no line of ours\n"
        Computer(other, other, "sqldump-4").become(invented(NODES, PASSAGES))
        for folder in (self.files, other):
            (folder / "node.sql").write_text(line, encoding="utf-8")
        for folder, form, texts in ((self.files, FORM, dict.fromkeys(KNOWN)), (other, "sqldump-4", KNOWN)):
            with self.subTest(form), WikiCodec(dump_format=form).look(str(folder), "chunk") as unit:
                self.assertEqual({row["chunk_id"]: row["text"] for row in unit.find("chunk")}, texts)
        for folder, form, says in ((self.files, "sqldump-4", "text of the passage is missing"), (other, FORM, "holds the text of a passage")):
            with self.subTest(form, wrong=True), self.assertRaisesRegex(ValueError, f"chunk.sql:1: .*{says}"):
                WikiCodec(dump_format=form).look(str(folder), "chunk").__enter__()

    def test_a_clone_misses_the_texts_and_gets_them_without_a_file(self) -> None:
        before = self.chunk.read_bytes()
        self.assertEqual(self.there.texts(), dict.fromkeys(KNOWN))
        self.assertEqual(self.there.codec.keep_texts(str(self.files), {k: v for k, v in KNOWN.items() if v}), len(KNOWN))
        self.assertEqual((self.there.texts(), self.chunk.read_bytes()), (KNOWN, before))

    def test_a_changed_line_keeps_the_text(self) -> None:
        self.chunk.write_bytes(self.chunk.read_bytes().replace(b"'{}'", b"""'{"commit":"b"}'""", 1))
        self.assertEqual(self.here.bring_up(), "changed")
        self.assertEqual(self.here.texts(), KNOWN)

    def test_a_change_elsewhere_keeps_missing_texts_missing(self) -> None:
        rows = self.there.rows()
        rows.upsert("node", {**rows.table("node")[0], "summary": "another"})
        before = self.chunk.read_bytes()
        self.there.become(rows)
        self.assertEqual((self.there.texts(), self.chunk.read_bytes()), (dict.fromkeys(KNOWN), before))
        self.assertEqual(self.here.texts(), KNOWN)

    def test_no_new_passage_comes_without_its_text(self) -> None:
        rows = self.here.rows()
        rows.upsert("chunk", {**rows.table("chunk")[0], "chunk_id": "p9", "text": None})
        with self.assertRaises(ValueError):
            self.here.become(rows)


class RandomFiles(_Files):
    """Two computers change one wiki. Each has the text of every passage that it had it of, for as long as the row stands."""

    def any_changes(self, seed: int) -> None:
        r, rows = random.Random(seed), example_rows("shop")
        self.here.become(rows)
        known: list[dict[str, str | None]] = [{c["chunk_id"]: c["text"] for c in rows.table("chunk")}, dict.fromkeys(c["chunk_id"] for c in rows.table("chunk"))]
        computers, version = [self.here, self.there], 0
        for at in range(2):
            who = r.randrange(2)
            rows = computers[who].rows()
            kinds = [step for _ in range(r.choice([1, 2])) if (step := Changes(rows, r.randrange(999)).step())]
            had = known[who]
            rows.set_table("chunk", [{**c, "text": had.get(c["chunk_id"], c["text"])} for c in rows.table("chunk")])  # an id stands for one text
            computers[who].become(rows)
            there = {c["chunk_id"]: c["text"] for c in rows.table("chunk")}
            known[who], known[1 - who] = there, {key: known[1 - who].get(key) for key in there}
            if r.random() < 0.4:
                version += 1
                self.enterContext(mock.patch.object(living, "made_here", return_value=f"program {version} "))
                computers = [Computer(self.home / name, self.files) for name in "ab"]
            for computer, texts in zip(computers, known, strict=True):
                self.assertEqual(computer.texts(), texts, f"seed {seed}, step {at}, {kinds}")
        path = computers[0].database.path
        path.write_bytes(with_a_changed_letter(one_file(path), "chunk_row"))
        self.assertEqual(computers[0].texts(), dict.fromkeys(known[0]))
        self.assertEqual(computers[1].texts(), known[1])

    def test_no_text_goes_or_stands_with_another_row(self) -> None:
        self.any_changes(1)

    def test_no_text_goes_after_other_changes(self) -> None:
        self.any_changes(2)

    def test_no_text_goes_after_more_changes(self) -> None:
        self.any_changes(3)

    def test_no_text_goes_after_still_other_changes(self) -> None:
        self.any_changes(4)


if __name__ == "__main__":
    unittest.main()
