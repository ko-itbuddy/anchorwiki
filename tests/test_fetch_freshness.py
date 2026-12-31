"""Tests for the 30-minute fetch-freshness rule (no bypass, empty fails)."""

from __future__ import annotations

import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.freshness import (  # noqa: E402
    FETCH_FRESHNESS_MAX_SECONDS,
    STALE_FETCH_EXIT_CODE,
    require_fresh_fetch,
)


class TestFetchFreshness(unittest.TestCase):
    def setUp(self) -> None:
        self.now = datetime(2026, 12, 21, 12, 0, 0, tzinfo=timezone.utc)

    def test_empty_source_list_fails(self) -> None:
        res = require_fresh_fetch([], {"a": self.now.isoformat()}, self.now)
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, STALE_FETCH_EXIT_CODE)
        self.assertIn("empty", res.message)

    def test_missing_stamp_returns_exit_4(self) -> None:
        res = require_fresh_fetch(["shop-code"], None, self.now)
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, 4)

    def test_missing_source_in_stamp_returns_exit_4(self) -> None:
        res = require_fresh_fetch(
            ["shop-code", "shop-docs"],
            {"shop-code": self.now.isoformat()},
            self.now,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.exit_code, 4)

    def test_exact_boundary_passes_and_31_min_fails(self) -> None:
        ok_res = require_fresh_fetch(
            ["s1"],
            {"s1": (self.now - timedelta(seconds=FETCH_FRESHNESS_MAX_SECONDS)).isoformat()},
            self.now,
        )
        self.assertTrue(ok_res.ok)

        stale_res = require_fresh_fetch(
            ["s1"],
            {"s1": (self.now - timedelta(minutes=31)).isoformat()},
            self.now,
        )
        self.assertFalse(stale_res.ok)
        self.assertEqual(stale_res.exit_code, 4)


if __name__ == "__main__":
    unittest.main()
