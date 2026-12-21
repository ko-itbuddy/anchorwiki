"""Tests for the single write gateway."""

from __future__ import annotations

import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.clock import FixedClock  # noqa: E402
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.gateway import init_kb, record_row  # noqa: E402


class TestGateway(unittest.TestCase):
    def test_refuses_bad_rows_and_direct_confirmed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            pack_path = ROOT / "packs" / "code-repo"
            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = SqlDumpCodec()
            clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
            init_kb(
                fs,
                loader,
                codec,
                clock,
                kb_dir=str(kb_dir),
                pack_rel="packs/code-repo",
                pack_abs=str(pack_path),
            )
            pack = loader.load(str(pack_path))
            store = SqliteStore(str(kb_dir / "kb.db"))
            dump_dir = str(kb_dir / "dumps")

            # Direct confirmed write refused.
            res = record_row(
                codec,
                store,
                dump_dir,
                pack,
                "node",
                {
                    "id": "fn.x",
                    "type": "function",
                    "label": "x",
                    "summary": "",
                    "attrs_json": '{"path":"a.py","symbol":"x"}',
                    "origin": "agent",
                    "confidence": "confirmed",
                },
            )
            self.assertFalse(res.ok)
            self.assertIn("confirmed", res.error)

            # Missing required field refused.
            res_bad = record_row(
                codec,
                store,
                dump_dir,
                pack,
                "node",
                {
                    "id": "fn.y",
                    "type": "function",
                    "label": "y",
                    "summary": "",
                    "attrs_json": '{"path":"a.py"}',
                    "origin": "agent",
                    "confidence": "heuristic",
                },
            )
            self.assertFalse(res_bad.ok)
            self.assertIn("symbol", res_bad.error)

            # Valid rows inserted out of order stay sorted by PK in dump.
            for nid in ("fn.z", "fn.a", "fn.m"):
                ok = record_row(
                    codec,
                    store,
                    dump_dir,
                    pack,
                    "node",
                    {
                        "id": nid,
                        "type": "function",
                        "label": nid,
                        "summary": "",
                        "attrs_json": f'{{"path":"a.py","symbol":"{nid}"}}',
                        "origin": "agent",
                        "confidence": "heuristic",
                    },
                )
                self.assertTrue(ok.ok, ok.error)
            self.assertEqual(codec.check_format(dump_dir), [])
            loaded_ids = [n["id"] for n in codec.read(dump_dir).table("node")]
            self.assertEqual(loaded_ids, ["fn.a", "fn.m", "fn.z"])


if __name__ == "__main__":
    unittest.main()
