"""The words on a button reach the function that sends its request, and the module of the screen."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.domain.button_words import button_words  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.row_hash import compute_row_sha256  # noqa: E402

SEND = "fn.web/src/cart.ts::sendOrder"
SCREEN = "mod.web/src/CartPage.tsx"
ROUTE = "route.api/POST /orders"
KEY = f"edge:{SEND}|requests|{ROUTE}"


def _node(node_id: str, node_type: str) -> dict:
    return {"id": node_id, "type": node_type, "label": node_id, "summary": "", "attrs_json": "{}", "origin": "extract", "confidence": "heuristic"}


def _proof(said: list, seq: int = 1) -> dict:
    return {"row_key": KEY, "seq": seq, "kind": "code", "source": "web", "locator_json": {"said": said}, "anchor_json": {}}


def _rows(said: list, *, module: bool = True, proofs: list | None = None, reviews: list | None = None) -> Rows:
    nodes = [_node(SEND, "function"), _node(ROUTE, "route")] + ([_node(SCREEN, "module")] if module else [])
    return Rows({
        "node": nodes,
        "edge": [{"src": SEND, "rel": "requests", "dst": ROUTE, "origin": "extract", "confidence": "heuristic"}],
        "evidence": proofs if proofs is not None else [_proof(said)],
        "review": reviews or [],
    })


SAID = [{"path": "src/CartPage.tsx", "text": "주문하기 · Pay now!"}]


class ButtonWordsTest(unittest.TestCase):
    def test_words_reach_the_sender_and_the_module_of_the_screen(self) -> None:
        self.assertEqual(
            button_words(_rows(SAID)),
            [(word, node_id) for word in ("now", "pay", "주문하기") for node_id in (SEND, SCREEN)],
        )

    def test_a_screen_without_a_row_gets_nothing(self) -> None:
        self.assertEqual({node_id for _, node_id in button_words(_rows(SAID, module=False))}, {SEND})

    def test_a_single_letter_is_no_word(self) -> None:
        self.assertEqual({word for word, _ in button_words(_rows([{"path": "src/CartPage.tsx", "text": "x 확 ok"}]))}, {"ok"})

    def test_only_the_first_evidence_is_read(self) -> None:
        self.assertEqual(button_words(_rows([], proofs=[_proof([], 1), _proof(SAID, 2)])), [])

    def test_a_refuted_relation_gives_nothing(self) -> None:
        rows = _rows(SAID)
        review = {
            "row_key": KEY, "round": 1, "verdict": "refuted", "reason": "no such call",
            "row_sha256": compute_row_sha256("edge", rows.table("edge")[0], rows.table("evidence")),
            "reviewer_checklist_version": "1", "reviewed_at": "2000-01-01",
        }
        self.assertEqual(button_words(_rows(SAID, reviews=[review])), [])


if __name__ == "__main__":
    unittest.main()
