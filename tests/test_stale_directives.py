"""Read-only reports for live directives that cite replaced decisions."""

import unittest

from kagkit.domain.decision import place, replaced_directives, standing
from kagkit.domain.model import Rows
from kagkit.domain.stale_directives import scan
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
