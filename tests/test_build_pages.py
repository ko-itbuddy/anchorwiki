"""GitHub Pages builder: showcase landing, user guides, SVG diagrams, search index, and link check."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
import build_pages

ROOT = Path(__file__).resolve().parents[1]


class BuildPagesTest(unittest.TestCase):
    def test_site_builds_showcase_guides_diagrams_and_valid_links(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aw-pages-") as made:
            out = Path(made) / "_site"
            stats = build_pages.build_site(ROOT, out)
            expected_pages = len(build_pages.PAGES) + 2  # + ko/en landing pages
            self.assertEqual(stats["pages"], expected_pages)
            for rel in (
                ".nojekyll",
                "index.html",
                "en/index.html",
                "overview.html",
                "en/overview.html",
                "docs/guide/ask.html",
                "docs/guide/en/ask.html",
                "docs/work-log.html",
                "docs/reference.html",
                "docs/diagrams/kag-architecture.html",
                "assets/site.css",
                "assets/site.js",
                "search-index.json",
            ):
                self.assertTrue((out / rel).is_file(), f"missing {rel}")

            landing_ko = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn("<svg", landing_ko)
            self.assertIn('data-tab-group="install"', landing_ko)
            self.assertIn('data-tab-group="features"', landing_ko)
            self.assertIn("docs/diagrams/kag-architecture.html?embed=1", landing_ko)

            landing_en = (out / "en/index.html").read_text(encoding="utf-8")
            self.assertIn("<svg", landing_en)
            self.assertIn('data-tab-group="features"', landing_en)

            overview_ko = (out / "overview.html").read_text(encoding="utf-8")
            self.assertIn('<pre class="mermaid">', overview_ko)
            self.assertIn('href="docs/guide/ask.html"', overview_ko)

            guide_ask = (out / "docs/guide/ask.html").read_text(encoding="utf-8")
            self.assertIn('class="step-bar"', guide_ask)
            self.assertIn('class="guide-pager"', guide_ask)

            entries = json.loads((out / "search-index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(entries), expected_pages)
            self.assertTrue(any(e["url"] == "index.html" for e in entries))
            self.assertTrue(any(e["url"] == "docs/work-log.html" for e in entries))


if __name__ == "__main__":
    unittest.main()
