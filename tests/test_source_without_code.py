"""A code source that holds no program code counts as read; one that cannot be read, or holds nothing, does not."""

from __future__ import annotations

import json
import os
import re
import shutil
import sys
import tempfile
import tomllib
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.application import check_uc  # noqa: E402
from gungye_wiki.application.index_uc import SourceStatus  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from folders import remove_tree  # noqa: E402
from old_form import commit  # noqa: E402
from scripts import add_source, check, extract, fetch, init, record, update  # noqa: E402
from test_map_kb import run  # noqa: E402

DATA = {"seed/colours.sql": "INSERT INTO colour VALUES (1, 'green');\n", "README.md": "# Colours\n\nGreen is the first.\n"}


class TestSourceWithoutCode(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(self.root / "cache")))
        self.kb = self.root / "kb"
        self.ok(init.main, "--pack", str(ROOT / "packs" / "code-repo"))

    def ok(self, main, *args: str) -> str:
        code, out, err = run(main, "--kb", str(self.kb), *args)
        self.assertEqual(code, 0, out + err)
        return out

    def source(self, name: str, files: dict[str, str], *more: str) -> Path:
        commit(self.root / name, files)
        self.ok(add_source.main, name, str(self.root / name), "--kind", "code", *more)
        self.ok(fetch.main)
        return self.root / name

    def c15(self) -> str:
        _, out, err = run(check.main, "--kb", str(self.kb))
        return next(line for line in (out + err).splitlines() if "C15_sources_indexed" in line)

    def index(self, name: str) -> dict[str, str]:
        row = WikiCodec().read(str(self.kb / "dumps")).get("node", (f"idx.{name}/",))
        return json.loads(row["attrs_json"]) if row else {}

    def test_it_counts_as_read_and_the_command_says_so(self) -> None:
        self.source("seeds", DATA)
        self.assertIn("seeds: not indexed", self.c15())

        out = self.ok(extract.main)

        self.assertIn("source 'seeds': read whole, it holds no program code", out)
        self.assertTrue(self.index("seeds")["commit"])
        self.assertTrue(self.c15().startswith("ok "), self.c15())
        before = (self.kb / "dumps" / "node.sql").read_bytes()
        self.ok(extract.main)
        self.assertEqual((self.kb / "dumps" / "node.sql").read_bytes(), before)

    def test_code_that_comes_later_is_seen(self) -> None:
        repo = self.source("seeds", DATA)
        self.ok(extract.main)
        commit(repo, {"load.py": "def load():\n    return 1\n"})
        self.ok(fetch.main)
        self.assertIn("its files changed", self.c15())
        self.assertNotIn("no program code", self.ok(extract.main))

    def test_an_update_counts_it_as_read_too(self) -> None:
        self.source("seeds", DATA)
        code, out, err = run(update.main, "--kb", str(self.kb))
        self.assertIn("read seeds: nodes=0 edges=0", out, err)
        self.assertTrue(self.index("seeds"))
        self.assertNotIn("C15_sources_indexed seeds", out + err)

    def test_code_that_no_rule_reads_does_not_count(self) -> None:
        for name, file in (("web", "src/cart.ts"), ("tool", "main.go")):
            with self.subTest(file):
                self.source(name, {**DATA, file: "\n"})
                code, _, err = run(extract.main, "--kb", str(self.kb), "--source", name)
                self.assertEqual(code, 1)
                self.assertIn("zero extractor matches", err)
                self.assertFalse(self.index(name))

    def test_a_source_beside_it_that_gives_nothing_still_fails(self) -> None:
        self.source("seeds", DATA)
        self.source("tool", {"main.go": "\n"})
        code, out, err = run(extract.main, "--kb", str(self.kb))
        self.assertEqual(code, 1, out)
        self.assertIn("zero extractor matches", err)
        self.assertTrue(self.index("seeds"))
        self.assertIn("tool: not indexed", self.c15())
        self.assertIn("source 'tool': no extractor of pack 'code-repo' takes its code, as main.go", err)

    def test_a_pack_that_takes_no_code_is_not_asked_for_it(self) -> None:
        pack = self.root / "pack"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        rules = pack / "extract.toml"
        kept = [part for part in re.split(r"(?m)^(?=\[)", rules.read_text(encoding="utf-8")) if not part.startswith("[[extractor")]
        rules.write_text("".join(kept), encoding="utf-8")
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace(tomllib.loads(toml.read_text(encoding="utf-8"))["pack"], pack.as_posix()), encoding="utf-8")
        self.source("seeds", {**DATA, "load.py": "def load():\n    return 1\n"})
        out = self.ok(extract.main)
        self.assertRegex(out, "has no extractor for code, so load.py and other code is NOT read")
        self.assertRegex(self.c15(), "^ok .*has no extractor for code")

    def settle(self, line: str) -> None:
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write(f"\n[own_reader]\n{line}\n")

    def test_what_a_program_of_the_user_reads_is_named_and_passes(self) -> None:
        self.source("ledger", {"pay.cob": "       PROGRAM-ID. PAY.\n"})
        self.assertIn("ledger: not indexed", self.c15())
        self.settle('ledger = "tools/read_ledger.py, no pack reads COBOL"')
        self.assertRegex(self.c15(), r"^FAIL .*ledger: kb\.toml \[own_reader\] says that it is read by 'tools/read_ledger\.py, .*no row cites it")

        self.ok(record.main, "node", "--json", json.dumps({
            "id": "mod.pay", "type": "module", "label": "PAY", "summary": "The program is called PAY.", "origin": "agent",
            "confidence": "heuristic", "attrs_json": json.dumps({"path": "pay.cob"})}),
                "--evidence", "ledger:pay.cob:1")
        self.assertRegex(self.c15(), r"^ok .*ledger is read by 'tools/read_ledger\.py, no pack reads COBOL'")
        commit(self.root / "ledger", {"pay.cob": "       PROGRAM-ID. PAY.\n       STOP RUN.\n"})
        self.ok(fetch.main)
        self.assertRegex(self.c15(), r"^ok ")

        self.source("other", {"tax.cob": "       PROGRAM-ID. TAX.\n"})
        self.assertRegex(self.c15(), r"^FAIL .*other: not indexed")
        self.assertNotIn("ledger", self.c15())

    def test_what_our_readers_could_read_is_named(self) -> None:
        self.source("ledger", {"pay.cob": "       PROGRAM-ID. PAY.\n", "pay.py": "def pay():\n    return 1\n"})
        self.settle('ledger = "tools/read_ledger.py"\nleger = "tools/read_ledger.py"')
        said = self.c15()
        self.assertIn("ledger: Gungye Wiki can read 1 of its files, and [own_reader] leaves them out", said)
        self.assertIn("[own_reader] names 'leger', which is no registered code source", said)

    def test_how_a_reader_of_ours_read_it_does_not_count_any_more(self) -> None:
        self.source("tool", {"load.py": "def load():\n    return 1\n"})
        old = SourceStatus("tool", "main", tip="a", indexed="a", methods={"calls": "parse"}, mixed=("calls",), cited=True)
        own = replace(old, own_reader="tools/read.py")
        self.assertIn("mixed up files", old.problem)
        self.assertEqual(own.problem, "")
        for status, ok in ((old, False), (own, True)):
            with mock.patch.object(check_uc, "source_status", return_value=[status]):
                self.assertEqual(self.c15().startswith("ok"), ok)

    def test_a_program_of_the_user_needs_its_name(self) -> None:
        self.settle('ledger = " "')
        code, out, err = run(check.main, "--kb", str(self.kb))
        self.assertNotEqual(code, 0)
        self.assertIn('[own_reader] takes lines like <source> = "<your program that reads it, and why>"', out + err)

    def test_table_definitions_wait_for_the_map(self) -> None:
        self.source("schema", {"tables.sql": "CREATE TABLE colour (id INT);\n"}, "--settings", '{"ddl": {}}')
        self.assertIn("map.py reads its table definitions", self.ok(extract.main))
        self.assertIn("schema: not indexed", self.c15())

    def test_an_empty_or_a_missing_folder_fails(self) -> None:
        self.source("empty", {})
        code, _, err = run(extract.main, "--kb", str(self.kb))
        self.assertEqual(code, 1)
        self.assertIn("source 'empty': no file of its folder is in commit ", err)
        self.assertFalse(self.index("empty"))

        gone = self.source("seeds", DATA)
        remove_tree(gone)
        self.assertNotEqual(run(extract.main, "--kb", str(self.kb), "--source", "seeds")[0], 0)
        self.assertFalse(self.index("seeds"))


if __name__ == "__main__":
    unittest.main()
