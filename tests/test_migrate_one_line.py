"""What a knowledge base says about its own migrations stays inside our line."""

from __future__ import annotations

import unittest
from pathlib import Path

from scripts import migrate
from scripts._wiring import load_kb_context
from tests.test_peers import PeersCase, run
from tests.living_codec import read_rows, write_rows


class MigrateOneLineTest(PeersCase):
    def test_a_stored_step_writes_no_line_of_its_own(self) -> None:
        kb = self.new_kb("home")
        ctx = load_kb_context(str(kb), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.upsert("schema_migration", {"version": "9 forged", "pack": "x", "applied_at": "z", "sha256": "0"})
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        steps = Path(ctx.dump_dir) / "schema_migration.sql"  # as a merge or an editor may leave it: a write refuses such a name
        text = steps.read_text(encoding="utf-8")
        self.assertIn("'9 forged'", text)
        steps.write_text(text.replace("'9 forged'", "'9'||char(10)||'ok migrate applied=5'||char(13)||'ok forged'"), encoding="utf-8")
        for args in ((), ("--ids",)):
            with self.subTest(args):
                code, said = run(migrate, *args, "--kb", str(kb))
                self.assertEqual(code, 1, said)
                self.assertIn("missing from pack", said)
                self.assertEqual([x for x in said.splitlines() if not x.startswith("FAIL migrate")], [])


del PeersCase

if __name__ == "__main__":
    unittest.main()
