"""What reads a passage whose text is not on this computer: nothing takes the missing text for a word or for an empty one."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import gungye_wiki.adapters  # noqa: E402,F401 - gives the reader of Markdown
import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.application.check_uc import stored_personal  # noqa: E402
from gungye_wiki.application.cut_files import StoredPieces  # noqa: E402
from gungye_wiki.application.stated_links_uc import stated_links  # noqa: E402
from gungye_wiki.domain.answer_schema import build_answer_packet, passages_in_answer, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.passages import one_for_each_heading  # noqa: E402
from gungye_wiki.domain.personal_data import Settings  # noqa: E402
from gungye_wiki.domain.pieces import cut_elsewhere, new_personal_data, number_repeats, texts_gone  # noqa: E402
from gungye_wiki.domain.screen_facts import _texts_of_screens  # noqa: E402

POINTER = "version https://git-lfs.github.com/spec/v1\noid sha256:1\nsize 3"
MAIL = "write to jane.miller@bakery-example.org"


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def piece(chunk_id: str, text: str | None, *, of: str = "", **locator: Any) -> dict[str, Any]:
    """`of`: the text whose hash the anchor holds, where the row does not have it."""
    return {
        "chunk_id": chunk_id, "source": "docs", "locator_json": json.dumps({"doc_id": "a.md", "section": "A", "paragraph": 1, **locator}),
        "anchor_json": json.dumps({"sha256": sha(text or of)}), "parent_id": None, "text": text}


def answer(chunk: dict[str, Any]) -> tuple[dict[str, Any], str]:
    packet = build_answer_packet(
        question="q", kb="kb", bundle={"s1": {"kind": "chunks", "items": [chunk]}}, ev_by_key={}, adapter_by_kind={"doc": "doc"},
        source_kind_by_name={"docs": "doc"})
    return packet.to_dict(), render_answer_markdown(packet)


class PassagesOfAnAnswerTest(unittest.TestCase):
    def test_those_that_are_read_about_are_those_that_the_answer_shows(self) -> None:
        row = {"id": "n1", "type": "rule", "label": "n1"}
        first, second = piece("a", "one"), piece("b", "two", paragraph=2)
        chunks, nodes = {"kind": "chunks", "items": [first, second]}, {"kind": "nodes", "items": [row]}
        beside = {"kind": "chunks", "items": [{**first, "beside": True}, second]}
        for name, bundle, shown in (
            ("passages alone", {"s1": chunks}, ["a", "b"]), ("behind rows", {"s1": nodes, "s2": chunks}, []),
            ("beside rows", {"s1": nodes, "s2": beside}, ["a"]), ("before rows", {"s1": chunks, "s2": nodes}, ["a", "b"]),
        ):
            with self.subTest(name):
                packet = build_answer_packet(question="q", kb="kb", bundle=bundle, ev_by_key={}, adapter_by_kind={"doc": "doc"}, source_kind_by_name={"docs": "doc"})
                self.assertEqual([p["chunk_id"] for p in passages_in_answer(bundle)], shown)
                self.assertEqual(sorted(f.id for f in packet.facts if f.node_type == "chunk"), shown)


class ReadersTest(unittest.TestCase):
    def test_personal_data_is_looked_for_in_the_texts_that_are_here(self) -> None:
        settings = Settings()
        found = stored_personal([piece("a", MAIL)], settings)
        self.assertEqual(len(found), 1)
        self.assertEqual(stored_personal([piece("a", MAIL), piece("b", None)], settings), found)

    def test_a_missing_text_is_no_proof_that_a_value_was_accepted(self) -> None:
        self.assertEqual(new_personal_data(Settings(), "docs", "a.md", MAIL, [piece("a", MAIL)]), [])
        self.assertEqual(len(new_personal_data(Settings(), "docs", "a.md", MAIL, [piece("a", None)])), 1)

    def test_no_link_moves_to_the_word_none(self) -> None:
        new = [piece("n", "x = None", line=1, line_end=1)]
        self.assertEqual(cut_elsewhere([piece("o", None)], new, "x = None\n"), {})

    def test_an_id_is_never_made_from_a_missing_text(self) -> None:
        whole, lacking = [piece("a", "same"), piece("a", "same")], [piece("a", None), piece("a", "same")]
        for pieces in (whole, lacking):
            number_repeats(pieces)
        self.assertEqual([p["chunk_id"] for p in whole], [p["chunk_id"] for p in lacking])

    def test_a_text_that_is_not_here_is_gone_only_with_its_piece_and_its_hash(self) -> None:
        self.assertEqual(texts_gone([piece("a", None, of="x")], [piece("a", "x")]), 0)
        self.assertEqual(texts_gone([piece("a", None, of="x")], [piece("b", "x")]), 0)
        self.assertEqual(texts_gone([piece("a", None, of="x"), piece("c", "y")], [piece("b", "z")]), 2)
        self.assertEqual(texts_gone([piece("a", "x"), piece("b", "x")], [piece("b", "x")]), 0)

    def test_a_pointer_takes_no_text_away_that_only_others_have(self) -> None:
        def had(stored: dict[str, Any]) -> bool:
            rows = Rows.empty()
            rows.set_table("chunk", [stored])
            return StoredPieces(rows, Settings(), ()).had_text("docs", "doc_id", "a.md", POINTER + "\n")

        self.assertEqual([had(piece("a", "real")), had(piece("a", POINTER))], [True, False])
        self.assertEqual([had(piece("a", None, of="real")), had(piece("a", None, of=POINTER))], [True, False])

    def test_no_link_is_said_of_a_heading_that_is_read_in_part(self) -> None:
        cited = {"row_key": "node:n", "seq": 1, **piece("e", None)}
        named = piece("a", "Source: https://example.org/a", paragraph=1)
        self.assertEqual(len(stated_links([cited], [named], {})), 1)
        self.assertEqual(stated_links([cited], [named, piece("b", None, paragraph=2)], {}), {})

    def test_a_screen_shows_no_text_that_is_not_here(self) -> None:
        rows = Rows.empty()
        rows.set_table("chunk", [piece("a", None)])
        rows.set_table("chunk_node", [{"chunk_id": "a", "node_id": "view.a", "origin": "extract", "confidence": "heuristic"}])
        self.assertEqual(_texts_of_screens(rows, {"view.a": {}}), {"view.a": set()})

    def test_a_heading_without_text_can_be_chosen(self) -> None:
        kept, _ = one_for_each_heading([{**piece("a", None), "by_title": True}, {**piece("b", "words"), "by_title": True}])
        self.assertEqual([hit["chunk_id"] for hit in kept], ["b"])

    def test_a_passage_without_text_is_no_empty_excerpt(self) -> None:
        said, text = answer(piece("a", None))
        fact = said["facts"][0]
        self.assertEqual((fact["summary"], fact["evidence"][0]["read_error"]), ("its text is not on this computer",) * 2)
        self.assertEqual(text.count("its text is not on this computer"), 2)
        self.assertNotIn("None", text)


if __name__ == "__main__":
    unittest.main()
