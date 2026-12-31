"""Filter mismatch warnings, seed-first edge budgets, and page hints."""

import unittest
from unittest.mock import Mock, patch

import tests  # noqa: F401
from gungye_wiki.application.query_uc import _expand
from gungye_wiki.application.wiki_reads import SoFar
from gungye_wiki.domain.answer_lines import result_warnings
from gungye_wiki.domain.filters import Filtered
from gungye_wiki.domain.found_rows import NOTHING, QueryOutcome


class FilterAndEdgeBudget(unittest.TestCase):
    def test_distinguish_empty_filter_and_word_mismatch(self) -> None:
        result = QueryOutcome(True, 0, "fox", result=NOTHING, filtered=[Filtered("open", 0, {})])
        self.assertEqual(result_warnings(result), ["조건에 맞는 기록이 없습니다."])
        result.filtered.extend([Filtered("a", 7, {}), Filtered("b", 3, {})])
        self.assertEqual(result_warnings(result), ["조건에는 7건이 맞지만 질문 낱말과 맞는 기록이 없습니다."])

    def test_called_then_ranked_seeds_before_second_hop(self) -> None:
        wiki = Mock()
        wiki.pack.max_rows = 2
        edges = [dict(src="x", dst="y"), dict(src="b", dst="x"), dict(src="x", dst="a"), dict(src="c", dst="x")]
        wiki.store.neighbours.return_value = ([], edges)
        for called, expected in [({}, [2, 1]), ({"c": "called"}, [3, 2])]:
            outcome = QueryOutcome(True, 0, "fox", called=called)
            state = SoFar(outcome, [], results={"s": {"items": [{"id": i} for i in "abc"]}})
            with patch("gungye_wiki.application.query_uc.in_order", return_value=[]):
                graph = _expand(wiki, state, {"var": "s", "depth": 2})
            self.assertEqual(graph["edges"], [edges[i] for i in expected])
            self.assertEqual(outcome.edges_left_out, 2)
