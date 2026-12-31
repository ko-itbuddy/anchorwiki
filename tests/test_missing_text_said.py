"""The sentence on passages whose text is not on this computer."""

from __future__ import annotations

import sys
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gungye_wiki.adapters  # noqa: E402,F401 - gives the reader of Markdown
import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.application.missing_text_uc import missing_in  # noqa: E402
from gungye_wiki.domain.answer_schema import build_answer_packet, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.not_seen import FOLDER_AWAY, MissingTexts, WithoutText  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from gungye_wiki.ports.rows import Tried  # noqa: E402
from tests.test_missing_text import piece  # noqa: E402


def answer(chunk: dict[str, Any], missing: MissingTexts = MissingTexts()) -> tuple[dict[str, Any], str]:
    packet = build_answer_packet(
        question="q", kb="kb", bundle={"s1": {"kind": "chunks", "items": [chunk]}}, ev_by_key={}, adapter_by_kind={"doc": "doc"},
        source_kind_by_name={"docs": "doc"})
    packet = replace(packet, missing_text=missing)
    return packet.to_dict(), render_answer_markdown(packet)


class SaidTest(unittest.TestCase):
    MISSING = MissingTexts((WithoutText("code", 3), WithoutText("docs", 6, FOLDER_AWAY)))

    def test_the_sentence_says_how_many_of_what_why_and_one_command(self) -> None:
        self.assertEqual(self.MISSING.sentence("my kb"), (
            "answers may miss something: 9 passage(s) have no text on this computer, so nothing here searches or checks what they say: "
            f"code 3, docs 6 (its folder is not on this computer). Read the originals again: uv run scripts/ingest.py --kb {quoted('my kb')}"))
        self.assertEqual(self.MISSING.in_korean("kb"), (
            "**빠진 것이 있을 수 있습니다: 이 컴퓨터에 원문이 없는 구절 9개는 찾지 못했습니다 (9 passages have no text here and were not searched).** "
            "`code` 3개, `docs` 6개 (소스의 폴더가 이 컴퓨터에 없음). 원본 다시 읽기: `uv run scripts/ingest.py --kb kb`"))

    def test_many_sources_are_counted_and_json_names_each(self) -> None:
        many = MissingTexts(tuple(WithoutText(f"s{n}", 1) for n in range(8)))
        self.assertIn("s4 1, 3 more source(s)", many.sentence("kb"))
        self.assertIn("그 밖의 소스 3개", many.in_korean("kb"))
        self.assertEqual(len(many.to_dict()["sources"]), 8)

    def test_a_name_from_the_wiki_ends_no_line_and_no_command(self) -> None:
        odd = MissingTexts((WithoutText("a`b\nFAIL x", 1, "why\nFAIL y"),))
        for said in (odd.sentence("k'; touch PWNED; '"), odd.in_korean("k`touch PWNED`")):
            self.assertEqual(len(said.splitlines()), 1)
        self.assertNotIn("PWNED", odd.in_korean("k`touch PWNED`"))

    def test_the_answer_says_it_before_all_else_and_only_then(self) -> None:
        said, text = answer(piece("a", "words"), self.MISSING)
        self.assertEqual(text.split("\n")[2], f"> {self.MISSING.in_korean('kb')}")
        self.assertEqual(said.pop("missing_text"), self.MISSING.to_dict())
        self.assertEqual((said, text.replace(f"> {self.MISSING.in_korean('kb')}\n\n", "")), answer(piece("a", "words")))

    def test_only_the_missing_ones_are_asked_for(self) -> None:
        class Look:  # any other question would be an error
            def missing_texts(self) -> list[dict[str, Any]]:
                return [piece("a", None), piece("b", None), {**piece("c", None), "source": "code"}]

            def texts_tried(self) -> list[Tried]:
                return [Tried("docs", "x", FOLDER_AWAY, 2)]

        look: Any = Look()
        self.assertEqual(missing_in(look), MissingTexts((WithoutText("code", 1), WithoutText("docs", 2, FOLDER_AWAY))))
        self.assertEqual(missing_in(look, ("code",)), MissingTexts((WithoutText("code", 1),)))
        whole: Any = SimpleNamespace(missing_texts=lambda: [])
        self.assertFalse(missing_in(whole))


if __name__ == "__main__":
    unittest.main()
