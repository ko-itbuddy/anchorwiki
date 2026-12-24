"""No row without a source: what a person or a model says about the world cites a registered source."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import add_source, answer, build, check, init, record, update
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows, write_rows

ADVICE = ("document in a git folder", "commit", "add_source.py", "--evidence")


def fn(name: str, summary: str = "Cancels an order.") -> str:
    return json.dumps({"id": f"fn.{name}", "type": "function", "label": name, "summary": summary,
                       "attrs_json": {"path": "a.py", "symbol": name}, "origin": "agent", "confidence": "heuristic"})


MODULE = json.dumps({"id": "mod.orders", "type": "module", "label": "orders", "summary": "", "attrs_json": {"path": "a.py"},
                     "origin": "agent", "confidence": "heuristic"})
CONTAINS = json.dumps({"src": "mod.orders", "rel": "contains", "dst": "fn.cancel", "origin": "agent", "confidence": "heuristic"})


class NoRowWithoutASource(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kb, self.folder = str(self.tmp / "kb"), self.tmp / "src"
        self.ok(init, "--pack", "packs/code-repo")

    def run_(self, script, *args: str) -> tuple[int, str]:
        code, out, err = run_script(script.main, *args, "--kb", self.kb)
        return code, out + err

    def ok(self, script, *args: str) -> str:
        code, said = self.run_(script, *args)
        self.assertEqual(code, 0, said)
        return said

    def refused(self, *args: str) -> str:
        code, said = self.run_(record, *args)
        self.assertNotEqual(code, 0, said)
        for words in ADVICE:
            self.assertIn(words, said)
        return said

    def register(self) -> str:
        """A registered document in a git folder; returns the place to cite."""
        self.folder.mkdir()
        (self.folder / "notes.md").write_text("# Orders\n\nA cancel releases the stock.\n", encoding="utf-8")
        for words in (("init", "-q", "-b", "main"), ("add", "-A"),
                      ("-c", "user.name=n", "-c", "user.email=n@example.com", "commit", "-qm", "s")):
            subprocess.run(("git", "-c", "commit.gpgsign=false", *words), cwd=self.folder, check=True)
        self.ok(add_source, "notes", str(self.folder), "--kind", "doc")
        self.ok(update)
        return "notes:notes.md:Orders"

    def rows(self):
        ctx = load_kb_context(self.kb, sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def stored_earlier(self, *names: str) -> None:
        """Rows that an older version wrote without evidence."""
        ctx = load_kb_context(self.kb, sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        for name in names:
            row = json.loads(fn(name))
            rows.upsert("node", {**row, "attrs_json": json.dumps(row["attrs_json"])})
        self.assertFalse(write_rows(ctx.codec, str(ctx.dump_dir), rows))

    def test_a_new_row_without_evidence_is_refused_with_the_way_to_give_one(self) -> None:
        self.refused("node", "--json", fn("cancel"))
        self.assertIsNone(self.rows().get("node", ("fn.cancel",)))
        place = self.register()
        self.refused("node", "--json", fn("cancel"))
        self.ok(record, "node", "--json", fn("cancel"), "--evidence", place)
        self.ok(record, "node", "--json", MODULE, "--evidence", place)
        self.refused("edge", "--json", CONTAINS)
        self.ok(record, "edge", "--json", CONTAINS, "--evidence", place)

    def test_evidence_at_a_source_that_is_not_registered_is_refused(self) -> None:
        self.register()
        said = {"kind": "doc", "source": "elsewhere", "locator_json": {"path": "a.md"}, "anchor_json": {"sha256": "0" * 64}}
        code, out = self.run_(record, "node", "--json", fn("cancel"), "--evidence", json.dumps(said))
        self.assertNotEqual(code, 0, out)
        self.assertIn("not in this knowledge base", out)
        self.assertIsNone(self.rows().get("node", ("fn.cancel",)))

    def test_one_refused_line_of_many_writes_nothing(self) -> None:
        place = self.register()
        lines = [{"table": "node", "row": json.loads(fn("cancel")), "evidence": [place]}, {"table": "node", "row": json.loads(fn("release"))}]
        file = self.tmp / "rows.jsonl"
        file.write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
        said = self.refused("many", "--file", str(file))
        self.assertIn("line 2", said)
        self.assertIsNone(self.rows().get("node", ("fn.cancel",)))

    def test_a_row_with_evidence_can_be_corrected(self) -> None:
        place = self.register()
        self.ok(record, "node", "--json", fn("cancel"), "--evidence", place)
        self.ok(record, "node", "--json", fn("cancel", "Cancels a paid order."))
        self.assertEqual(self.rows().get("node", ("fn.cancel",))["summary"], "Cancels a paid order.")

    def test_a_row_stored_earlier_changes_only_with_evidence_and_takes_search_words(self) -> None:
        place = self.register()
        self.stored_earlier("cancel")
        self.refused("node", "--json", fn("cancel", "Something else."))
        self.ok(record, "node", "--json", fn("cancel"), "--new-keyword",
                json.dumps({"key": "cancellation", "words": ["취소", "cancellation"], "from": [], "reason": "asked often"}))
        self.ok(record, "term", "--json", json.dumps({"term": "stornieren", "concept": "cancellation", "origin": "agent", "evidence": "", "confidence": "heuristic"}))
        self.ok(record, "node", "--json", fn("cancel", "Something else."), "--evidence", place)

    def test_check_fails_a_wiki_without_a_source_and_says_what_to_do(self) -> None:
        self.stored_earlier("cancel")
        self.ok(build)
        code, said = self.run_(check)
        self.assertEqual(code, 1, said)
        line = next(x for x in said.splitlines() if " C3_inputs_present " in x)
        self.assertTrue(line.startswith("FAIL"), line)
        for words in ADVICE:
            self.assertIn(words, line)
        code, said = self.run_(update)
        self.assertEqual(code, 1, said)
        for words in ADVICE:
            self.assertIn(words, said)

    def test_check_warns_of_rows_stored_earlier_and_answers_keep_their_mark(self) -> None:
        self.register()
        self.stored_earlier(*(f"old{n}" for n in range(7)))
        self.ok(build)
        code, said = self.run_(check)
        self.assertEqual(code, 0, said)
        line = next(x for x in said.splitlines() if " C3_inputs_present " in x)
        self.assertTrue(line.startswith("WARN"), line)
        self.assertIn("7 row(s)", line)
        for n in range(5):
            self.assertIn(f"node:fn.old{n}", line)
        self.assertNotIn("node:fn.old5", line)
        self.assertIn("2 more", line)
        self.assertIn("미확인", self.ok(answer, "old3"))


if __name__ == "__main__":
    unittest.main()
