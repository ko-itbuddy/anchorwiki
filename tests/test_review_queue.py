"""Tests for review queue summary (--count) and empty-evidence filtering."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from scripts import review  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


def _run(*args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = review.main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestReviewQueue(unittest.TestCase):
    def _make_kb(self, tmp: Path, *, only_empty: bool = False) -> tuple[Path, dict]:
        kb_dir = tmp / "kb"
        pack_path = ROOT / "packs" / "code-repo"
        fs = LocalFS(ROOT)
        loader = TomlPackLoader()
        codec = WikiCodec()
        clock = FixedClock(datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc))
        init_kb(
            fs, loader, codec, clock,
            kb_dir=str(kb_dir), pack_rel="packs/code-repo", pack_abs=str(pack_path),
        )
        base_code, base_out, base_err = _run("next", "--count", "--kb", str(kb_dir))
        self.assertEqual(base_code, 0, base_out + base_err)
        baseline = json.loads(base_out)
        self.assertGreater(baseline["without_evidence"], 0)
        self.assertEqual(baseline["with_evidence"], 0)

        pack = loader.load(str(pack_path))
        dump_dir = str(kb_dir / "dumps")
        res = record_row(
            codec, dump_dir, pack, faults_of, "source",
            {"name": "s1", "kind": "code", "location": "../code", "main_branch": "main", "settings_json": "{}"},
        )
        self.assertTrue(res.ok, res.error)
        if not only_empty:
            for name in ("a", "b"):
                res = record_row(
                    codec, dump_dir, pack, faults_of, "node",
                    {
                        "id": f"fn.{name}", "type": "function", "label": f"fn_{name}",
                        "summary": f"summary {name}",
                        "attrs_json": f'{{"path":"app.py","symbol":"fn_{name}"}}',
                        "origin": "agent", "confidence": "heuristic",
                    },
                    [{
                        "kind": "code", "source": "s1",
                        "locator_json": {"path": "app.py", "line": 1, "line_end": 2},
                        "anchor_json": {"commit": "abc123", "sha256": "deadbeef" * 8},
                    }],
                )
                self.assertTrue(res.ok, res.error)
        return kb_dir, baseline

    def test_count_prints_queue_summary_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir, base = self._make_kb(Path(tmp))
            code, out, err = _run("next", "--count", "--kb", str(kb_dir))
            self.assertEqual(code, 0, out + err)
            payload = json.loads(out)
            self.assertEqual(payload["total"], base["total"] + 2)
            self.assertEqual(payload["with_evidence"], 2)
            self.assertEqual(payload["without_evidence"], base["without_evidence"])
            self.assertEqual(payload["by_table"]["node"], base["by_table"].get("node", 0) + 2)
            self.assertEqual(payload["waiting_other_kb"], 0)

            code, out, err = _run("next", "--count", "--with-evidence", "--kb", str(kb_dir))
            self.assertEqual(code, 0, out + err)
            filtered = json.loads(out)
            self.assertEqual(filtered["total"], 2)
            self.assertEqual(filtered["with_evidence"], 2)
            self.assertEqual(filtered["without_evidence"], 0)
            self.assertEqual(filtered["by_table"], {"node": 2})

    def test_with_evidence_and_skip_empty_evidence_filter(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir, _ = self._make_kb(Path(tmp))
            for flag in ("--with-evidence", "--skip-empty-evidence"):
                with self.subTest(flag=flag):
                    code, out, err = _run("next", flag, "--kb", str(kb_dir))
                    self.assertEqual(code, 0, out + err)
                    payload = json.loads(out)
                    self.assertGreater(len(payload["evidence"]), 0)
                    self.assertIn(payload["row_key"], ("node:fn.a", "node:fn.b"))

    def test_only_empty_evidence_reports_skipped_count(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir, base = self._make_kb(Path(tmp), only_empty=True)
            code, out, err = _run("next", "--with-evidence", "--kb", str(kb_dir))
            self.assertEqual(code, 0, out + err)
            self.assertIn("ok review next none", out)
            self.assertIn(f"{base['without_evidence']} row(s) skipped: empty evidence ([])", out)

            code, out, err = _run("next", "--kb", str(kb_dir))
            self.assertEqual(code, 0, out + err)
            payload = json.loads(out)
            self.assertEqual(payload["evidence"], [])

    def test_count_rejects_sample_and_row_key(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir, _ = self._make_kb(Path(tmp))
            for extra in (("--sample",), ("--row-key", "node:fn.a")):
                with self.subTest(extra=extra):
                    code, _, _ = _run("next", "--count", *extra, "--kb", str(kb_dir))
                    self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
