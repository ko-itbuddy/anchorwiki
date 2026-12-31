"""GitHub Pages builder: showcase landing, mobile responsiveness, EN parity, visuals, search, and links."""

from __future__ import annotations

import json
import re
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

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

            for filename, view_box in (
                ("favicon.svg", "0 0 64 64"),
                ("logo.svg", "0 0 64 64"),
                ("banner.svg", "0 0 1280 360"),
                ("og-card.svg", "0 0 1200 630"),
            ):
                rel = Path("docs/assets") / filename
                self.assertEqual((out / rel).read_bytes(), (ROOT / rel).read_bytes())
                svg = ElementTree.parse(out / rel).getroot()
                self.assertEqual(svg.get("viewBox"), view_box)
                tags = {element.tag.rsplit("}", 1)[-1] for element in svg.iter()}
                self.assertIn("path", tags)
                self.assertFalse(tags & {"image", "linearGradient", "radialGradient"})

            landing_ko = (out / "index.html").read_text(encoding="utf-8")
            self.assertIn('<meta property="og:image"', landing_ko)
            self.assertIn("https://ko-itbuddy.github.io/gungye-wiki/docs/assets/og-card.svg", landing_ko)
            self.assertIn('rel="icon" type="image/svg+xml" href="docs/assets/favicon.svg"', landing_ko)
            self.assertIn("누가 근거 없이 말하였는가?", landing_ko)
            self.assertIn("독립 검증기 철퇴", landing_ko)
            self.assertIn('id="menu-btn"', landing_ko)
            self.assertIn('id="sidebar-backdrop"', landing_ko)
            self.assertIn("only-mobile mflow", landing_ko)
            self.assertIn('data-tab-group="install"', landing_ko)
            self.assertIn('data-tab-group="features"', landing_ko)
            self.assertIn("docs/diagrams/kag-architecture.html?embed=1", landing_ko)

            landing_en = (out / "en/index.html").read_text(encoding="utf-8")
            self.assertIn('rel="icon" type="image/svg+xml" href="../docs/assets/favicon.svg"', landing_en)
            self.assertIn("Who spoke without a source?", landing_en)
            self.assertIn("Why KAG?", landing_en)
            self.assertIn("Work Log", landing_en)
            self.assertIn("docs/guide/en/work-log.html", landing_en)
            self.assertIn("Reference (KO)", landing_en)
            for rel in ("en/index.html", "ja/index.html", "zh-CN/index.html", "es/index.html", "de/index.html"):
                html_text = (out / rel).read_text(encoding="utf-8")
                main_part = html_text.split('<div class="landing-main">', 1)[1].split('<footer', 1)[0]
                self.assertIsNone(_HANGUL_RE.search(main_part), f"unexpected Hangul left inside {rel} landing content")
                self.assertIn("LEGACY_SHIM_MARK", main_part)
                self.assertIn("uv tool install gungye-wiki", main_part)
                self.assertIn("LazySourceCache", main_part)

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


    def test_architecture_preview_and_brand_header(self) -> None:
        with tempfile.TemporaryDirectory(prefix="aw-pages-") as made:
            out = Path(made) / "_site"
            build_pages.build_site(ROOT, out)
            diagram_path = "docs/diagrams/kag-architecture.html"
            for rel in ("index.html", "en/index.html"):
                with self.subTest(page=rel):
                    landing = (out / rel).read_text(encoding="utf-8")
                    frame = re.search(r'<iframe class="arch-frame"[^>]*>', landing)
                    self.assertIsNotNone(frame)
                    self.assertIn(f"{diagram_path}?embed=1", frame[0])
                    self.assertRegex(frame[0], r'width="[1-9][0-9]{3}"')
                    self.assertRegex(frame[0], r'height="[2-9][0-9]{2}"')

            with self.subTest(page=diagram_path):
                diagram = (out / diagram_path).read_text(encoding="utf-8")
                header = re.search(r'<header class="header">.*?</header>', diagram, re.S)
                self.assertIsNotNone(header)
                self.assertIn('src="../assets/logo.svg"', header[0])
                self.assertIn("누가 근거 없이 말하였는가?", header[0])
                self.assertIn("Who spoke without a source?", header[0])
                self.assertIn('hreflang="en"', header[0])


if __name__ == "__main__":
    unittest.main()
