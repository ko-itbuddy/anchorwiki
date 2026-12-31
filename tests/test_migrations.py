"""Tests for versioned pack migrations."""

from __future__ import annotations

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
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.application.migrate_uc import apply_pending_migrations  # noqa: E402
from gungye_wiki.domain.model import normalize_row  # noqa: E402


class TestMigrations(unittest.TestCase):
    def _init_temp(self, tmp: Path) -> tuple[Path, Path, TomlPackLoader, WikiCodec, FixedClock]:
        pack_dir = tmp / "pack"
        shutil.copytree(ROOT / "packs" / "policy-docs", pack_dir)
        kb_dir = tmp / "kb"
        fs = LocalFS(ROOT)
        loader = TomlPackLoader()
        codec = WikiCodec()
        clock = FixedClock(datetime(2026, 12, 21, 12, 0, tzinfo=timezone.utc))
        init_kb(
            fs, loader, codec, clock,
            kb_dir=str(kb_dir), pack_rel=pack_dir.as_posix(), pack_abs=str(pack_dir),
        )
        pack = loader.load(str(pack_dir))
        rows = codec.read(str(kb_dir / "dumps"))  # stored earlier, without evidence
        rows.upsert("node", normalize_row("node", {
                "id": "ob.1",
                "type": "obligation",
                "label": "반납 의무",
                "summary": "",
                "attrs_json": "{}",
                "origin": "owner",
                "confidence": "heuristic",
            }))
        codec.write(str(kb_dir / "dumps"), rows)
        return pack_dir, kb_dir, loader, codec, clock

    def test_add_field_rename_field_rename_type_map_values(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir, kb_dir, loader, codec, clock = self._init_temp(Path(tmp))
            (pack_dir / "migrations" / "0002_evolve.toml").write_text(
                'description = "evolve schema"\n'
                '[[steps]]\nop = "add_field"\ntype = "obligation"\nfield = "severity"\ndefault = "low"\n'
                '[[steps]]\nop = "map_values"\ntype = "obligation"\nfield = "severity"\nmapping = { low = "normal" }\n'
                '[[steps]]\nop = "rename_field"\ntype = "obligation"\nfrom = "severity"\nto = "priority"\n'
                '[[steps]]\nop = "rename_type"\nfrom = "obligation"\nto = "duty"\n',
                encoding="utf-8",
            )
            with (pack_dir / "types.toml").open("a", encoding="utf-8") as types:
                types.write('\n[types.duty]\nlabel_ko = "책무"\nfields = { priority = "text" }\n')
            pack = loader.load(str(pack_dir))
            codec = WikiCodec(pack=pack)
            res = apply_pending_migrations(codec, clock, str(kb_dir / "dumps"), pack)
            self.assertTrue(res.ok, res.errors)
            node = codec.read(str(kb_dir / "dumps")).get("node", ("ob.1",))
            self.assertEqual(node["type"], "duty")
            self.assertEqual(json.loads(node["attrs_json"]), {"priority": "normal"})

    def test_retire_type_with_rows_fails_and_with_retype_passes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir, kb_dir, loader, codec, clock = self._init_temp(Path(tmp))
            mig_path = pack_dir / "migrations" / "0002_retire.toml"
            mig_path.write_text(
                '[[steps]]\nop = "retire_type"\ntype = "obligation"\n',
                encoding="utf-8",
            )
            res_fail = apply_pending_migrations(codec, clock, str(kb_dir / "dumps"), loader.load(str(pack_dir)))
            self.assertFalse(res_fail.ok)
            self.assertTrue(any("still present" in e for e in res_fail.errors), res_fail.errors)

            mig_path.write_text(
                '[[steps]]\nop = "retire_type"\ntype = "obligation"\nretype_to = "penalty"\n',
                encoding="utf-8",
            )
            res_ok = apply_pending_migrations(codec, clock, str(kb_dir / "dumps"), loader.load(str(pack_dir)))
            self.assertTrue(res_ok.ok, res_ok.errors)
            self.assertEqual(codec.read(str(kb_dir / "dumps")).get("node", ("ob.1",))["type"], "penalty")

    def test_edited_applied_migration_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pack_dir, kb_dir, loader, codec, clock = self._init_temp(Path(tmp))
            m1 = pack_dir / "migrations" / "0001_init.toml"
            m1.write_text('description = "tampered"\nsteps = []\n', encoding="utf-8")
            res = apply_pending_migrations(codec, clock, str(kb_dir / "dumps"), loader.load(str(pack_dir)))
            self.assertFalse(res.ok)
            self.assertTrue(any("sha256" in e for e in res.errors), res.errors)


if __name__ == "__main__":
    unittest.main()
