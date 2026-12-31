"""Two people write into one knowledge base on two branches, git joins them, and a person keeps the lines of both."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.model import Rows
from scripts import build, check, init, record
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.living_codec import read_rows, write_rows

ROW = "node:function.shop/a.py#pay"


def proof(place: str) -> dict:
    return {"row_key": ROW, "kind": "code", "source": "shop", "locator_json": '{"path":"%s"}' % place, "anchor_json": "{}"}


def review(reason: str) -> dict:
    return {"row_key": ROW, "verdict": "unresolved", "row_sha256": "0" * 64, "reason": reason, "reviewer_checklist_version": "t",
            "reviewed_at": "2026-12-01T00:00:00+00:00"}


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
        return [(c["key"], c["phrase"]) for c in read_rows(ctx.codec, str(ctx.dump_dir)).table("concept") if c["key"] > "x"]

    def test_what_both_wrote_alike_is_there_once(self) -> None:
        self.join({"yak_a": "a", "zebra": "zebra", "zoo_a": "a"}, {"yak_b": "b", "zebra": "zebra", "zoo_b": "b"})
        code, out = run(build, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        self.assertEqual(sorted(self.phrases()), [("yak_a", "a"), ("yak_b", "b"), ("zebra", "zebra"), ("zoo_a", "a"), ("zoo_b", "b")])
        self.assertIn("not strictly sorted by PK; this puts them in order", run(check, "--kb", str(self.kb))[1])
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

    def add(self, table: str, *new: dict) -> None:
        ctx = load_kb_context(str(self.kb), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        write_rows(ctx.codec, str(ctx.dump_dir), Rows({**{t: rows.table(t) for t in rows.to_dict()}, table: [*rows.table(table), *new]}))

    def table(self, name: str) -> list[dict]:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir)).table(name)

    def join_rows(self, table: str, one: dict, two: dict) -> None:
        for name, row in (("one", one), ("two", two)):
            self.git("checkout", "-q", "-b", name, "main")
            self.add(table, row)
            self.commit(name)
        if self.git("merge", "one")[0]:  # a person keeps the lines of both
            for place in sorted((self.kb / "dumps").glob("*.sql")):
                lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
                if any(x.startswith(("<<<<<<< ", "=======", ">>>>>>> ")) for x in lines):
                    place.write_text("".join(x for x in lines if not x.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8", newline="\n")

    def start(self) -> None:
        self.add("source", {"name": "shop", "kind": "code", "location": "https://example.com/shop", "main_branch": "main", "settings_json": "{}"})
        self.add("node", {"id": ROW.removeprefix("node:"), "type": "function", "label": "pay", "summary": "",
                          "attrs_json": '{"path":"a.py","symbol":"pay","language":"python"}', "origin": "extract", "confidence": "heuristic"})
        self.add("evidence", {**proof("a.py"), "seq": 1})
        self.commit("a function with one proof")

    def test_a_second_proof_from_each_branch_stays(self) -> None:
        self.start()
        self.join_rows("evidence", {**proof("b.py"), "seq": 2}, {**proof("c.py"), "seq": 2})
        self.assertEqual(sorted(e["locator_json"] for e in self.table("evidence")), ['{"path":"a.py"}', '{"path":"b.py"}', '{"path":"c.py"}'])
        code, out = run(build, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)

    def test_a_review_from_each_branch_stays(self) -> None:
        self.start()
        self.join_rows("review", {**review("of one"), "round": 1}, {**review("of two"), "round": 1})
        self.assertEqual(sorted(r["reason"] for r in self.table("review")), ["of one", "of two"])
        code, out = run(build, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)

if __name__ == "__main__":
    unittest.main()
