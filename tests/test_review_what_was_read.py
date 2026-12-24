"""A model passes the text that it read, not the text that stands there by then."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.gateway import init_kb, record_row  # noqa: E402
from kagkit.application.review_uc import add_review_verdict, next_review_item, promote_row  # noqa: E402
from scripts import promote, review  # noqa: E402
from tests.shell_lines import words_of  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.test_removal import node, proof, rows_of  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
CLOCK = FixedClock(datetime(2026, 12, 2, 3, 4, 5, tzinfo=timezone.utc))
KEY = "node:x"


class TestWhatWasRead(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        self.codec, self.dumps = SqlDumpCodec("sqldump-4", clock=CLOCK), str(self.kb / "dumps")
        init_kb(LocalFS(ROOT), TomlPackLoader(), self.codec, CLOCK, kb_dir=str(self.kb), pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"), codec_name="sqldump-4")
        self.record("source", rows_of().table("source")[0])
        self.say("what the reviewer reads")
        item = next_review_item(self.codec.read(self.dumps), {KEY})
        assert item is not None
        self.read = item.row_sha256

    def record(self, table: str, row: dict[str, Any], evidence: list[dict[str, Any]] | None = None) -> None:
        done = record_row(self.codec, self.dumps, PACK, faults_of, table, row, evidence)
        self.assertTrue(done.ok, done.error)

    def say(self, text: str, seq: int = 1) -> None:
        self.record("node", {**node("x", text), "confidence": "heuristic"}, [proof(KEY, seq)])

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in Path(self.dumps).glob("*.sql")}

    def add(self, verdict: str = "pass", sha: str | None = None, by_person: bool = False):
        return add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=KEY, verdict=verdict, reason="read it",
                                  expected_sha256=sha, by_person=by_person)

    def refused(self, done: Any, *said: str) -> None:
        self.assertFalse(done.ok)
        for words in (*said, f"Read it again: uv run scripts/review.py next --row-key {KEY}"):
            self.assertIn(words, done.error)

    def test_a_row_that_changed_since_it_was_read_takes_no_verdict(self) -> None:
        for change in (lambda: self.say("nobody has read this"), lambda: self.say("what the reviewer reads", 2)):
            change()  # its text, then its evidence
            before = self.files()
            for verdict in ("pass", "refuted", "unresolved"):
                self.refused(self.add(verdict, self.read), "has changed since it was read", "nothing was written")
            self.refused(self.add("pass", self.read, by_person=True), "has changed since it was read")
            self.assertFalse(promote_row(self.codec, self.dumps, PACK, faults_of, KEY).ok)
            self.assertEqual(self.files(), before)

    def test_an_unchanged_row_passes_and_is_confirmed(self) -> None:
        self.assertTrue(self.add("pass", self.read).ok)
        self.assertTrue(promote_row(self.codec, self.dumps, PACK, faults_of, KEY).ok)
        self.assertEqual((self.codec.read(self.dumps).get("node", ("x",)) or {})["confidence"], "confirmed")

    def test_a_pass_without_the_hash_is_refused_and_says_what_helps(self) -> None:
        before = self.files()
        for sha in (None, ""):
            self.refused(self.add("pass", sha), "a model passes only what it has read", "--sha256")
        self.assertNotIn(self.read[:12], self.add("pass").error)  # else it would be passed on unread
        self.assertEqual(self.files(), before)

    def test_a_person_and_the_other_verdicts_need_no_hash(self) -> None:
        for verdict, by_person in (("unresolved", False), ("refuted", False), ("pass", True)):
            done = self.add(verdict, by_person=by_person)
            self.assertTrue(done.ok, done.error)

    def test_a_confirmed_row_that_no_review_backs_is_handed_out_when_it_is_named(self) -> None:
        rows = self.codec.read(self.dumps)
        rows.upsert("node", {**(rows.get("node", ("x",)) or {}), "confidence": "confirmed"})
        self.codec.write(self.dumps, rows)
        self.assertIsNone(next_review_item(rows, {KEY}))
        item = next_review_item(rows, {KEY}, also_confirmed=True)
        self.assertEqual(item and item.row_sha256, self.read)
        self.assertTrue(self.add("pass", self.read).ok)
        self.assertIsNone(next_review_item(self.codec.read(self.dumps), {KEY}, also_confirmed=True))

    def test_the_commands_that_next_prints_work_as_they_stand(self) -> None:
        def printed(command: str, script: Any) -> tuple[int, str, str]:
            words = words_of(command.replace("<pass|refuted|unresolved>", "pass").replace("<reason>", "read it"))
            self.assertEqual(words[:2], ["uv", "run"])
            with mock.patch.object(script, "stale_evidence", return_value=[]):  # the document of this row is invented
                return run(script.main, *words[3:])

        asked = ("next", "--kb", str(self.kb), "--row-key", KEY)
        code, out, err = run(review.main, *asked)
        self.assertEqual(code, 0, err)
        shown = json.loads(out)
        self.assertEqual(shown["row_sha256"], self.read)
        self.assertIn(f"--sha256 {self.read}", shown["ways"]["verdict"])
        self.say("nobody has read this")
        code, _, err = printed(shown["ways"]["verdict"], review)
        self.assertEqual((code, "has changed since it was read" in err), (1, True), err)
        ways = json.loads(run(review.main, *asked)[1])["ways"]
        self.assertEqual(printed(ways["verdict"], review)[0], 0)
        code, _, err = printed(ways["after_pass"], promote)
        self.assertEqual(code, 0, err)


if __name__ == "__main__":
    unittest.main()
