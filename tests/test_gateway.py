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

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402


class TestGateway(unittest.TestCase):
    def test_refuses_bad_rows_and_direct_confirmed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            pack_path = ROOT / "packs" / "code-repo"
            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = WikiCodec()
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
        dump_dir,
                pack, faults_of,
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

            # A place that is no object is told, not thrown.
            for place in ("[]", '"x"', "5"):
                proof = {"row_key": "node:fn.x", "seq": 1, "kind": "code", "source": "app", "locator_json": place, "anchor_json": "{}"}
                res = record_row(codec, dump_dir, pack, faults_of, "evidence", proof)
                self.assertFalse(res.ok, place)
                self.assertTrue(res.error, place)

            # Missing required field refused.
            res_bad = record_row(
                codec,
        dump_dir,
                pack, faults_of,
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
            source = {"name": "app", "kind": "code", "location": "../app", "main_branch": "main", "settings_json": "{}"}
            self.assertTrue(record_row(codec, dump_dir, pack, faults_of, "source", source).ok)
            line = {"kind": "code", "source": "app", "locator_json": {"path": "a.py", "line": 1, "line_end": 1},
                    "anchor_json": {"commit": "0" * 40, "sha256": "0" * 64}}
            for nid in ("fn.z", "fn.a", "fn.m"):
                ok = record_row(
                    codec,
        dump_dir,
                    pack, faults_of,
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
                    [line],
                )
                self.assertTrue(ok.ok, ok.error)
            self.assertEqual(codec.check_format(dump_dir), [])
            loaded_ids = [n["id"] for n in codec.read(dump_dir).table("node")]
            self.assertEqual(loaded_ids, ["fn.a", "fn.m", "fn.z"])

    def test_record_cli_missing_column_and_bad_usage_exit_2(self) -> None:
        import json
        import subprocess

        script = str(ROOT / "scripts" / "record.py")
        with tempfile.TemporaryDirectory() as tmp:
            kb_dir = Path(tmp) / "kb"
            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = WikiCodec()
            clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
            init_kb(
                fs,
                loader,
                codec,
                clock,
                kb_dir=str(kb_dir),
                pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"),
            )

            bad_usage_cases = [
                # Missing column
                ["node", "--kb", str(kb_dir), "--json", '{"id":"n1"}'],
                # Unknown column
                [
                    "node",
                    "--kb",
                    str(kb_dir),
                    "--json",
                    json.dumps(
                        {
                            "id": "n1",
                            "type": "function",
                            "label": "n1",
                            "summary": "",
                            "attrs_json": '{"path":"a.py","symbol":"n1"}',
                            "origin": "agent",
                            "confidence": "heuristic",
                            "extra_col": "nope",
                        }
                    ),
                ],
                # Unknown table
                ["bogus_table", "--kb", str(kb_dir), "--json", "{}"],
                # --evidence missing source
                [
                    "node",
                    "--kb",
                    str(kb_dir),
                    "--json",
                    json.dumps(
                        {
                            "id": "n1",
                            "type": "function",
                            "label": "n1",
                            "summary": "",
                            "attrs_json": '{"path":"a.py","symbol":"n1"}',
                            "origin": "agent",
                            "confidence": "heuristic",
                        }
                    ),
                    "--evidence",
                    '{"kind":"code","locator_json":{},"anchor_json":{}}',
                ],
            ]
            for cli_args in bad_usage_cases:
                with self.subTest(args=cli_args):
                    cp = in_program.start("record", cli_args)
                    self.assertEqual(cp.returncode, 2, f"stderr={cp.stderr} stdout={cp.stdout}")
                    self.assertIn("FAIL record", cp.stderr)
                    self.assertNotIn("Traceback", cp.stderr + cp.stdout)

            # Complete columns but pack validation fails -> exit 1, FAIL line, no traceback.
            cp_val = subprocess.run(
                [
                    sys.executable,
                    script,
                    "node",
                    "--kb",
                    str(kb_dir),
                    "--json",
                    json.dumps(
                        {
                            "id": "n2",
                            "type": "bogus",
                            "label": "n2",
                            "summary": "",
                            "attrs_json": "{}",
                            "origin": "agent",
                            "confidence": "heuristic",
                        }
                    ),
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
            )
            self.assertEqual(cp_val.returncode, 1, f"stderr={cp_val.stderr} stdout={cp_val.stdout}")
            self.assertIn("FAIL record", cp_val.stderr)
            self.assertNotIn("Traceback", cp_val.stderr + cp_val.stdout)


if __name__ == "__main__":
    unittest.main()
