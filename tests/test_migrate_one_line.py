"""What a knowledge base says about its own migrations stays inside our line."""

from __future__ import annotations

import unittest

from scripts import migrate
from scripts._wiring import load_kb_context
from tests.test_peers import PeersCase, run


class MigrateOneLineTest(PeersCase):
    def test_a_stored_step_writes_no_line_of_its_own(self) -> None:
        kb = self.new_kb("home")
        ctx = load_kb_context(str(kb), sources="skip")
        rows = ctx.codec.read(str(ctx.dump_dir))
        rows.upsert("schema_migration", {"version": "9\nok migrate applied=5\rok forged", "pack": "x", "applied_at": "z", "sha256": "0"})
        ctx.codec.write(str(ctx.dump_dir), rows)
        for args in ((), ("--ids",)):
            with self.subTest(args):
                code, said = run(migrate, *args, "--kb", str(kb))
                self.assertEqual(code, 1, said)
                self.assertIn("missing from pack", said)
                self.assertEqual([x for x in said.splitlines() if not x.startswith("FAIL migrate")], [])


del PeersCase

if __name__ == "__main__":
    unittest.main()
