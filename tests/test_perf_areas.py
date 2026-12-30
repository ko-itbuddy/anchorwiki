"""Area selection needs neither a benchmark nor GitHub."""

import sys
import unittest
from pathlib import Path

import tests  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent))

import perf_areas as perf  # noqa: E402


class TestPerfAreas(unittest.TestCase):
    def test_labels_and_aliases(self) -> None:
        self.assertEqual(perf.normalize_perf_areas(["cli", "perf:search", "search"]), ("perf:search", "perf:cli"))
        for alias in ("all", "performance"):
            self.assertEqual(perf.normalize_perf_areas([alias]), tuple(perf.PERF_AREAS))
        self.assertEqual(perf.perf_labels_from_github(["bug", "release", "task", "search", "perf:map"]), ("perf:map",))
        with self.assertRaises(ValueError):
            perf.normalize_perf_areas(["all", "typo"])

    def test_union(self) -> None:
        self.assertEqual(perf.bench_names_for_areas(["search", "cli"]), ("ask", "look", "record"))
        self.assertIn("test_git_call_count", perf.load_test_files_for_areas(["ingest"]))
        self.assertNotIn("test_git_call_count", perf.load_test_files_for_areas(["store"]))
