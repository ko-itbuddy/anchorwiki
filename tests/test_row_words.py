"""Everyday words of a row: a search finds the row by them, nothing shows them as facts."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.domain.alignment import expand  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.validator import validate_rows  # noqa: E402
from scripts import query, words  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

CHARGE = "fn.shop-code/payments.py::charge"
CANCEL = "rule.cancel_before_ship"
PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))


def run(command, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with redirect_stdout(out), redirect_stderr(out):
        code = command.main(list(args))
    return code, out.getvalue()


class RowWordsTest(unittest.TestCase):
    def setUp(self) -> None:
        kb, self.store, _ = _shop_kb_copy(self)
        accept_places(self, kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        self.kb, self.dumps = str(kb), str(kb / "dumps")
        rows = self.rows()  # the example has words already: start without them
        for table, column in (("term", "concept"), ("node_concept", "concept"), ("concept", "key")):
            rows.set_table(table, [r for r in rows.table(table) if not r[column].startswith("say.")])
        SqlDumpCodec().write(self.dumps, rows)
        self.file = Path(self.enterContext(tempfile.TemporaryDirectory())) / "words.json"

    def rows(self):
        return SqlDumpCodec().read(self.dumps)

    def words(self, *args: str, code: int = 0) -> str:
        done = run(words, "--kb", self.kb, *args)
        self.assertEqual(done[0], code, done[1])
        return done[1]

    def found(self, *terms: str) -> list[str]:
        self.store.rebuild(self.rows(), PACK, compute_fingerprint(PACK.raw_fingerprint, SqlDumpCodec().fingerprint(self.dumps)))
        return [n["id"] for n in self.store.search_nodes(list(terms))]

    def test_a_row_is_found_by_a_word_that_no_source_holds(self) -> None:
        self.assertEqual(self.found("대금"), [])
        self.assertIn("new=2", self.words("--row", CHARGE, "--add", "대금  받기; 카드 긁기;대금 받기"))
        self.assertEqual(self.found("대금"), [CHARGE])
        self.assertIn("new=0", self.words("--row", CHARGE, "--add", "대금 받기"))

    def test_the_words_stay_out_of_the_answer_and_out_of_other_rows(self) -> None:
        self.words("--row", CHARGE, "--add", "대금 받기;카드 긁기")
        rows = self.rows()
        found = expand("대금 받기", rows)
        self.assertEqual((found.nodes, found.added), ({CHARGE: 1.0}, []))
        self.assertEqual({t["confidence"] for t in rows.table("term") if t["concept"] == f"say.{CHARGE}"}, {"heuristic"})
        self.assertEqual(validate_rows(rows, PACK), [])
        self.found("대금")
        code, shown = run(query, "대금", "--kb", self.kb)
        self.assertEqual(code, 0, shown)
        self.assertIn(CHARGE, shown)
        self.assertNotIn("카드 긁기", shown)

    def test_a_file_of_words_and_what_is_missing(self) -> None:
        before = {r["id"] for r in json.loads(self.words("--missing"))}
        self.assertIn(CHARGE, before)
        self.assertFalse([i for i in before if i.startswith("idx.")])
        self.file.write_text(json.dumps({CHARGE: ["대금 받기"], CANCEL: ["안 살래요"]}, ensure_ascii=False), encoding="utf-8")
        self.words("--file", str(self.file))
        self.assertEqual(before - {r["id"] for r in json.loads(self.words("--missing"))}, {CHARGE, CANCEL})

    def test_a_mistake_writes_nothing(self) -> None:
        before = SqlDumpCodec().fingerprint(self.dumps)
        for given in ({"fn.none": ["x"]}, {CHARGE: ["x"], CANCEL: [" "]}, {}, [], {CHARGE: "x"}):
            self.file.write_text(json.dumps(given), encoding="utf-8")
            self.assertIn("FAIL", self.words("--file", str(self.file), code=1))
        self.words(code=2)
        self.words("--row", CHARGE, code=2)
        self.assertEqual(before, SqlDumpCodec().fingerprint(self.dumps))


if __name__ == "__main__":
    unittest.main()
