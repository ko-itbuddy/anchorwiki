"""What the write gateway, a review, a promotion, a deletion, a restore and a purge put is in the SQL files afterwards."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_none, record_row  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, purge_rows, restore_rows  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.model import Change, Rows  # noqa: E402
from tests.test_removal import gap, node, proof, rows_of  # noqa: E402
from tests.hashes import sha_of  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
CLOCK = FixedClock(datetime(2026, 12, 2, 3, 4, 5, tzinfo=timezone.utc))
SECRET = "AKIA" + "Q3EXAMPLE7ABCDEF"


class _Kept:
    """A unit of work in which nothing may be put, taken or kept once it was kept: it would reach no file."""

    def __init__(self, unit: Any) -> None:
        self._unit, self._over = unit, False

    def __getattr__(self, name: str) -> Any:
        if name in ("put", "take", "become", "keep"):
            if self._over:
                raise AssertionError(f"{name} after keep")
            self._over = name == "keep"
        return getattr(self._unit, name)


class _Codec(WikiCodec):
    """Refuses a change inside an open look."""

    looks = 0

    @contextmanager
    def look(self, dump_dir: str, *tables: str) -> Iterator[Any]:
        with super().look(dump_dir, *tables) as kb:
            self.looks += 1
            try:
                yield kb
            finally:
                self.looks -= 1

    @contextmanager
    def change(self, dump_dir: str) -> Iterator[Any]:
        if self.looks:
            raise AssertionError("a change inside a look")
        with super().change(dump_dir) as unit:
            yield _Kept(unit)


class TestRowsReachTheFiles(unittest.TestCase):
    def setUp(self) -> None:
        kb = Path(self.enterContext(tempfile.TemporaryDirectory())) / "kb"
        self.codec, self.dumps = _Codec(clock=CLOCK), str(kb / "dumps")
        init_kb(LocalFS(ROOT), TomlPackLoader(), self.codec, CLOCK, kb_dir=str(kb), pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"))
        self.record("source", rows_of().table("source")[0])

    def files(self) -> dict[str, str]:
        """The text of each table, that of the files which hold parts of its rows with it."""
        found: dict[str, str] = {}
        for path in sorted(Path(self.dumps).glob("*.sql")):
            name = next((whole for whole in ("deleted_row", "evidence") if path.stem.startswith(f"{whole}_")), path.stem)
            found[name] = found.get(name, "") + path.read_text(encoding="utf-8")
        return found

    def record(self, table: str, row: dict[str, Any], evidence: list[dict[str, Any]] | None = None) -> None:
        done = record_row(self.codec, self.dumps, PACK, faults_of, table, row, evidence)
        self.assertTrue(done.ok, done.error)

    def write_x(self) -> None:
        self.record("node", {**node("x"), "confidence": "heuristic"}, [proof("node:x")])

    def review(self, reason: str = "read it"):
        return add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key="node:x", expected_sha256=sha_of(self.dumps, "node:x"), verdict="pass", reason=reason)

    def refused(self, done: Any, before: dict[str, str]) -> None:
        self.assertFalse(done.ok)
        self.assertEqual(self.files(), before)

    def test_a_new_knowledge_base(self) -> None:
        self.assertIn("INSERT INTO", self.files()["schema_migration"])

    def test_a_recorded_row_and_its_evidence(self) -> None:
        self.write_x()
        self.assertIn("text of x", self.files()["node"])
        self.assertIn("'node:x'", self.files()["evidence"])
        row = {**node("b", SECRET), "confidence": "heuristic"}
        self.refused(record_row(self.codec, self.dumps, PACK, faults_of, "node", row, [proof("node:b")]), self.files())

    def test_an_answer_that_none_fits(self) -> None:
        asked = {**gap("g", "x"), "origin": "extract", "confidence": "tool-checked"}
        where = {"kind": "code", "locator_json": json.dumps({"path": "x.py", "line_start": 1, "line_end": 1})}
        self.write_x()
        found = [Change("upsert", "node", asked), *(Change("upsert", "evidence", {**proof("node:g", n), **where}) for n in (1, 2))]
        done = record_none(self.codec, self.dumps, PACK, faults_of, "g", ["m", "z"], found)
        self.assertTrue(done.ok, done.error)
        stored = self.codec.read(self.dumps).get("node", ("g",)) or {}
        self.assertEqual(json.loads(stored["attrs_json"])["state"], "none")
        self.assertIn("'node:g'", self.files()["evidence"])
        self.refused(record_none(self.codec, self.dumps, PACK, faults_of, "g", ["m", "z"], found), self.files())

    def test_a_review_and_a_promotion(self) -> None:
        self.write_x()
        before = self.files()
        self.refused(promote_row(self.codec, self.dumps, PACK, faults_of, "node:x"), before)
        self.refused(self.review(SECRET), before)
        self.assertTrue(self.review().ok)
        self.assertIn("'read it'", self.files()["review"])
        self.assertNotIn("'confirmed'", self.files()["node"])
        self.assertTrue(promote_row(self.codec, self.dumps, PACK, faults_of, "node:x").ok)
        self.assertIn("'confirmed'", self.files()["node"])

    def test_a_deletion_a_restore_and_a_purge(self) -> None:
        self.write_x()
        self.assertTrue(delete_rows(self.codec, self.dumps, PACK, CLOCK, ["node:x"], reason="why", apply=True).ok)
        deleted = self.files()
        self.assertNotIn("text of x", deleted["node"])
        self.assertIn("text of x", deleted["deleted_row"])
        self.refused(restore_rows(self.codec, self.dumps, PACK, CLOCK, ["node:x", "node:nobody"], faults_of, apply=True), deleted)
        self.assertTrue(restore_rows(self.codec, self.dumps, PACK, CLOCK, ["node:x"], faults_of, apply=True).ok)
        self.assertIn("text of x", self.files()["node"])
        self.assertIn("'node:x'", self.files()["evidence"])
        self.assertTrue(purge_rows(self.codec, self.dumps, CLOCK, ["node:x"], apply=True).ok)
        self.assertIn("text of x", self.files()["node"])
        self.assertNotIn("text of x", self.files()["deleted_row"])

    def test_the_check_of_this_file_sees_a_row_put_too_late(self) -> None:
        with self.codec.change(self.dumps) as unit:
            unit.keep()
            with self.assertRaisesRegex(AssertionError, "become after keep"):
                unit.become(Rows(), of=unit.mark())
        with self.codec.look(self.dumps), self.assertRaisesRegex(AssertionError, "inside a look"):
            self.write_x()


if __name__ == "__main__":
    unittest.main()
