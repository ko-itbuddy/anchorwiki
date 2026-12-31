"""Which stored pieces stay and which go, decided without files or a knowledge base."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.domain.pack_schema import ChunkerRule  # noqa: E402
from gungye_wiki.domain.pieces import cut_elsewhere, links_now, not_replaced, number_repeats, of_unread, rule_of, same_cut, types_no_rule_takes  # noqa: E402
from gungye_wiki.ports.protocols import CodeEvidence  # noqa: E402


def piece(source: str, chunk_id: str, text: str = "text", **place: object) -> dict[str, Any]:
    return {"source": source, "chunk_id": chunk_id, "text": text, "locator_json": json.dumps(place)}


class StoredPiecesTest(unittest.TestCase):
    def test_the_pieces_of_a_file_or_folder_that_cannot_be_read_stay(self) -> None:
        stored = [piece("d", n, doc_id=n) for n in ("a.md", "b.md", "shut/c.md", "shutter.md")] + [piece("other", "x", doc_id="a.md")]
        kept = of_unread(stored, [], [("d", "a.md"), ("d", "shut/")], {"d": "doc_id"})
        self.assertEqual([c["chunk_id"] for c in kept], ["a.md", "shut/c.md"])
        self.assertIsNot(kept[0], stored[0])

    def test_where_pieces_name_no_file_all_stay_but_the_replaced(self) -> None:
        stored = [piece("law", "old 1", act="A", article="1"), piece("law", "old 2", act="A", article="2")]
        new = [piece("law", "new 1", act="A", article="1")]
        self.assertEqual([c["chunk_id"] for c in of_unread(stored, new, [("law", "b.md")], {"law": ""})], ["old 2"])
        self.assertEqual([c["chunk_id"] for c in not_replaced(stored, new)], ["old 2"])

    def test_repeats_get_ids_of_their_own_in_place(self) -> None:
        pieces = [piece("d", "same"), piece("d", "same"), piece("d", "one")]
        number_repeats(pieces)
        self.assertEqual([pieces[0]["chunk_id"], pieces[2]["chunk_id"]], ["same", "one"])
        self.assertEqual(len({c["chunk_id"] for c in pieces}), 3)

    def test_the_order_of_pieces_and_of_keys_is_no_change(self) -> None:
        one, two = piece("d", "1", a=1, b=2), piece("d", "2")
        self.assertTrue(same_cut([one, two], [two, {**one, "locator_json": '{"b": 2, "a": 1}'}]))
        self.assertFalse(same_cut([one, two], [one]))

    def test_a_link_follows_its_text_into_the_new_piece_once(self) -> None:
        new = [piece("c", "both", "a\nb\nc", line=1, line_end=3)]
        moved = cut_elsewhere([piece("c", "first", "a"), piece("c", "last", "c"), piece("c", "gone", "z")], new, "a\r\nb\r\nc")
        self.assertEqual(moved, {"first": new[0], "last": new[0]})
        links = [{"chunk_id": old, "node_id": "n"} for old in ("first", "last", "gone")]
        self.assertEqual(links_now(links, {"both"}, moved), [{"chunk_id": "both", "node_id": "n"}])

    def test_the_first_rule_that_takes_a_file_counts(self) -> None:
        rules = [ChunkerRule("one", "doc", ("*.txt",), "a"), ChunkerRule("two", "doc", ("*.txt", "*.md"), "b")]
        self.assertEqual([rule and rule.name for rule in (rule_of("x.txt", rules), rule_of("x.md", rules), rule_of("x.py", rules))], ["one", "two", None])

    def test_only_the_adapter_for_code_says_where_definitions_begin(self) -> None:
        self.assertIsInstance(CodeEvidenceAdapter(), CodeEvidence)
        self.assertNotIsInstance(DocEvidenceAdapter(), CodeEvidence)


class TypesNotReadTest(unittest.TestCase):
    def test_the_files_that_no_rule_takes_are_counted_by_their_ending(self) -> None:
        paths = ["a.py", "b.yaml", "c/d.YAML", "e.json", "Makefile", ".env", "docs/x.md"]
        self.assertEqual(types_no_rule_takes(paths, ["*.py", "docs/*.md"]), ".yaml 2, no ending 2, .json 1")
        self.assertEqual(types_no_rule_takes(paths, ["*.py", "docs/*.md"], shown=1), ".yaml 2, 2 more endings 3")
        self.assertEqual(types_no_rule_takes(["a.py"], ["*.py"]), "")


if __name__ == "__main__":
    unittest.main()
