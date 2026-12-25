"""GitHub Pages builder: showcase landing, mobile responsiveness, EN parity, visuals, search, and links."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from tests import build_pages

ROOT = Path(__file__).resolve().parents[1]
_HANGUL_RE = re.compile(r"[가-힣]")


class BuildPagesTest(unittest.TestCase):
    def test_site_builds_showcase_guides_diagrams_and_valid_links(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aw-pages-") as made:
            out = Path(made) / "_site"
            stats = build_pages.build_site(ROOT, out)
            expected_pages = len(build_pages.PAGES) + 6
            self.assertEqual(stats["pages"], expected_pages)
            for rel in (
                ".nojekyll",
                "index.html",
                "en/index.html",
                "ja/index.html",
                "zh-CN/index.html",
                "es/index.html",
                "de/index.html",
                "overview.html",
                "en/overview.html",
                "docs/guide/ask.html",
                "docs/guide/en/ask.html",
                "docs/guide/en/work-log.html",
                "docs/work-log.html",
                "docs/reference.html",
                "docs/diagrams/kag-architecture.html",
                "assets/site.css",
                "assets/site.js",
                "search-index.json",
            ):
                self.assertTrue((out / rel).is_file(), f"missing {rel}")

            landing_ko = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('<meta property="og:image"', landing_ko)
            self.assertIn('id="menu-btn"', landing_ko)
            self.assertIn('id="sidebar-backdrop"', landing_ko)
            self.assertIn("only-mobile mflow", landing_ko)
            self.assertIn('data-tab-group="install"', landing_ko)
            self.assertIn('data-tab-group="features"', landing_ko)
            self.assertIn("docs/diagrams/kag-architecture.html?embed=1", landing_ko)

            landing_en = (out / "en/index.html").read_text(encoding="utf-8")
            self.assertIn("Why KAG?", landing_en)
            self.assertIn("Work Log", landing_en)
            self.assertIn("docs/guide/en/work-log.html", landing_en)
            self.assertIn("Reference (KO)", landing_en)
            for rel in ("en/index.html", "ja/index.html", "zh-CN/index.html", "es/index.html", "de/index.html"):
                html_text = (out / rel).read_text(encoding="utf-8")
                main_part = html_text.split('<div class="landing-main">', 1)[1].split('<footer', 1)[0]
                self.assertIsNone(_HANGUL_RE.search(main_part), f"unexpected Hangul left inside {rel} landing content")

            overview_ko = (out / "overview.html").read_text(encoding="utf-8")
            self.assertIn('<pre class="mermaid">', overview_ko)
            self.assertIn('href="docs/guide/ask.html"', overview_ko)

            guide_ask = (out / "docs/guide/ask.html").read_text(encoding="utf-8")
            self.assertIn('class="step-bar"', guide_ask)
            self.assertIn('class="guide-pager"', guide_ask)
            self.assertIn('class="visual-card"', guide_ask)
            self.assertIn('class="mobile-toc"', guide_ask)

            work_log = (out / "docs/work-log.html").read_text(encoding="utf-8")
            self.assertIn('class="visual-card"', work_log)
            self.assertIn('class="mobile-toc"', work_log)

            entries = json.loads((out / "search-index.json").read_text(encoding="utf-8"))
            self.assertEqual(len(entries), expected_pages)
            self.assertTrue(any(e["url"] == "index.html" for e in entries))
            self.assertTrue(any(e["url"] == "docs/work-log.html" for e in entries))


if __name__ == "__main__":
    unittest.main()
