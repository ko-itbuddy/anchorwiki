"""Nested paths (`src/a.ts` next to `src/src/a.ts`) in the map and in the tables."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tests  # noqa: E402, F401 - settings of its own
from test_map_kb import NEEDS_PARSERS, ROOT, KbCase, run  # noqa: E402
from test_map_write import commit, git  # noqa: E402
from test_nested_paths import old_version  # noqa: E402

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from scripts import add_source, check, ddl, extract, fetch, init  # noqa: E402

CALL = "export function {name}(url_{name}: string) {{\n  return fetch(url_{name});\n}}\n"
TABLE = "CREATE TABLE {name} (id bigint NOT NULL, PRIMARY KEY (id)) ENGINE=InnoDB;\n"


def files(folder: str, name: str, text: str) -> dict[str, str]:
    return {f"{folder}/{name}": text.format(name="outer"), f"{folder}/{folder}/{name}": text.format(name="inner")}


@NEEDS_PARSERS
class MapNestedTest(KbCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        kb = str(cls.template / "kb")
        assert run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0] == 0
        (cls.template / "web").mkdir()
        git(cls.template / "web", "init", "-b", "main")
        commit(cls.template / "web", files("src", "a.ts", CALL))
        done = run(add_source.main, "web", "../web/src", "--kb", kb, "--kind", "code", "--branch", "main")
        assert done[0] == 0, done

    def callers(self) -> dict[str, str]:
        """Path of each call that could not be linked -> the function it is in."""
        found = {}
        for item in self.rows().table("evidence"):
            node = self.rows().get("node", (item["row_key"].removeprefix("node:"),))
            if node and node["type"] == "gap":
                found[json.loads(item["locator_json"])["path"]] = json.loads(node["attrs_json"])["from"]
        return found

    def test_the_old_map_fails_the_check_and_is_drawn_again(self) -> None:
        with old_version():
            self.map()
        self.assertIn("outer", self.callers()["src/a.ts"])
        self.assertTrue(self.c15().startswith("FAIL"), self.c15())
        self.map()  # nothing in the source changed; it is read again all the same
        self.assertIn("outer", self.callers()["a.ts"])
        self.assertIn("inner", self.callers()["src/a.ts"])
        self.assertFalse(self.c15().startswith("FAIL"), self.c15())
        before = self.bytes()
        self.assertIn("unchanged", "".join(self.map()).lower())
        self.assertEqual(before, self.bytes())

    def test_map_and_extraction_together_leave_no_wrong_row(self) -> None:
        commit(self.root / "web", files("src", "b.py", "def {name}():\n    return 1\n"))
        with old_version():
            self.extract()
            self.map()
        wrong = {n["id"] for n in self.rows().table("node") if n["type"] == "function"}
        self.assertIn("fn.web/src/b.py::outer", wrong)
        self.map()
        self.extract()
        text = next(x for x in run(check.main, "--kb", str(self.kb))[1].splitlines() if "C7" in x)
        self.assertTrue(text.startswith("ok"), text)
        ids = {n["id"] for n in self.rows().table("node") if n["type"] == "function"}
        self.assertEqual(ids, {f"fn.web/{f}" for f in ("a.ts::outer", "src/a.ts::inner", "b.py::outer", "src/b.py::inner")})


@NEEDS_PARSERS
class TablesNestedTest(unittest.TestCase):
    def test_the_old_tables_fail_the_check_and_are_drawn_again(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        kb = str(root / "kb")
        self.assertEqual(run(init.main, "--kb", kb, "--pack", str(ROOT / "packs" / "code-repo"))[0], 0)
        (root / "work").mkdir()
        git(root / "work", "init", "-b", "main")
        commit(root / "work", files("db", "t.sql", TABLE))
        settings = json.dumps({"ddl": {"schema": "shop"}})
        done = run(add_source.main, "db", "../work/db", "--kb", kb, "--kind", "code", "--branch", "main", "--settings", settings)
        self.assertEqual(done[0], 0, done)

        def draw() -> dict[str, str]:
            self.assertEqual((done := run(ddl.main, "--kb", kb))[0], 0, done)
            rows = SqlDumpCodec("sqldump-3").read(str(root / "kb" / "dumps"))
            tables = {f"node:{n['id']}": n["label"] for n in rows.table("node") if n["type"] == "table"}
            return {tables[e["row_key"]]: json.loads(e["locator_json"])["path"]
                    for e in rows.table("evidence") if e["row_key"] in tables}

        def c15() -> str:
            return next(x for x in run(check.main, "--kb", kb)[1].splitlines() if "C15" in x)

        self.assertEqual(run(fetch.main, "--kb", kb)[0], 0)
        with old_version():
            self.assertEqual({k.rpartition(".")[2] for k in draw()}, {"outer"})
        self.assertTrue(c15().startswith("FAIL"), c15())
        self.assertEqual({k.rpartition(".")[2]: v for k, v in draw().items()}, {"outer": "t.sql", "inner": "db/t.sql"})
        self.assertFalse(c15().startswith("FAIL"), c15())


del KbCase

if __name__ == "__main__":
    unittest.main()
