"""A new wiki holds no copied text, and one whose files hold the text of its passages stays usable and is told how to take it out."""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.domain import copied_text  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER, KBConfig, local_columns  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from scripts import _wiring, check, init  # noqa: E402
from tests.living_codec import WITH_TEXT, WikiCodec, example_rows, of_the_format_before, said_by_files  # noqa: E402
from tests.test_living_database import invented  # noqa: E402
from tests.test_local_text import NODES, PASSAGES  # noqa: E402
from tests.test_map_kb import run  # noqa: E402


class NewWikiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "a wiki"
        self.assertEqual(self.init()[0], 0)

    def init(self, *more: str) -> tuple[int, str, str]:
        return run(init.main, "--kb", str(self.kb), "--pack", "code-repo", *more)

    @property
    def codec(self) -> str:
        return LocalFS(ROOT).read_kb_config(str(self.kb)).codec

    def with_text(self) -> None:
        """The files say passages with their text, as a wiki of the format before has them."""
        of_the_format_before(self.kb)
        shutil.rmtree(self.kb / "dumps")
        WikiCodec(dump_format=WITH_TEXT).write(str(self.kb / "dumps"), invented(NODES, PASSAGES))

    def test_no_place_names_another_default(self) -> None:
        self.assertEqual(local_columns(DEFAULT_FORMAT, "chunk"), ("text",))
        self.assertEqual({self.codec, KBConfig(pack=("p",)).codec, SqlDumpCodec().dump_format}, {DEFAULT_FORMAT})
        self.assertIn("row_time/*.sql merge=union", (self.kb / "dumps" / ".gitattributes").read_text(encoding="utf-8"))

    def test_a_wiki_that_is_started_over_keeps_its_format(self) -> None:
        self.with_text()
        code, _, err = self.init("--force")
        self.assertEqual((code, self.codec), (0, WITH_TEXT), err)
        self.assertEqual(said_by_files(str(self.kb / "dumps"), WITH_TEXT).rows.table("chunk"), [])

    def said(self) -> list[str]:
        """What the check, and the update with it, says about a move."""
        ctx = _wiring.load_kb_context(str(self.kb), sources="skip")
        return [line for line in run(lambda _: check.print_checks(ctx, [])[1])[1].splitlines() if "migrate.py" in line]

    def test_a_wiki_with_text_in_its_files_is_told_how_to_take_it_out(self) -> None:
        self.with_text()
        line, = self.said()
        self.assertTrue(line.startswith("NOTE "), line)
        self.assertTrue(line.endswith(f"uv run scripts/migrate.py --format --kb {quoted(str(self.kb))}"), line)

    def test_a_new_wiki_is_told_nothing_of_a_move(self) -> None:
        self.assertEqual(self.said(), [])


class ExamplesTest(unittest.TestCase):
    def test_the_examples_hold_no_text_of_their_sources(self) -> None:
        looked_for = 0
        for name in ("shop", "town-library"):
            with self.subTest(name):
                kb = ROOT / "examples" / name / "kb"
                self.assertEqual(LocalFS(ROOT).read_kb_config(str(kb)).codec, DEFAULT_FORMAT)
                said, rows = said_by_files(str(kb / "dumps")).rows, example_rows(name)
                self.assertEqual({c["text"] for c in said.table("chunk")}, {None})
                self.assertEqual(copied_text.look(rows.table, lambda _: False, lambda _: False).copies, [])
                whole = [text for c in rows.table("chunk") if len(text := copied_text.folded(c["text"])) >= copied_text.WHOLE]
                looked_for += len(whole)
                written = [copied_text.folded(value) for t in TABLE_ORDER for row in said.table(t) for value in row.values() if isinstance(value, str)]
                self.assertEqual([text for text in whole if any(text in value for value in written)], [])
        self.assertGreater(looked_for, 5)


if __name__ == "__main__":
    unittest.main()
