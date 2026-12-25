"""Passages are found by the day they were put into the wiki, and an answer tells that day from the one of their original."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.clock import FixedClock  # noqa: E402
from scripts import add_source, answer, build, fetch, ingest, init, query  # noqa: E402
from test_peers import run  # noqa: E402

TODAY = datetime.now().astimezone().replace(hour=12, minute=0, second=0, microsecond=0)
YESTERDAY = TODAY - timedelta(days=1)


class PutInTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, HOME=str(top), KAG_CONFIG_DIR=str(top / "c"), KAG_CACHE_DIR=str(top / "k")))
        cls.now = FixedClock(YESTERDAY)
        cls.enterClassContext(mock.patch("scripts._wiring.SystemClock", lambda: cls.now))
        cls.docs, cls.kb = top / "docs", top / "kb"
        cls.docs.mkdir()
        cls.git("init", "-q", "-b", "main")
        cls.write("old", "The parcel desk opens early.")
        cls.do(init, "--pack", str(ROOT / "packs/policy-docs"))
        settings = cls.kb / "kb.toml"
        settings.write_text(settings.read_text(encoding="utf-8").replace("sqldump-4", "sqldump-5"), encoding="utf-8")
        cls.do(add_source, "handbook", str(cls.docs), "--kind", "doc")
        cls.read_all()
        cls.now.set(TODAY)
        cls.write("new", "A parcel locker holds a week.")
        cls.read_all()

    @classmethod
    def git(cls, *args: str) -> None:
        """Every commit is of 2020: the day of the original is another one than that of the wiki."""
        stamp = {"GIT_AUTHOR_DATE": "2020-03-02T12:00:00+00:00", "GIT_COMMITTER_DATE": "2020-03-02T12:00:00+00:00"}
        subprocess.run(["git", "-C", str(cls.docs), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args],
                       check=True, capture_output=True, env={**os.environ, **stamp})

    @classmethod
    def write(cls, name: str, text: str) -> None:
        (cls.docs / f"{name}.md").write_text(f"# {name}\n\n## Part\n\n{text}\n", encoding="utf-8")
        cls.git("add", ".")
        cls.git("commit", "-qm", name)

    @classmethod
    def do(cls, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args, "--kb", str(cls.kb))
        if code:
            raise AssertionError((command.__name__, code, out))
        return out

    @classmethod
    def read_all(cls) -> None:
        for command in (fetch, ingest, build):
            cls.do(command)

    def test_today_finds_what_was_put_in_today(self) -> None:
        for command in (query, answer):
            with self.subTest(command.__name__):
                out = self.do(command, "parcel", "--created-since", "today")
                self.assertIn("A parcel locker holds a week.", out)
                self.assertNotIn("The parcel desk opens early.", out)

    def test_until_yesterday_finds_the_other_one(self) -> None:
        out = self.do(query, "parcel", "--created-until", "yesterday")
        self.assertIn("The parcel desk opens early.", out)
        self.assertNotIn("A parcel locker holds a week.", out)

    def test_an_answer_shows_both_days(self) -> None:
        for command, put_in in ((query, f"in this KB: since {TODAY.date()}"), (answer, f"위키에 {TODAY.date()} 기록")):
            with self.subTest(command.__name__):
                [line] = [x for x in self.do(command, "parcel locker week").splitlines() if "A parcel locker holds a week." in x and "new.md" in x]
                self.assertIn("2020-03-02", line)
                self.assertIn(put_in, line)

    def test_the_parts_of_a_reading_heed_the_day_too(self) -> None:
        out = self.do(answer, "--created-since", "today", "--in-parts", "--every-passage", "--format", "json")
        self.assertIn('"passages": 1,', out)


if __name__ == "__main__":
    unittest.main()
