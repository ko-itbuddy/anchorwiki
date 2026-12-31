"""Passages of documents are found by the date of their original, with or without words to search for."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, answer, build, fetch, ingest, init  # noqa: E402
from gungye_wiki.domain.asked_dates import days_of  # noqa: E402
from test_peers import run  # noqa: E402

YEAR = ["--since", "2021-01-01", "--until", "2021-12-31"]
EVERY = ["--in-parts", "--every-passage"]


class DateWordsTest(unittest.TestCase):
    def test_korean_words_name_the_same_days_as_the_english_ones(self) -> None:
        today = date(2026, 3, 4)
        for korean, english in (
            ("오늘", "today"), ("어제", "yesterday"), ("이번주", "this-week"), ("이번 주", "this-week"), ("지난주", "last-week"),
            ("지난 주", "last-week"), ("이번달", "this-month"), ("지난달", "last-month"), ("올해", "this-year"), ("작년", "last-year"),
        ):
            with self.subTest(korean):
                self.assertEqual(days_of(korean, today), days_of(english, today))
                self.assertIsNotNone(days_of(korean, today))


class PassageDatesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        docs = top / "docs"
        docs.mkdir()

        def git(*args: str, day: str = "") -> None:
            stamp = {"GIT_AUTHOR_DATE": f"{day}T12:00:00+00:00", "GIT_COMMITTER_DATE": f"{day}T12:00:00+00:00"} if day else {}
            subprocess.run(["git", "-C", str(docs), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args],
                           check=True, capture_output=True, env={**os.environ, **stamp})

        git("init", "-q", "-b", "main")
        for name, day, text in (("old", "2020-03-02", "The parcel desk opens early."), ("new", "2021-05-04", "A parcel locker holds a week.")):
            (docs / f"{name}.md").write_text(f"# {name}\n\n## Part\n\n{text}\n", encoding="utf-8")
            git("add", f"{name}.md")
            git("commit", "-qm", name, day=day)
        loose = top / "loose"  # no git keeps this folder, so nothing says when its text was written
        loose.mkdir()
        (loose / "loose.md").write_text("# loose\n\n## Part\n\nA parcel note that nobody committed.\n", encoding="utf-8")
        cls.kb = str(top / "kb")
        for command, *args in ((init, "--pack", str(ROOT / "packs/policy-docs")), (add_source, "handbook", str(docs), "--kind", "doc"),
                               (add_source, "loose", str(loose), "--kind", "doc"),
                               (fetch,), (ingest,), (build,)):
            code, out = run(command, *args, "--kb", cls.kb)[:2]
            if code:
                raise AssertionError((command.__name__, code, out))

    def ask(self, *args: str, code: int = 0) -> str:
        got, out = run(answer, *args, "--kb", self.kb)
        self.assertEqual(got, code, out)
        return out

    def begun(self, *args: str) -> tuple[dict, str]:
        """What a reading says of itself, and the text of all its parts."""
        out = self.ask(*args, *EVERY, "--format", "json")
        found = json.loads(out[out.index("{"):])["reading"]
        text = "".join(self.ask(*args, *EVERY, "--of", found["id"], "--part", str(n)) for n in range(1, found["parts"] + 1))
        return found, text

    def test_since_and_until_choose_passages_by_the_date_of_their_original(self) -> None:
        out = self.ask("parcel", *YEAR)
        self.assertIn("new.md", out)
        self.assertNotIn("old.md", out)

    def test_documents_of_a_time_are_listed_without_words_to_search_for(self) -> None:
        _, text = self.begun(*YEAR)
        self.assertIn("A parcel locker holds a week.", text)
        self.assertNotIn("The parcel desk opens early.", text)
        self.assertNotIn("nobody committed", text)
        self.assertIn("so every text helps", text)

    def test_a_passage_without_a_date_is_counted_and_shown_when_asked_for(self) -> None:
        found, _ = self.begun(*YEAR)
        self.assertEqual(found["undated_left_out"], 1, found)
        _, text = self.begun(*YEAR, "--include-unknown")
        self.assertIn("nobody committed", text)

    def test_a_reading_without_words_still_needs_a_filter(self) -> None:
        self.assertIn("needs a question", self.ask(*EVERY, code=2))

    def test_a_plain_list_by_date_says_how_to_see_the_documents(self) -> None:
        self.assertIn("--in-parts --every-passage", self.ask(*YEAR))


if __name__ == "__main__":
    unittest.main()
