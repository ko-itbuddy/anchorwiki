"""What a hand writes is a hand's: it is never stored as a tool's, and no tool takes it away."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from scripts import add_source, init, record, update
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows

CODE = "def pay(x):\n    return x\n\n\nclass Till:\n    def open(self):\n        return 1\n"
CLASS, METHOD, PAY = "cla.code/a.py::Till", "fn.code/a.py::Till.open", "fn.code/a.py::pay"


class HandRows(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.kb, self.code = str(self.tmp / "kb"), self.tmp / "code"
        self.code.mkdir()
        subprocess.run(("git", "init", "-q", "-b", "main"), cwd=self.code, check=True)
        (self.code / "a.rb").write_text("class Idea\nend\n", encoding="utf-8")
        self.commit(CODE)
        self.ok(init, "--pack", "packs/code-repo")
        self.ok(add_source, "code", str(self.code), "--kind", "code")
        self.ok(update)

    def commit(self, text: str) -> None:
        (self.code / "a.py").write_text(text, encoding="utf-8")
        for words in (("add", "-A"), ("-c", "user.name=n", "-c", "user.email=n@example.com", "commit", "-qm", "s")):
            subprocess.run(("git", "-c", "commit.gpgsign=false", *words), cwd=self.code, check=True)

    def ok(self, script, *args: str) -> None:
        code, out, err = run_script(script.main, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out + err)

    def write(self, table: str, row: dict, *more: str) -> tuple[int, str]:
        code, out, err = run_script(
            record.main, table, "--json", json.dumps({"confidence": "heuristic", **row}), *more, "--kb", self.kb)
        return code, out + err

    def stored(self, table: str, key: tuple[str, ...]) -> dict:
        ctx = load_kb_context(self.kb, sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir)).get(table, key)

    def test_a_new_row_is_never_stored_as_a_tools(self) -> None:
        place = ("--evidence", "code:a.rb:1")  # no tool reads this file: what one reads is the tool's to add
        node = {**self.stored("node", (CLASS,)), "id": "cla.code/a.rb::Idea", "label": "Idea", "attrs_json": {"path": "a.rb", "symbol": "Idea"}}
        edge = {"src": CLASS, "rel": "contains", "dst": node["id"]}
        for table, row, key in (("node", node, (node["id"],)), ("edge", edge, tuple(edge.values()))):
            with self.subTest(table):
                code, said = self.write(table, {**row, "origin": "extract"}, *place)
                self.assertEqual(code, 1, said)
                self.assertIn("is for tools; use 'agent' or 'owner'", said)
                self.assertNotIn("Traceback", said)
                self.assertIsNone(self.stored(table, key))
                code, said = self.write(table, {**row, "origin": "agent"}, *place)
                self.assertEqual(code, 0, said)

    def test_a_corrected_row_belongs_to_the_hand_through_every_later_map(self) -> None:
        node, edge = self.stored("node", (PAY,)), self.stored("edge", (CLASS, "contains", METHOD))
        self.assertEqual((node["origin"], edge["origin"]), ("extract", "extract"))
        node = {**node, "summary": "Said by a person.", "attrs_json": json.loads(node["attrs_json"])}
        for table, row in (("node", node), ("edge", edge)):
            code, said = self.write(table, row)
            self.assertEqual(code, 1, said)
            self.assertIn("neither changes nor deletes it", said)
            self.assertEqual(self.write(table, {**row, "origin": "agent"})[0], 0)
        mine = self.stored("node", (PAY,)), self.stored("edge", (CLASS, "contains", METHOD))
        self.assertEqual((mine[0]["summary"], mine[1]["origin"]), ("Said by a person.", "agent"))
        for text in (CODE, "X = 1\n" + CODE.replace("return x", "return x + 0"), "def other():\n    return 2\n"):
            with self.subTest(text[:12]):
                if text != CODE:
                    self.commit(text)
                code, out, err = run_script(update.main, "--kb", self.kb)
                self.assertEqual(code, 0, out + err)
                if "def pay" in text:
                    changed = int(text != CODE)
                    self.assertIn(f"1 item(s) corrected by hand and kept, {changed} of them with a changed original", out)
                self.assertEqual((self.stored("node", (PAY,)), self.stored("edge", (CLASS, "contains", METHOD))), mine)


if __name__ == "__main__":
    unittest.main()
