"""docs/guide/one-wiki-or-many.md: its commands run in their order, in both languages, with two invented repositories."""

from __future__ import annotations

import importlib
import json
import os
import shlex
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from scripts import add_source, delete, init, peers, record, review, update
from scripts._wiring import load_kb_context
from tests.living_codec import read_rows
from tests.test_guides_run import GUIDES, commands
from tests.test_peers import PeersCase, run

PAGE = "one-wiki-or-many.md"
QUESTIONS = ("late_fee", "late fee amount", "who pays a late fee")
EACH, ALL, MOVE = range(3)  # the blocks of the page


class TheTwoPages(unittest.TestCase):
    def test_both_languages_have_the_same_commands(self) -> None:
        """So the runs below are made with the Korean page alone."""
        self.assertEqual(commands(GUIDES["en"] / PAGE), commands(GUIDES["ko"] / PAGE))
        self.assertEqual(len(commands(GUIDES["ko"] / PAGE)), 3)


class OneWikiOrMany(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {
            "GIT_AUTHOR_NAME": "Kim", "GIT_AUTHOR_EMAIL": "kim@example.org", "GIT_COMMITTER_NAME": "Kim", "GIT_COMMITTER_EMAIL": "kim@example.org"}))
        for name, file in (("shop", "returns.py"), ("billing", "fees.py")):
            repository = self.tmp / "work" / name
            (repository / "app").mkdir(parents=True)
            (repository / "app" / file).write_text(f'def late_fee(days):\n    """The late fee of {name}."""\n    return days\n', encoding="utf-8")
            for words in (("init", "-q", "-b", "main"), ("add", "-A"), ("commit", "-qm", "start")):
                subprocess.run(["git", "-C", str(repository), *words], check=True, capture_output=True)

    def ok(self, script, *args: str) -> str:  # noqa: ANN001
        code, said = run(script, *args)
        self.assertEqual(code, 0, f"{args}\n{said}")
        return said

    def one(self, line: str) -> str:
        """One line of the page, with the home folder of its reader in the folder of this test."""
        words = shlex.split(line.replace("$HOME", self.tmp.as_posix()))
        for option, value in zip(words, words[1:]):
            if option in ("--kb", "--to") and {"/", "."} & set(value):
                self.assertTrue(Path(value).resolve().is_relative_to(self.tmp), f"not in the folder of this test: {line}")
        if words[:2] != ["uv", "run"]:
            done = subprocess.run(words, capture_output=True, text=True, encoding="utf-8", cwd=self.tmp)
            self.assertEqual(done.returncode, 0, f"{line}\n{done.stdout}{done.stderr}")
            return done.stdout
        return self.ok(importlib.import_module(f"scripts.{Path(words[2]).stem}"), *words[3:])

    def block(self, folder: Path, number: int) -> str:
        return "".join(self.one(line) for line in commands(folder / PAGE)[number])

    def answers(self, kb: str) -> list[list[str]]:
        query = importlib.import_module("scripts.query")
        # Two lines say how the code was read, not what is answered: the age of the clone, and its branch when the wiki lies outside it.
        return [[line for line in self.ok(query, asked, "--kb", kb).splitlines() if not line.startswith(("read: ", "code read from "))]
                for asked in QUESTIONS]

    def a_wiki_beside(self) -> None:
        """The billing wiki of one user, with a reviewed decision and a deleted row."""
        kb = self.tmp / "gungye-wiki" / "billing"
        subprocess.run(["git", "init", "-q", "-b", "main", str(kb)], check=True, capture_output=True)
        self.ok(init, "--pack", "code-repo", "--name", "billing", "--visibility", "private", "--kb", str(kb))
        repository = self.tmp / "work" / "billing"
        (repository / "fees.md").write_text("# Fees\n\nThe member pays the late fee.\n", encoding="utf-8")
        for words in (("add", "fees.md"), ("commit", "-qm", "fees")):
            subprocess.run(["git", "-C", str(repository), *words], check=True, capture_output=True)
        for name, kind in (("billing", "code"), ("said", "doc")):
            self.ok(add_source, name, repository.as_posix(), "--kind", kind, "--kb", str(kb))
        self.ok(peers, "add", str(kb))
        self.ok(update, "--kb", str(kb))
        for name in ("late fee amount", "old late fee"):
            row = {"id": f"decision.{name.replace(' ', '-')}", "type": "decision", "label": name, "summary": "who pays it", "origin": "agent",
                   "confidence": "heuristic", "attrs_json": '{"state": "open", "question": "q", "owner": "lead", "default": "none"}'}
            self.ok(record, "node", "--json", json.dumps(row), "--evidence", "said:fees.md:Fees", "--kb", str(kb))
        self.ok(review, "add", "--row-key", "node:decision.late-fee-amount", "--verdict", "unresolved", "--reason", "seen", "--kb", str(kb))
        self.ok(delete, "node:decision.old-late-fee", "--reason", "replaced", "--apply", "--kb", str(kb))
        self.ok(update, "--kb", str(kb))  # the source of the two decisions is fetched as well

    def test_one_in_each_project_answers(self) -> None:
        said = self.block(GUIDES["ko"], EACH)
        self.assertIn("app/returns.py", said)
        self.assertNotIn("app/fees.py", said)

    def test_one_for_all_answers_from_both(self) -> None:
        said = self.block(GUIDES["ko"], ALL)
        self.assertIn("app/returns.py", said)
        self.assertIn("app/fees.py", said)

    def test_a_wiki_moved_into_its_repository_gives_the_same_answers(self) -> None:
        self.a_wiki_beside()
        before = self.answers("billing")
        self.assertIn("decision.late-fee-amount", "\n".join(sum(before, [])))
        self.block(GUIDES["ko"], MOVE)
        self.assertEqual(self.answers("billing"), before)
        new = self.tmp / "work" / "billing" / "kb"
        ctx = load_kb_context(str(new), sources="skip")
        self.assertEqual([str(s["location"]) for s in read_rows(ctx.codec, str(ctx.dump_dir)).table("source")], ["..", ".."])
        self.assertEqual(len(read_rows(ctx.codec, str(ctx.dump_dir)).table("review")), 1)
