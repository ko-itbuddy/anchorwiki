"""Read-only reports for live directives that cite replaced decisions."""

import unittest
from unittest.mock import patch

from gungye_wiki.domain.decision import place, replaced_directives, standing
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.stale_directives import StaleDirective, scan
from tests import test_decisions as fixture


class StaleDirectivesTest(unittest.TestCase):
    def test_only_live_directives_are_reported(self) -> None:
        replaced = [("old", "Manual export", "current")]
        text = (
            "# Export instructions\n"
            "- Use `Manual export` for monthly reports.\n"
            "- Never use Manual export.\n"
            "- Manual export was previously used.\n"
            "```text\n"
            "Use Manual export for monthly reports.\n"
            "```\n"
            "Use manual exports when experimenting.\n"
        )
        self.assertEqual([note.describe() for note in scan("manual", "docs/setup.md", text, replaced)],
                         ["manual:docs/setup.md:2 → current"])
        self.assertEqual(scan("manual", "CHANGELOG.md", text, replaced), [])
        self.assertEqual(scan("manual", "archive/setup.md", text, replaced), [])

    def test_negated_old_directive_and_positive_replacement_are_separate(self) -> None:
        replaced = [("old", "legacy storage", "current")]
        for text in (
            "Legacy storage shouldn't be used; cache writes must use the replacement.",
            "Use the replacement; legacy storage is forbidden.",
            "Legacy storage can't be used, but use the replacement.",
            "legacy storage 사용 금지 — 새 저장소를 사용하세요.",
        ):
            with self.subTest(text=text):
                self.assertEqual(scan("manual", "setup.md", text, replaced), [])
        for separator in ("; ", ". ", " — ", " – ", " - ", ", but ", " 그러나 ", " 하지만 ", " 대신 "):
            with self.subTest(separator=separator):
                text = f"Do not use the replacement{separator}Use legacy storage."
                self.assertEqual([row.old for row in scan("manual", "setup.md", text, replaced)], ["old"])

    def test_korean_connector_substrings_in_names_do_not_split_clauses(self) -> None:
        for label, text in (
            ("대신증권 API", "대신증권 API 사용합니다."),
            ("하지만봇", "하지만봇 설정합니다."),
        ):
            with self.subTest(label=label):
                replaced = [("old", label, "new")]
                self.assertEqual(len(scan("manual", "setup.md", text, replaced)), 1)

    def test_standalone_korean_connectors_split_clauses(self) -> None:
        replaced = [("old", "옛 저장소", "new")]
        for text, count in (
            ("옛 저장소 대신 새 저장소를 사용합니다.", 0),
            ("옛 저장소 대신, 새 저장소를 사용합니다.", 0),
            ("옛 저장소 대신에 새 저장소를 사용합니다.", 0),
            ("새 방식은 피하세요; 그러나 옛 저장소를 사용합니다.", 1),
        ):
            with self.subTest(text=text):
                self.assertEqual(len(scan("manual", "setup.md", text, replaced)), count)

    def test_korean_particles_respect_identifier_and_clause_boundaries(self) -> None:
        for label, text, count in (
            ("사내 서버", "접속 대상을 사내 서버로 설정합니다.", 1),
            ("사내 서버", "업무 중에는 사내 서버만 사용합니다.", 1),
            ("대신증권 API", "대신증권 API는 계속 사용합니다.", 1),
            ("서비스 만족", "서비스 만족도 지표를 사용합니다.", 0),
            ("서비스 만족", "서비스 만족을 사용합니다.", 1),
            ("단일 시장", "단일 시장가 주문으로 설정합니다.", 0),
            ("대신증권 API", "대신증권 API를 사용합니다.", 1),
            ("OAuth1", "OAuth1으로 설정합니다.", 1),
            ("OAuth1", "OAuth1을 설정합니다.", 1),
            ("legacy", "Use legacy_v2.", 0),
            ("대신증권 API", "대신증권 API는 금지입니다.", 0),
        ):
            with self.subTest(text=text):
                replaced = [("old", label, "new")]
                self.assertEqual(len(scan("manual", "setup.md", text, replaced)), count)

    def test_many_matches_are_emitted_in_line_order_without_sorting(self) -> None:
        replaced = [("old", "legacy storage", "current")] * 2
        text = "Use legacy storage; Keep legacy storage.\n" * 16_000
        with patch.object(StaleDirective, "__lt__", autospec=True) as compare:
            warnings = scan("manual", "setup.md", text, replaced)
        compare.assert_not_called()
        self.assertEqual([row.line for row in warnings], list(range(1, 16_001)))

    def test_directives_point_through_replacement_chain(self) -> None:
        old, middle, new = fixture.OLD, fixture.NEW, fixture.NEWEST
        rows = Rows({
            "node": [fixture.valid(old, "2026-01-05", label="Manual export"),
                     fixture.valid(middle, "2026-02-05", label="Daily export"),
                     fixture.valid(new, "2026-03-05", label="Weekly export")],
            "edge": [fixture.link(middle, old), fixture.link(new, middle)],
        })
        triples = replaced_directives(rows, fixture.PACK, new)
        self.assertIn((old, "Manual export", new), triples)
        states = standing(rows, fixture.PACK)
        self.assertLess(place(states[new]), place(states[old]))
