"""Two people write into one knowledge base on two branches, git joins them, and a person keeps the lines of both."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.domain.joined_lines import each_once
from scripts import build, check, init, record
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script


def run(script, *args: str) -> tuple[int, str]:
    code, out, err = run_script(script.main, *args)
    return code, out + err


class TwoBranches(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(tempfile.mkdtemp()).resolve() / "kb"
        self.addCleanup(shutil.rmtree, self.kb.parent, True)
        self.assertEqual(run(init, "--kb", str(self.kb), "--pack", "packs/code-repo")[0], 0)
        self.git("init", "-q", "-b", "main")
        self.commit("start")

    def git(self, *words: str) -> tuple[int, str]:
        done = subprocess.run(
            ["git", "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", *words],
            cwd=self.kb, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout + done.stderr

    def commit(self, words: str) -> None:
        self.git("add", "-A")
        self.assertEqual(self.git("commit", "-qm", words)[0], 0)

    def say(self, **phrases: str) -> None:
        for key, phrase in phrases.items():
            row = {"key": key, "phrase": phrase, "confidence": "heuristic"}
            code, out = run(record, "concept", "--json", json.dumps(row), "--kb", str(self.kb))
            self.assertEqual(code, 0, out)

    def join(self, one: dict[str, str], two: dict[str, str]) -> None:
        for name, phrases in (("one", one), ("two", two)):
            self.git("checkout", "-q", "-b", name, "main")
            self.say(**phrases)
            self.commit(name)
        self.assertNotEqual(self.git("merge", "one")[0], 0)
        place = self.kb / "dumps" / "concept.sql"
        lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
        self.assertTrue(any(line.startswith("<<<<<<< ") for line in lines))
        kept = [line for line in lines if not line.startswith(("<<<<<<< ", "=======", ">>>>>>> "))]
        place.write_text("".join(kept), encoding="utf-8", newline="\n")

    def phrases(self) -> list[tuple[str, str]]:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return [(c["key"], c["phrase"]) for c in ctx.codec.read(str(ctx.dump_dir)).table("concept") if c["key"] > "x"]

    def test_what_both_wrote_alike_is_there_once(self) -> None:
        self.join({"yak_a": "a", "zebra": "zebra", "zoo_a": "a"}, {"yak_b": "b", "zebra": "zebra", "zoo_b": "b"})
        code, out = run(build, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.phrases()), [("yak_a", "a"), ("yak_b", "b"), ("zebra", "zebra"), ("zoo_a", "a"), ("zoo_b", "b")])
        self.assertIn("next command that writes", run(check, "--kb", str(self.kb))[1])
        self.say(zulu="zulu")
        self.assertNotIn("not strictly sorted", run(check, "--kb", str(self.kb))[1])

    def test_what_they_wrote_differently_is_named_and_nothing_is_written(self) -> None:
        self.join({"zebra": "private words"}, {"zebra": "striped horse"})
        place = self.kb / "dumps" / "concept.sql"
        before = place.read_bytes()
        row = json.dumps({"key": "zulu", "phrase": "zulu", "confidence": "heuristic"})
        for script, args in ((build, ()), (check, ()), (record, ("concept", "--json", row))):
            with self.subTest(script.__name__):
                code, out = run(script, *args, "--kb", str(self.kb))
                self.assertEqual(code, 1, out)
                self.assertRegex(out, r"concept\.sql: lines \d+ and \d+ are both 'zebra'")
                self.assertNotIn("private words", out)
                self.assertNotIn("Traceback", out)
        self.assertEqual(place.read_bytes(), before)

    def test_two_proofs_or_reviews_under_one_number_can_both_stay(self) -> None:
        proof = {"row_key": "node:a", "seq": 1, "kind": "code", "source": "s", "locator_json": "{}", "anchor_json": "{}"}
        with self.assertRaisesRegex(ValueError, "another number"):
            each_once("evidence", [proof, {**proof, "source": "t"}])
        self.assertEqual(len(each_once("evidence", [proof, {**proof, "seq": 2}, dict(proof)])), 2)


if __name__ == "__main__":
    unittest.main()
