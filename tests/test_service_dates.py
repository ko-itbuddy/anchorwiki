"""The date that Confluence and Figma give for a page or a design file, in KBs whose format allows it."""

from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.evidence.design_adapter import DesignEvidenceAdapter  # noqa: E402
from kagkit.domain.design_unit import DesignUnitSpec, render_unit_markdown  # noqa: E402
from kagkit.domain.model import Source  # noqa: E402
from kagkit.domain.row_hash import compute_row_sha256  # noqa: E402
from kagkit.domain.source_date import NOT_STORED, OR_EARLIER, PAGE, SourceDate, describe, describe_korean, unknown  # noqa: E402
from scripts import init  # noqa: E402
from scripts._wiring import make_evidence_adapters  # noqa: E402

RULE = "The fee is 3000."


class ServiceDateTest(unittest.TestCase):
    AT = "2025-03-04T05:06:07.000Z"

    def setUp(self) -> None:
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.src = Source("wiki", "design", str(self.dir))

    def cited(self, dates: bool = True, **more: object):
        spec = DesignUnitSpec(**{
            "unit_id": "fees", "title": "Fees", "unit_kind": "page", "version": "v7", "connector": "confluence", "page_id": "42",
            "origin_url": "https://docs.example.invalid/wiki/spaces/A/pages/42/Fees", "changed_at": self.AT, "body": RULE, **more})
        (self.dir / "fees.unit.md").write_text(render_unit_markdown(spec), encoding="utf-8")
        adapter = DesignEvidenceAdapter(service_dates=dates)
        place = adapter.parse("confluence:42#fees")
        return adapter, place, adapter.anchor(self.src, place)

    def test_the_date_of_the_page_reaches_the_answer(self) -> None:
        adapter, place, anchor = self.cited()
        found = adapter.source_dates(self.src, [(place, anchor)])
        self.assertEqual(found, [SourceDate(self.AT, OR_EARLIER, meaning=PAGE)])
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        self.assertEqual(describe(found[0], now), "page updated 2025-03-04, this text then or earlier")
        self.assertEqual(describe_korean(found[0], now), "페이지 수정일 2025-03-04, 이 글은 그날 또는 그 이전")

    def test_an_older_kb_gets_no_such_anchor(self) -> None:
        adapter, place, anchor = self.cited(dates=False)
        self.assertNotIn("changed_at", anchor.data)
        self.assertEqual(adapter.source_dates(self.src, [(place, anchor)]), [unknown(NOT_STORED)])
        _, new_place, _ = self.cited(dates=False, version="v8", changed_at="2025-09-09T00:00:00Z")
        self.assertNotIn("changed_at", adapter.is_current(self.src, new_place, anchor).new_anchor.data)

    def test_what_is_no_date_is_left_out(self) -> None:
        for wrong in ("", "yesterday", "2025", "2025-03-04", "T", "2025-03-04T05:06:07Z\nversion: v9"):
            _, _, anchor = self.cited(changed_at=wrong)
            self.assertNotIn("changed_at", anchor.data, wrong)
            self.assertEqual(anchor.data["version"], "v7")

    def test_a_review_survives_the_date_only_where_the_text_has_a_hash(self) -> None:
        _, place, anchor = self.cited()

        def sha(data: dict) -> str:
            proof = {"row_key": "node:page.fees", "seq": 1, "kind": "design", "source": "wiki",
                     "locator_json": place.to_json(), "anchor_json": json.dumps(data)}
            return compute_row_sha256("node", {"id": "page.fees"}, [proof])

        without = {k: v for k, v in anchor.data.items() if k != "changed_at"}
        self.assertEqual(sha(anchor.data), sha(without))
        self.assertNotEqual(sha({"version": "v7", "changed_at": self.AT}), sha({"version": "v7"}))


class WiringTest(unittest.TestCase):
    def init(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = init.main(list(args))
        return code, out.getvalue()

    def test_the_format_of_the_kb_decides_about_service_dates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name, dates in (("sqldump-2", False), ("sqldump-3", True)):
                kb = Path(tmp) / name
                self.assertEqual(self.init("--pack", "packs/ui-design", "--codec", name, "--kb", str(kb))[0], 0)
                self.assertIs(make_evidence_adapters(kb)["design"].service_dates, dates)
            shutil.rmtree(kb)
            self.assertIs(make_evidence_adapters(kb)["design"].service_dates, False)


if __name__ == "__main__":
    unittest.main()
