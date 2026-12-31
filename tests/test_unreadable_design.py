"""A design file that cannot be read is named with the reason; every other design is stored all the same."""

from __future__ import annotations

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
from gungye_wiki.domain.design_unit import DesignUnitSpec, render_unit_markdown  # noqa: E402
from scripts import add_source, check, extract, fetch, ingest, init  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from test_peers import run  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402


def unit(name: str) -> str:
    return render_unit_markdown(DesignUnitSpec(unit_id=name, title=f"화면 {name}", body=f"## {name}\n\n환불을 신청합니다\n"))


class UnreadableDesignTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        self.designs, self.kb = top / "designs", str(top / "kb")
        self.designs.mkdir()
        self.ok(init, "--pack", str(ROOT / "packs/ui-design"))
        self.write("a")
        self.write("b")
        self.ok(add_source, "d", str(self.designs), "--kind", "design")
        for command in (fetch, ingest, extract):
            self.ok(command)

    def write(self, name: str, encoding: str = "utf-8") -> None:
        (self.designs / f"{name}.unit.md").write_bytes(unit(name).encode(encoding))

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args, "--kb", self.kb)
        self.assertEqual(code, 0, out)
        return out

    def stored(self) -> set[str]:
        ctx = load_kb_context(self.kb, sources="skip")
        return {str(row["id"]) for row in read_rows(ctx.codec, str(ctx.dump_dir)).table("node")}

    def test_extract_names_the_file_and_stores_the_others(self) -> None:
        self.write("b", "cp949")
        self.write("c")
        self.ok(fetch)
        code, out = run(ingest, "--kb", self.kb)
        self.assertEqual(code, 1, out)
        code, out = run(extract, "--kb", self.kb)
        self.assertEqual(code, 1, out)
        self.assertIn("b.unit.md cannot be read: it is not saved as UTF-8", out)
        self.assertLessEqual({"screen.a", "screen.b", "screen.c"}, self.stored())

    def test_extract_before_ingest_says_what_to_run_and_stores_the_others(self) -> None:
        self.write("c")
        self.ok(fetch)
        code, out = run(extract, "--kb", self.kb)
        self.assertEqual(code, 1, out)
        self.assertIn("c.unit.md cannot be read: its text is not stored yet, run ingest.py first and then extract.py again", out)
        self.assertEqual({"screen.a", "screen.b"}, {i for i in self.stored() if i.startswith("screen.")})
        self.ok(ingest)
        self.ok(extract)
        self.assertIn("screen.c", self.stored())

    def test_what_was_read_from_the_file_before_is_not_called_gone(self) -> None:
        self.write("b", "cp949")
        self.ok(fetch)
        code, out = run(check, "--kb", self.kb)
        self.assertIn("ok C7_evidence_current 2 (warnings=1)", out)  # b alone could not be looked at


if __name__ == "__main__":
    unittest.main()
