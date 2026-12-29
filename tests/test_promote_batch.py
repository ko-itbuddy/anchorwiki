"""Fast in-memory tests for batch promotion selection and write boundaries."""

from __future__ import annotations

import unittest
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import tests  # noqa: F401

from kagkit.domain.model import Rows
from scripts import promote


class _Unit:
    def __init__(self, rows: Rows) -> None:
        self.rows = rows

    def everything(self) -> Rows:
        return self.rows


class _Codec:
    def __init__(self, rows: Rows) -> None:
        self.rows = rows

    @contextmanager
    def look(self, *_args: object):
        yield _Unit(self.rows)


def _context(rows: Rows) -> SimpleNamespace:
    return SimpleNamespace(codec=_Codec(rows), dump_dir="dump", kb_dir="kb", pack=object(), check_rows=object())


def _node_rows() -> Rows:
    return Rows({"node": [{"id": "a", "type": "function", "label": "A", "summary": "", "attrs_json": "{}",
                            "origin": "agent", "confidence": "heuristic"}]})


class TestPromoteBatch(unittest.TestCase):
    def _run(self, context: SimpleNamespace, args: list[str], gate: list[str]) -> tuple[int, str]:
        output = StringIO()
        with patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, key, *_a, **_k: key), \
             patch.object(promote, "_preflight", side_effect=lambda _ctx, key: [] if key not in gate else ["review gate"]), \
             redirect_stdout(output):
            code = promote.main(args)
        return code, output.getvalue()

    def test_multiple_keys_reach_promotion(self) -> None:
        context = _context(Rows.empty())
        with patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, key, *_a, **_k: key), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row", return_value=SimpleNamespace(ok=True)) as write, \
             patch.object(promote, "told_of_sessions", return_value=""), redirect_stdout(StringIO()):
            self.assertEqual(promote.main(["node:a", "node:b"]), 0)
        self.assertEqual([call.args[-1] for call in write.call_args_list], ["node:a", "node:b"])

    def test_all_passed_selects_unpromoted_pass_rows(self) -> None:
        context = _context(_node_rows())
        with patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "latest_verdicts", return_value={"node:a": {"verdict": "pass"}}), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row", return_value=SimpleNamespace(ok=True)), \
             patch.object(promote, "told_of_sessions", return_value=""), redirect_stdout(StringIO()):
            self.assertEqual(promote.main(["--all-passed"]), 0)

    def test_dry_run_has_no_writes(self) -> None:
        context = _context(Rows.empty())
        with patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, key, *_a, **_k: key), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row") as write, redirect_stdout(StringIO()) as output:
            code = promote.main(["node:a", "--dry-run"])
        self.assertEqual(code, 0)
        write.assert_not_called()
        self.assertIn("would promote node:a", output.getvalue())

    def test_unreviewed_and_refuted_rows_are_refused(self) -> None:
        for key in ("node:unreviewed", "node:refuted"):
            with self.subTest(key=key):
                code, _ = self._run(_context(Rows.empty()), [key, "--dry-run"], [key])
                self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
