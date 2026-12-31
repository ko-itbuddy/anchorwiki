"""A code file that is not UTF-8 is named with the reason and not read; the other files are read."""

from __future__ import annotations

import json
import os
import subprocess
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
from gungye_wiki.domain.model import Source  # noqa: E402
from scripts import add_source, check, extract, fetch, ingest, init, record, refresh, update  # noqa: E402
from scripts import map as map_script  # noqa: E402
from scripts._wiring import make_vcs_by_kind  # noqa: E402
from test_peers import run  # noqa: E402
from tests.living_codec import read_dump_files  # noqa: E402

PROGRAM = "def 환불기간():\n    return 10\n\n\ndef plain():\n    return 1\n"
REASON = "it is not saved as UTF-8"


class CodeThatIsNotUtf8Test(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        self.shop, self.kb = top / "shop", str(top / "kb")
        self.shop.mkdir()
        self.git("init", "-q", "-b", "main")
        self.commit({"new.py": PROGRAM.replace("환불기간", "fine").replace("plain", "also_fine").encode()})
        self.ok(init, "--pack", str(ROOT / "packs/code-repo"))
        with (Path(self.kb) / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\nshop = "no language server in this test"\n')
        self.ok(add_source, "shop", str(self.shop), "--kind", "code")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=self.shop, check=True, capture_output=True)

    def commit(self, files: dict[str, bytes]) -> None:
        for name, body in files.items():
            (self.shop / name).write_bytes(body)
        self.git("add", "-A")
        self.git("commit", "-qm", "code")

    def run_it(self, command, *args: str) -> tuple[int, str]:  # noqa: ANN001
        return run(command, *args, "--kb", self.kb)

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = self.run_it(command, *args)
        self.assertEqual(code, 0, out)
        return out

    def rows(self, table: str) -> str:
        """The rows of one table as the files say them, one for each line: a format may keep parts of a row in other files."""
        files = {path.name: path.read_bytes() for path in (Path(self.kb) / "dumps").glob("*.sql")}
        return "".join(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n" for row in read_dump_files(files).get(table, []))

    def named(self, out: str) -> None:
        lines = [line for line in out.splitlines() if "old.py" in line and REASON in line]
        # update shows what its map step says, and then lists the file once among what failed.
        self.assertEqual(len([line for line in lines if not line.startswith("  not read ")] or lines), 1, out)
        self.assertNotIn("Traceback", out)
        self.assertNotIn("new.py cannot", out)

    def test_ingest_extract_and_map_name_it_and_read_the_others(self) -> None:
        self.commit({"old.py": PROGRAM.encode("cp949")})
        self.ok(fetch)
        for command, *args in ((ingest,), (map_script, "--servers", "off"), (update,)):
            with self.subTest(command.__name__):
                self.named(self.run_it(command, *args)[1])
        self.assertIn("also_fine", self.rows("node"))
        self.assertIn("also_fine", self.rows("chunk"))
        for table in ("node", "chunk"):
            self.assertNotIn("\ufffd", self.rows(table))
            self.assertNotIn("shop/old.py::", self.rows(table))  # no function of it; the gap may name the file

    def test_what_was_read_before_stays_and_is_not_called_changed(self) -> None:
        self.commit({"old.py": PROGRAM.encode()})
        self.ok(fetch)
        self.ok(ingest)
        self.ok(extract)
        before = self.rows("node"), self.rows("chunk")
        self.commit({"old.py": PROGRAM.encode("cp949")})
        self.ok(fetch)
        for command in (ingest, extract, refresh, check):
            with self.subTest(command.__name__):
                self.assertNotIn("Traceback", self.run_it(command)[1])
        self.assertIn("old.py", self.rows("chunk"))
        self.assertIn("환불기간", self.rows("node"))
        self.assertEqual(self.rows("node").count("fn.shop/old.py"), before[0].count("fn.shop/old.py"))

    def test_a_fact_cannot_cite_it(self) -> None:
        self.commit({"old.py": PROGRAM.encode("cp949")})
        self.ok(fetch)
        row = {"id": "function.x", "type": "function", "label": "x", "summary": "x", "origin": "person", "confidence": "heuristic", "attrs_json": "{}"}
        code, out = self.run_it(record, "node", "--json", json.dumps(row), "--evidence", "shop:old.py:1")
        self.assertEqual(code, 2, out)
        self.assertIn(f"cannot cite shop:old.py: {REASON}", out)

    def test_an_older_version_that_is_not_utf8_is_passed_over(self) -> None:
        self.commit({"old.py": PROGRAM.encode("cp949")})
        self.commit({"old.py": PROGRAM.encode()})
        vcs, src = make_vcs_by_kind()["code"], Source("shop", "code", str(self.shop))
        self.assertEqual(len(vcs.commits_of(src, "old.py")), 1)
        self.assertEqual([text for _, text in vcs.dated_versions(src, vcs.head(src), "old.py")], [PROGRAM])

    def test_files_that_are_utf8_are_reported_as_before(self) -> None:
        self.commit({"old.py": PROGRAM.encode("utf-8-sig"), "picture.png": b"\x89PNG\r\n\x00\xff"})
        self.ok(fetch)
        for command in (ingest, extract):
            self.assertNotIn(REASON, self.ok(command))


if __name__ == "__main__":
    unittest.main()
