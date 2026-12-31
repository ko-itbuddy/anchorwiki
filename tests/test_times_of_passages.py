"""When a passage was put in, when its text changed and when it went: few lines in the files, and no day that nobody knows."""

from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.domain.chunking import chunk_markdown_sections  # noqa: E402
from gungye_wiki.domain.filters import TIMES, Condition, Where  # noqa: E402
from gungye_wiki.domain.model import canonical_json  # noqa: E402
from gungye_wiki.domain.passage_time import keys_of, passage_lines, times_of_passage  # noqa: E402
from tests.living_codec import WikiCodec, read_rows, said_by_files, write_rows  # noqa: E402

START = datetime(2026, 12, 2, 3, 4, 5, tzinfo=timezone.utc)
DAYS = [f"2026-12-0{n}T03:04:05Z" for n in range(2, 8)]  # the clock of the tests goes on by one day with each write


def cut(document: str, text: str) -> list[dict[str, Any]]:
    return [{
        "chunk_id": c.chunk_id, "source": "docs", "locator_json": canonical_json(c.locator), "parent_id": None, "text": c.text,
        "anchor_json": canonical_json({"commit": "c1", "sha256": hashlib.sha256(c.text.encode("utf-8")).hexdigest()}),
    } for c in chunk_markdown_sections("docs", document, text)]


class _Case(unittest.TestCase):
    """The rules alone, with rows and lines in memory."""

    def setUp(self) -> None:
        self.passages: list[dict[str, Any]] = []
        self.held: dict[str, list[dict[str, Any]]] = {}
        self.day = 0

    def put(self, **documents: str) -> None:
        """These are all documents now, one day after the last time."""
        now = [passage for name, text in documents.items() for passage in cut(f"{name}.md", text)]
        self.held = {key: [line] for key, line in passage_lines(self.passages, now, self.held, DAYS[self.day]).items()}
        self.passages = now
        self.day += 1

    def told(self) -> dict[str, tuple[str | None, str | None]]:
        """Text -> its times, by the lines that a question asks for."""
        lines = {key: self.held[key] for key in keys_of(self.passages) if key in self.held}
        return {p["text"]: times_of_passage(p, lines) for p in self.passages}

    def lines(self) -> dict[str, tuple[str | None, str | None]]:
        return {key: (line["created_at"], line["updated_at"]) for key, [line] in self.held.items()}


class TestTimesOfPassages(_Case):
    def test_of_yesterday_and_today(self) -> None:
        self.put(old="# A\n\none\n\ntwo\n")
        self.put(old="# A\n\none\n\ntwo\n", new="# B\n\nthree\n")
        self.assertEqual(self.told(), {"one": (DAYS[0],) * 2, "two": (DAYS[0],) * 2, "three": (DAYS[1],) * 2})
        self.assertEqual(self.lines(), {"passages:docs|old.md": (DAYS[0], None), "passages:docs|new.md": (DAYS[1], None)})

    def test_read_again_it_keeps_its_day_and_no_line_changes(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n")
        before = self.lines()
        self.put(a="# A\n\none\n\ntwo\n")
        self.assertEqual(self.lines(), before)

    def test_a_text_below_another_heading_keeps_its_day(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n")
        self.put(a="# A\n\nnew\n\none\n\n## Other\n\ntwo\n")
        self.assertEqual(self.told(), {"new": (DAYS[1],) * 2, "one": (DAYS[0],) * 2, "two": (DAYS[0],) * 2})
        self.assertEqual(len(self.lines()), 2)  # of the document, and of the new passage

    def test_a_document_with_another_name_keeps_its_days(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n")
        self.put(b="# A\n\none\n\ntwo\n")
        self.assertEqual(self.lines(), {"passages:docs|b.md": (DAYS[0], None)})

    def test_another_text_at_its_place_is_a_change(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n")
        self.put(a="# A\n\none\n\ntwo and more\n")
        self.assertEqual(self.told(), {"one": (DAYS[0],) * 2, "two and more": (DAYS[0], DAYS[1])})
        self.put(a="# A\n\n## Below\n\none\n\ntwo and more\n")
        self.assertEqual(self.told()["two and more"], (DAYS[0], DAYS[1]))

    def test_what_went_has_its_day(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n", b="# B\n\nthree\n\nfour\n")
        two = next(p["chunk_id"] for p in cut("a.md", "# A\n\none\n\ntwo\n") if p["text"] == "two")
        self.put(a="# A\n\none\n", b="# B\n\nthree\n\nfour\n")
        self.put(a="# A\n\none\n")
        self.put(a="# A\n\none\n\nfive\n")
        gone = {key: times for key, times in self.lines().items() if key.startswith("gone:")}
        self.assertEqual(gone, {f"gone:docs|a.md|{two}": (DAYS[0], DAYS[1]), "gone:docs|b.md": (DAYS[0], DAYS[2])})
        self.assertNotIn("passages:docs|b.md", self.lines())


class TestStoredBefore(_Case):
    def setUp(self) -> None:
        super().setUp()
        self.put(a="# A\n\none\n\ntwo\n")
        self.held = {}

    def test_nobody_makes_up_a_day(self) -> None:
        self.assertEqual(self.told(), {"one": (None, None), "two": (None, None)})
        self.put(a="# A\n\none\n\ntwo\n\nthree\n")
        self.assertEqual(self.told(), {"one": (None, None), "two": (None, None), "three": (DAYS[1],) * 2})
        self.put(a="# A\n\none\n\ntwo changed\n\nthree\n", b="# B\n\nfour\n")
        self.assertEqual(self.told(), {"one": (None, None), "two changed": (None, DAYS[2]), "three": (DAYS[1],) * 2, "four": (DAYS[2],) * 2})

    def test_an_unknown_text_in_a_document_with_a_day_stays_unknown(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n", b="# B\n\nfour\n")
        self.put(a="# A\n\none\n", b="# B\n\nfour\n\ntwo\n")
        self.assertEqual(self.told(), {"one": (None, None), "two": (None, None), "four": (DAYS[1],) * 2})


class TestAskedByDay(unittest.TestCase):
    def test_the_day_it_was_put_in_is_not_that_of_the_original(self) -> None:
        put_in = Where(conditions=(Condition(TIMES["created"], ">=", (DAYS[1],)),))
        for changed, entered, found in ((None, DAYS[1], (True, [])), (DAYS[2], DAYS[0], (False, [])), (DAYS[2], None, (False, ["@created"]))):
            self.assertEqual(put_in.by_date(changed, entered), found)
        self.assertEqual(replace(put_in, include_unknown=True).by_date(None, None), (True, ["@created"]))


class _Stored(unittest.TestCase):
    """The same through the store and the files, whose passages have no text."""

    FORMAT = "sqldump-5"

    def setUp(self) -> None:
        kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "kb"
        self.clock = FixedClock(START)
        self.codec = WikiCodec(clock=self.clock)
        init_kb(LocalFS(ROOT), TomlPackLoader(), WikiCodec(), self.clock, kb_dir=str(kb), pack_rel="packs/policy-docs",
                pack_abs=str(ROOT / "packs" / "policy-docs"), codec_name=self.FORMAT)
        self.dumps = kb / "dumps"
        self.day = 0

    def put(self, **documents: str) -> None:
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("source", {"name": "docs", "kind": "doc", "location": "../docs", "main_branch": "main", "settings_json": "{}"})
        rows.set_table("chunk", [passage for name, text in documents.items() for passage in cut(f"{name}.md", text)])
        self.clock.set(START + timedelta(days=self.day))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.day += 1

    def lines(self) -> dict[str, tuple[str | None, str | None]]:
        found = said_by_files(str(self.dumps)).times
        return {key: (line["created_at"], line["updated_at"]) for key, [line] in found.items() if key.split(":")[0] in ("passages", "chunk", "gone")}


class TestThroughTheStore(_Stored):
    def test_a_write_of_few_rows_says_what_all_rows_say(self) -> None:
        alone = _Case()
        alone.setUp()
        for documents in ({"a": "# A\n\none\n\ntwo\n"}, {"a": "# A\n\nnew\n\none\n\n## Other\n\ntwo\n", "b": "# B\n\nthree\n"}):
            self.put(**documents)
            alone.put(**documents)
        self.assertEqual(self.lines(), alone.lines())
        self.assertEqual(len(self.lines()), 3)

    def test_a_passage_beside_unknown_ones_gives_them_no_day(self) -> None:
        self.put(a="# A\n\none\n\ntwo\n")
        path = self.dumps / "row_time.sql"
        kept = [line for line in path.read_text(encoding="utf-8").splitlines(keepends=True) if "passages:" not in line]
        path.write_text("".join(kept), encoding="utf-8", newline="\n")
        self.put(a="# A\n\none\n\ntwo\n\nthree\n")
        [(key, times)] = self.lines().items()
        self.assertEqual((key.split(":")[0], times), ("chunk", (DAYS[1],) * 2))


class TestOlderFormat(_Stored):
    FORMAT = "sqldump-4"

    def test_a_write_does_not_come_to_the_lines_of_passages(self) -> None:
        """So no byte of these files is another one because of them."""
        with mock.patch("gungye_wiki.domain.row_time.passage_lines", side_effect=AssertionError("asked for in sqldump-4")):
            self.put(a="# A\n\none\n")
        self.assertEqual(self.lines(), {})


if __name__ == "__main__":
    unittest.main()
