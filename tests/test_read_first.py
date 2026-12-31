"""A model adds no function or class that a tool reads: the tool is run first, and the refusal says which."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, extract, fetch, init, record  # noqa: E402
from test_fresh_read import git  # noqa: E402
from test_peers import run  # noqa: E402


class ReadFirstTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        shop = self.top / "shop"
        shop.mkdir()
        git(shop, "init", "-q", "-b", "main")
        files = {"app.py": "def give_back(parcel):\n    return parcel\n", "Depot.kt": "fun store() = 1\n",
                 "old.py": "def shout():\n    print 'x'\n", "web.ts": "export function load() {}\n"}
        for name, text in files.items():
            (shop / name).write_text(text, encoding="utf-8")
        git(shop, "add", "-A")
        git(shop, "commit", "-qm", "v1")
        self.kb = str(self.top / "kb")
        self.ok(init, "--pack", str(ROOT / "packs/code-repo"))
        self.ok(add_source, "shop", str(shop), "--kind", "code")
        self.ok(fetch)

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out)
        return out

    @staticmethod
    def row(path: str, name: str, kind: str = "function", origin: str = "agent", node_id: str = "") -> dict:
        prefix = {"function": "fn", "class": "class"}[kind]
        return {"id": node_id or f"{prefix}.shop/{path}::{name}", "type": kind, "label": name, "summary": "gives it back",
                "attrs_json": json.dumps({"path": path, "symbol": name}), "origin": origin, "confidence": "heuristic"}

    def add(self, path: str, name: str, **more: str) -> tuple[int, str]:
        row = self.row(path, name, **more)
        return run(record, "node", "--kb", self.kb, "--json", json.dumps(row), "--evidence", f"shop:{path}:1")

    def refused(self, *args: str, **more: str) -> str:
        code, out = self.add(*args, **more)
        self.assertNotEqual(code, 0, out)
        self.assertIn("scripts/extract.py --source shop --kb", out)
        return out

    def test_before_the_run_a_model_is_sent_to_the_tool(self) -> None:
        self.assertIn("fn.shop/app.py::give_back", self.refused("app.py", "give_back"))  # how to go on

    def test_after_the_run_the_row_of_the_tool_takes_the_words(self) -> None:
        self.ok(extract)
        code, out = self.add("app.py", "give_back")
        self.assertEqual(code, 0, out)

    def test_after_the_run_it_is_still_the_tool_that_adds(self) -> None:
        self.ok(extract)
        self.refused("app.py", "made_up")

    def test_an_id_of_ones_own_is_no_way_around(self) -> None:
        self.refused("app.py", "give_back", node_id="fn.of.my.own")

    def test_before_the_first_read_a_file_that_no_tool_reads_waits_too(self) -> None:
        for path, name in (("Depot.kt", "store"), ("old.py", "shout")):
            self.assertIn("no program has read source 'shop' yet", self.refused(path, name))

    def test_the_same_where_many_rows_come_in_one_file(self) -> None:
        rows = self.top / "rows.jsonl"
        line = {"table": "node", "row": self.row("Depot.kt", "store"), "evidence": ["shop:Depot.kt:1"]}
        rows.write_text(json.dumps(line) + "\n", encoding="utf-8")
        code, out = run(record, "many", "--kb", self.kb, "--file", str(rows))
        self.assertNotEqual(code, 0, out)
        self.assertIn("scripts/extract.py --source shop --kb", out)
        self.ok(extract)
        self.ok(record, "many", "--file", str(rows))

    def test_what_no_tool_reads_stays_open_after_the_read(self) -> None:
        self.ok(extract)
        for path, name in (("Depot.kt", "store"), ("old.py", "shout")):  # no reader; a reader that cannot parse it
            code, out = self.add(path, name)
            self.assertEqual(code, 0, out)

    def test_a_file_of_the_map_is_sent_to_the_map(self) -> None:
        self.ok(extract)
        code, out = self.add("web.ts", "load")
        self.assertNotEqual(code, 0, out)
        self.assertIn("scripts/map.py --source shop --kb", out)

    def test_a_person_is_not_stopped(self) -> None:
        code, out = self.add("app.py", "give_back", origin="owner")
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
