"""Which texts name which row: the quick way finds exactly what comparing every name with every text finds."""

from __future__ import annotations

import json
import random
import sys
import unicodedata
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.domain.derived import derive_chunk_node_rules  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
# Few letters, so that names overlap, stand inside each other and share their pieces. Some change their length in lower case.
LETTERS = ["a", "b", "A", "B", "_", " ", "환", "불", "기", "\u1112\u116a\u11ab", "é", "e\u0301", "İ", "ẞ", "ß", "Σ", "ς", "\n", "😀", "."]


def kb(names: list[tuple[str, object]], texts: list[str]) -> Rows:
    rows = Rows.empty()
    rows.set_table("node", [
        {"id": f"n{i}", "type": "function", "label": label, "summary": "", "attrs_json": json.dumps({"symbol": symbol}), "origin": "agent", "confidence": "heuristic"}
        for i, (label, symbol) in enumerate(names)
    ])
    rows.set_table("chunk", [
        {"chunk_id": f"c{i}", "source": "s", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": text} for i, text in enumerate(texts)
    ])
    return rows


def one_by_one(names: list[tuple[str, object]], texts: list[str]) -> list[dict[str, str]]:
    """What the links are: every name compared with every text; the label counts before the symbol."""
    out = {}
    for c, text in enumerate(texts):
        for n, (label, symbol) in enumerate(names):
            for name in (label, symbol):
                if isinstance(name, str) and len(name.strip()) >= 3 and name.strip().lower() in text.lower():
                    out.setdefault((f"c{c}", f"n{n}"), {"chunk_id": f"c{c}", "node_id": f"n{n}", "matched_literal": name.strip()})
    return [out[key] for key in sorted(out)]


class TextLinksTest(unittest.TestCase):
    def links(self, names: list[tuple[str, object]], texts: list[str]) -> list[dict[str, str]]:
        found = derive_chunk_node_rules(kb(names, texts), PACK)
        self.assertEqual(found, one_by_one(names, texts))
        return found

    def test_random_names_and_texts(self) -> None:
        rng = random.Random(11)

        def word(most: int) -> str:
            return "".join(rng.choices(LETTERS, k=rng.randint(0, most)))

        links = 0
        for _ in range(300):
            names = [(word(6), rng.choice([None, 3, word(5), word(5)])) for _ in range(rng.randint(0, 12))]
            texts = [word(40) for _ in range(8)]
            texts += [f"{word(4)}{rng.choice([str.upper, str.lower, str])(rng.choice(names)[0])}{word(4)}" for _ in range(8) if names]
            links += len(self.links(names, texts))
        self.assertGreater(links, 1000)  # the comparison is not one of empty lists

    def test_case_spelling_and_short_names(self) -> None:
        composed, apart = "환불기간", unicodedata.normalize("NFD", "환불기간")
        names = [("RefundWindow", None), (composed, None), ("ab", None), ("결제", "pay"), ("가나다", None), ("İab", None)]
        texts = ["the REFUNDWINDOW", composed + "은 7일", apart, "ab 결제 pay", "가나", "가나다", "xİAB", ""]
        found = {(link["chunk_id"], link["node_id"]) for link in self.links(names, texts)}
        # Other case is the same name, letters written apart are not, and a name of two letters links nothing.
        self.assertEqual(found, {("c0", "n0"), ("c1", "n1"), ("c3", "n3"), ("c5", "n4"), ("c6", "n5")})

    def test_a_text_is_compared_with_few_names(self) -> None:
        looked = []

        class Text(str):
            def lower(self) -> str:
                return Text(str(self).lower())

            def __contains__(self, name: str) -> bool:
                looked.append(name)
                return super().__contains__(name)

        names = [(f"make_{i:04d}_order", None) for i in range(1000)]
        texts = [Text(f"call make_{i:04d}_order here") for i in range(1000)]
        self.assertEqual(len(derive_chunk_node_rules(kb(names, texts), PACK)), 1000)
        self.assertGreaterEqual(len(looked), 1000)
        self.assertLess(len(looked), 50_000)  # of a million pairs


if __name__ == "__main__":
    unittest.main()
