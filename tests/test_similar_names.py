"""Another name is never said to be the name that was asked for."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.application.query_text import lines_of_what_is_missing
from gungye_wiki.domain.answer_lines import beside_the_rows
from gungye_wiki.domain.found_rows import QueryOutcome
from gungye_wiki.domain.names import written_alike


class SimilarNames(unittest.TestCase):
    def test_only_signs_blanks_and_the_size_of_letters_may_differ(self) -> None:
        for typed, ways in (("fetchOrder", ["fetch_order", "FetchOrder"]), ("http2", ["HTTP/2"]), ("python3", ["Python 3"]), ("예약서버", ["예약 서버"])):
            self.assertEqual(written_alike(typed, ways), ways)
        for typed, other in (("fetchOrder", "fetchOrders"), ("order_item", "orderItems"), ("v2", "v2.1")):
            self.assertEqual(written_alike(typed, [other]), [])

    def test_a_similar_name_is_said_to_be_another_one(self) -> None:
        found = QueryOutcome(ok=True, exit_code=0, question="who calls fetchOrder", spelled={"http2": ["HTTP/2"]}, similar={"fetchOrder": ["fetchOrders"]})
        self.assertEqual(beside_the_rows(found), ["http2 은(는) 여기서 이렇게 적음: HTTP/2",
                                                  "fetchOrder 은(는) 여기 없음. 비슷한 다른 이름: fetchOrders. 아래의 호출과 관계는 그 이름의 것"])
        so_far = SimpleNamespace(outcome=found, edges_of_others=0, left_out=set(), no_place=set())
        self.assertEqual(lines_of_what_is_missing(so_far, related=False)[:2], [
            "http2 is written HTTP/2 here", "no fetchOrder here; similar: fetchOrders; calls and relations below belong to that other name"])


if __name__ == "__main__":
    unittest.main()
