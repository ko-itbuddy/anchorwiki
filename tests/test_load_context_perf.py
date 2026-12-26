"""Guards for checksum streaming, ref-only fact invalidation, and single source reads."""

from __future__ import annotations

import sqlite3
import sys
import tempfile
import unittest
import zlib
from contextlib import closing, contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.clock import SystemClock  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.store import living  # noqa: E402
from kagkit.adapters.vcs import git_facts  # noqa: E402
from kagkit.domain.model import KBConfig  # noqa: E402
from kagkit.domain.pack_schema import NO_PACK  # noqa: E402
from scripts._wiring import KBContext  # noqa: E402


def _reference_sum(data: bytes) -> int:
    whole = bytearray(data)
    for start, end in living.HEADER:
        whole[start:end] = bytes(end - start)
    return zlib.crc32(whole)


class _CountingCodec:
    def __init__(self, rows: dict[str, list[dict[str, Any]]]) -> None:
        self.rows = rows
        self.calls: list[tuple[str, ...]] = []

    @contextmanager
    def look(self, dump_dir: str, *tables: str) -> Any:
        self.calls.append(tables)
        rows = self.rows

        class _Unit:
            def find(self, table: str) -> list[dict[str, Any]]:
                return list(rows.get(table, ()))

        yield _Unit()


class TestLoadContextPerf(unittest.TestCase):
    def test_sum_and_unharmed_match_reference(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "sample.db"
            with closing(sqlite3.connect(db_path, isolation_level=None)) as conn:
                conn.execute("CREATE TABLE item (id INTEGER PRIMARY KEY, body TEXT)")
                conn.execute("INSERT INTO item (body) VALUES (?)", ("alpha" * 500,))
                living.put_sum(conn)
                raw = conn.serialize()
            self.assertEqual(living._sum(raw), _reference_sum(raw))
            self.assertTrue(living.fits(raw))
            self.assertTrue(living.unharmed(db_path))

            short_path = Path(tmp) / "short.db"
            short_path.write_bytes(b"too short")
            self.assertFalse(living.unharmed(short_path))

            bad_path = Path(tmp) / "bad.db"
            data = bytearray(db_path.read_bytes())
            data[-1] ^= 0xFF
            bad_path.write_bytes(data)
            self.assertFalse(living.unharmed(bad_path))

    def test_forget_refs_keeps_trust_facts_only(self) -> None:
        with git_facts.command_scope():
            trust_keys = (
                ("git-trust", "/repo"),
                ("git-where", "/repo"),
                ("git-look", "/repo", "/repo/.git", "/repo/.git"),
                ("git-own-settings",),
            )
            ref_keys = (
                ("answer", "/repo", "rev-parse", "HEAD"),
                ("pinned", "/repo"),
                ("tree", "/repo", "abc", "."),
            )
            for key in (*trust_keys, *ref_keys):
                git_facts.know(key, "cached")
            git_facts.forget_refs()
            for key in trust_keys:
                self.assertTrue(git_facts.known(key), key)
            for key in ref_keys:
                self.assertFalse(git_facts.known(key), key)
            git_facts.forget()
            for key in trust_keys:
                self.assertFalse(git_facts.known(key), key)

    def test_kb_context_unseen_and_age_read_sources_once(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            kb_dir.mkdir()
            source_row = {
                "name": "docs",
                "kind": "doc",
                "location": "docs",
                "main_branch": None,
                "settings_json": "{}",
            }
            codec = _CountingCodec({"source": [source_row], "chunk": [], "evidence": []})
            ctx = KBContext(
                kb_dir=kb_dir,
                dump_dir=kb_dir / "dumps",
                cfg=KBConfig(pack=()),
                pack_paths=(),
                pack=NO_PACK,
                fs=LocalFS(ROOT),
                clock=SystemClock(),
                codec=codec,
                store=None,
            )
            with mock.patch("scripts._wiring.load_fetch_stamp", return_value={}):
                ctx.unseen()
                unseen_source_reads = sum(1 for t in codec.calls if t == ("source",))
                codec.calls.clear()
                ctx.age()
                age_source_reads = sum(1 for t in codec.calls if t == ("source",))
            self.assertEqual(unseen_source_reads, 1)
            self.assertEqual(age_source_reads, 1)


if __name__ == "__main__":
    unittest.main()
