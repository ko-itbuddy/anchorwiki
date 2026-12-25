"""A rule, a table's separator or bare punctuation is no piece of text, and leaving it out moves no citation."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from hosted import accept_places  # noqa: E402
from kagkit.application import cut_files, ingest_uc  # noqa: E402
from kagkit.domain.chunking import chunk_markdown_sections, says_something  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, Rows  # noqa: E402
from kagkit.domain.pack_schema import ChunkerRule  # noqa: E402
from scripts import answer, build, check, fetch, ingest, init, promote, query, record, review  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from tests.hashes import read_of  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402

BARE = ("---", "***", "___", "- - -", "|---|:--:|", "...", "—", "```", "> \n>", "• • •")
GUIDE = "# Crawler\n\n---\n\nThe crawler reads one page.\n\n***\n\n## Speed\n\n|---|---|\n\nThe crawler needs one minute.\n\n---\n"


class EmptyPiecesTest(unittest.TestCase):
    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.kb, self.docs = home / "kb", home / "docs"
        self.docs.mkdir()
        (self.docs / "crawler.md").write_text(GUIDE, encoding="utf-8")
        accept_places(self, self.kb, self.docs)
        self.run_ok(init, "--pack", "packs/code-repo")
        source = {"name": "docs", "kind": "doc", "location": str(self.docs), "main_branch": None, "settings_json": "{}"}
        self.run_ok(record, "source", "--json", json.dumps(source))
        self.run_ok(fetch)

    def run_ok(self, command, *args: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = command.main([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, (command.__name__, args, out.getvalue(), err.getvalue()))
        return out.getvalue()

    def check_kb(self) -> None:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            check.main(["--kb", str(self.kb)])
        failed = [line for line in out.getvalue().splitlines() if line.startswith("FAIL")]
        self.assertEqual([line for line in failed if "C10_" not in line], [])  # C10 waits for the first isA relation of a new KB

    def ingest_as_before(self) -> None:
        with mock.patch.object(cut_files, "says_something", lambda text: True):
            self.run_ok(ingest)

    def rows(self) -> Rows:
        return WikiCodec().read(str(self.kb / "dumps"))

    def cite(self, name: str, section: str, paragraph: int) -> None:
        text = next(c.text for c in chunk_markdown_sections("docs", "crawler.md", GUIDE)
                    if (c.locator["section"], c.locator["paragraph"]) == (section, paragraph))
        row = {"id": f"rule.{name}", "type": "policy_rule", "label": name, "summary": f"about {name}", "origin": "agent",
               "attrs_json": json.dumps({"doc_id": "crawler.md", "section": section}), "confidence": "heuristic"}
        place = {"source": "docs", "kind": "doc", "locator_json": json.dumps({"doc_id": "crawler.md", "section": section, "paragraph": paragraph}),
                 "anchor_json": json.dumps({"sha256": cut_files.sha256_text(text)})}
        self.run_ok(record, "node", "--json", json.dumps(row), "--evidence", json.dumps(place))
        for _ in range(3):
            self.run_ok(review, "add", "--row-key", f"node:rule.{name}", *read_of(self.kb, f"node:rule.{name}"), "--verdict", "pass", "--reason", "it says so")
        self.run_ok(promote, f"node:rule.{name}")

    def test_what_says_something(self) -> None:
        for text in BARE:
            self.assertFalse(says_something(text), text)
        for text in ("a", "7", "가", "| a |\n|---|", "--- 끝", "é"):
            self.assertTrue(says_something(text), text)

    def test_no_such_piece_is_stored_and_the_others_keep_their_numbers(self) -> None:
        self.run_ok(ingest)
        found = [(json.loads(c["locator_json"]), c["text"]) for c in self.rows().table("chunk")]
        self.assertEqual(sorted((at["section"], at["paragraph"], text) for at, text in found), [
            ("Crawler", 2, "The crawler reads one page."), ("Crawler > Speed", 2, "The crawler needs one minute."),
        ])

    def test_every_way_to_split_a_file_leaves_them_out(self) -> None:
        ctx = load_kb_context(str(self.kb))
        (self.docs / "crawler.md").write_text("[[page 1]]\n---\n\nLamps are bright.\n\n***\n", encoding="utf-8")
        (self.kb / "snapshots").mkdir(exist_ok=True)
        (self.kb / "snapshots" / "page.txt").write_text("---\n\nLamps are bright.\n", encoding="utf-8")

        def pieces(kind: str, strategy: str) -> list[str]:
            pack = replace(ctx.pack, chunkers=(ChunkerRule("one", kind, ("*.md",), strategy),))
            source = {"name": "docs", "kind": kind, "location": str(self.docs), "main_branch": None, "settings_json": "{}"}
            rows, done = ingest_uc.chunk_rows(
                ctx.fs, pack, make_vcs_by_kind(), make_evidence_adapters(self.kb), Rows({**{t: [] for t in TABLE_ORDER}, "source": [source]}), kb_dir=str(self.kb), go_on=True,
            )
            self.assertEqual(done.errors, [])
            return [c["text"] for c in rows.table("chunk")]

        for kind, strategy in (("doc", "paper_paragraphs"), ("doc", "web_sections"), ("web", "web_sections")):
            with self.subTest(kind=kind, strategy=strategy):
                self.assertEqual([t for t in pieces(kind, strategy) if t != "[[page 1]]\n---"], ["Lamps are bright."])
        (self.docs / "crawler.md").write_text("()\n{}\n", encoding="utf-8")
        self.assertEqual(pieces("doc", "code_symbols"), [])

    def test_an_older_kb_keeps_its_citations_and_reviews(self) -> None:
        self.ingest_as_before()
        self.cite("reading", "Crawler", 2)
        self.cite("minute", "Crawler > Speed", 2)
        self.cite("ruler", "Crawler", 1)  # someone cited the rule itself: it is still there to be read
        before = self.rows()
        self.assertEqual(sum(not says_something(c["text"]) for c in before.table("chunk")), 4)
        self.run_ok(build)
        self.check_kb()
        self.run_ok(ingest)
        after = self.rows()
        self.assertEqual([c["text"] for c in after.table("chunk") if not says_something(c["text"])], [])
        for table in ("node", "evidence", "review"):
            self.assertEqual(after.table(table), before.table(table), table)
        kept = {c["chunk_id"]: c for c in before.table("chunk") if says_something(c["text"])}
        self.assertEqual({c["chunk_id"]: c for c in after.table("chunk")}, kept)
        self.run_ok(build)
        self.check_kb()
        shown = self.run_ok(query, "about reading minute ruler")
        self.assertNotIn("NOTICE", shown)
        for name in ("reading", "minute", "ruler"):
            self.assertRegex(shown, rf"\[confirmed[^\]]*\] rule\.{name} ")

    def test_an_older_kb_shows_none_before_it_is_ingested_again(self) -> None:
        self.ingest_as_before()
        for command in (query, answer):
            shown = self.run_ok(command, "crawler")
            self.assertIn("The crawler reads one page.", shown)
            self.assertNotRegex(shown, r"(?m)(^|[\s`|>])(---|\*\*\*|\|---\|---\|)\s*$", command.__name__)


if __name__ == "__main__":
    unittest.main()
