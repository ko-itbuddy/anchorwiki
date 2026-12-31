"""A question in everyday words finds code whose name holds none of them: keyword -> its words ->
the name. No link between a row and a keyword is needed."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from tests import in_program  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402

CODE = "def settle_chargeback(amount):\n    return amount\n\n\ndef print_label(parcel):\n    return parcel\n"
FOUND = "fn.app/pay.py::settle_chargeback"


class WordsFindCodeTest(unittest.TestCase):
    def test_a_word_of_a_keyword_finds_the_name_without_a_link(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            kb, src, answers = root / "kb", root / "src", root / "answers.json"
            src.mkdir()
            (src / "pay.py").write_text(CODE, encoding="utf-8")
            env = os.environ | {"GUNGYE_WIKI_CACHE_DIR": str(root / "cache"), "GUNGYE_WIKI_CONFIG_DIR": str(root / "config")}

            def run(where: Path, *args: str) -> str:
                done = subprocess.run(args, cwd=where, capture_output=True, text=True, encoding="utf-8", env=env)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                return done.stdout

            def script(name: str, *args: str) -> str:
                done = in_program.start(name, [*args, "--kb", str(kb)], env, cwd=ROOT)
                self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                return done.stdout

            run(src, "git", "init", "-q", ".")
            run(src, "git", "add", "-A")
            run(src, "git", "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "code")
            script("init.py", "--pack", "packs/code-repo")
            script("add_source.py", "app", str(src), "--kind", "code")
            script("update.py")
            self.assertNotIn(FOUND, script("query.py", "이의", "--quick"))

            new = {"key": "dispute", "words": ["이의", "objection"], "from": ["chargeback"], "reason": "asked often"}
            answers.write_text(json.dumps({"new": [new]}, ensure_ascii=False), encoding="utf-8")
            script("words.py", "--answers", str(answers))
            script("build.py")
            self.assertIn(FOUND, script("query.py", "이의", "--quick"))
            ctx = load_kb_context(str(kb), sources="skip")
            self.assertEqual(read_rows(ctx.codec, str(ctx.dump_dir)).table("node_concept"), [])


if __name__ == "__main__":
    unittest.main()
