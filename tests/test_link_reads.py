"""The links of many rows are checked against the refuted ones with one read, not with one for each link."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from gungye_wiki.adapters.store.findings_store import FindingsStore  # noqa: E402
from gungye_wiki.application.findings import Found  # noqa: E402
from gungye_wiki.application.wiki_reads import Links  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402

PAIRS = [(f"chunk.{p}", f"rule.{r}") for p in range(4) for r in range(5)]


def key(pair: tuple[str, str]) -> str:
    return row_key_for_row("chunk_node", {"chunk_id": pair[0], "node_id": pair[1]})


class Linked:
    """The links as a store gives them: (passage, row, recorded)."""

    def __init__(self, recorded: tuple = ()) -> None:
        self._recorded = set(recorded)

    def links_of(self, end, ids):
        at = 0 if end == "chunk_id" else 1
        return [(*pair, pair in self._recorded) for pair in PAIRS if pair[at] in ids]


class Watched(FindingsStore):
    def __init__(self, path: str) -> None:
        super().__init__(path)
        self.asked: list = []

    def findings(self, kind, keys=None):
        self.asked.append(None if keys is None else len(keys))
        return super().findings(kind, keys)


class LinkReadsTest(unittest.TestCase):
    def setUp(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "findings.db"
        self.store = Watched(str(path))
        self.store.write_findings([("refuted", key(PAIRS[0]), 1), ("refuted", key(PAIRS[7]), 1)])

    def test_the_links_of_many_passages_are_checked_with_one_read(self) -> None:
        rows = Links(Linked(), Found(self.store, "refuted")).rows_of([f"chunk.{p}" for p in range(4)])
        self.assertEqual(self.store.asked, [len(PAIRS)])
        self.assertEqual([(p, r) for p in rows for r in rows[p]], [pair for pair in PAIRS if pair not in (PAIRS[0], PAIRS[7])])

    def test_the_same_from_the_side_of_the_rows(self) -> None:
        passages = Links(Linked(), Found(self.store, "refuted")).passages_of(["rule.0", "rule.2"])
        self.assertEqual(self.store.asked, [8])
        self.assertEqual(list(passages["rule.0"]), ["chunk.1", "chunk.2", "chunk.3"])
        self.assertEqual(list(passages["rule.2"]), ["chunk.0", "chunk.2", "chunk.3"])

    def test_a_recorded_link_stays_and_is_not_asked_about(self) -> None:
        rows = Links(Linked(recorded=(PAIRS[0],)), Found(self.store, "refuted")).rows_of(["chunk.0"])
        self.assertIn("rule.0", rows["chunk.0"])
        self.assertEqual(self.store.asked, [4])

    def test_a_plain_set_of_refuted_keys_works_as_before(self) -> None:
        rows = Links(Linked(), {key(PAIRS[0])}).rows_of(["chunk.0"])
        self.assertEqual(list(rows["chunk.0"]), ["rule.1", "rule.2", "rule.3", "rule.4"])


if __name__ == "__main__":
    unittest.main()
