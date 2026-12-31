"""Fast in-memory tests for batch promotion selection and write boundaries."""

from __future__ import annotations

import unittest
from contextlib import contextmanager, redirect_stdout
from io import StringIO
from types import SimpleNamespace
from unittest.mock import patch

import tests  # noqa: F401

from gungye_wiki.application.map_kb_uc import DrawOutcome, MapPlan, _Translator
from gungye_wiki.application.map_uc import RouteMap
from gungye_wiki.domain.checks import C4, store_fresh
from gungye_wiki.domain.code_map import CodePlace
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.model import Rows, Source, canonical_json
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.renamed import find_renames, take_along
from gungye_wiki.domain.row_hash import compute_row_sha256, latest_verdicts
from gungye_wiki.ports.lsp import ServerUse
from gungye_wiki.ports.route_map import MapConfig
from scripts import map as map_cli
from scripts import promote


class _Unit:
    def __init__(self, rows: Rows) -> None:
        self.rows = rows

    def everything(self) -> Rows:
        return self.rows


class _Codec:
    def __init__(self, rows: Rows) -> None:
        self.rows = rows
        self.locks = 0

    @contextmanager
    def locked(self, *_args: object):
        self.locks += 1
        yield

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
        with patch("scripts._wiring.kb_or_exit", return_value="kb"), \
             patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, raw, *_a, **_k: raw), \
             patch.object(promote, "_preflight", side_effect=lambda _ctx, key: [] if key not in gate else ["review gate"]), \
             redirect_stdout(output):
            code = promote.main(args)
        return code, output.getvalue()

    def test_multiple_keys_reach_promotion(self) -> None:
        context = _context(Rows.empty())
        with patch("scripts._wiring.kb_or_exit", return_value="kb"), \
             patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, raw, *_a, **_k: raw), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row", return_value=SimpleNamespace(ok=True)) as write, \
             patch.object(promote, "told_of_sessions", return_value=""), redirect_stdout(StringIO()):
            self.assertEqual(promote.main(["node:a", "node:b"]), 0)
        self.assertEqual([call.args[-1] for call in write.call_args_list], ["node:a", "node:b"])
        self.assertGreaterEqual(context.codec.locks, 1)

    def test_all_passed_selects_unpromoted_pass_rows(self) -> None:
        context = _context(_node_rows())
        with patch("scripts._wiring.kb_or_exit", return_value="kb"), \
             patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "latest_verdicts", return_value={"node:a": {"verdict": "pass"}}), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row", return_value=SimpleNamespace(ok=True)), \
             patch.object(promote, "told_of_sessions", return_value=""), redirect_stdout(StringIO()):
            self.assertEqual(promote.main(["--all-passed"]), 0)
        self.assertGreaterEqual(context.codec.locks, 1)

    def test_dry_run_has_no_writes(self) -> None:
        context = _context(Rows.empty())
        with patch("scripts._wiring.kb_or_exit", return_value="kb"), \
             patch.object(promote, "load_kb_context", return_value=context), \
             patch.object(promote, "named_row", side_effect=lambda _ctx, raw, *_a, **_k: raw), \
             patch.object(promote, "_preflight", return_value=[]), \
             patch.object(promote, "promote_row") as write, redirect_stdout(StringIO()) as output:
            code = promote.main(["node:a", "--dry-run"])
        self.assertEqual(code, 0)
        write.assert_not_called()
        self.assertGreaterEqual(context.codec.locks, 1)
        self.assertIn("would promote node:a", output.getvalue())

    def test_unreviewed_and_refuted_rows_are_refused(self) -> None:
        for key in ("node:unreviewed", "node:refuted"):
            with self.subTest(key=key):
                context = _context(Rows.empty())
                code, _ = self._run(context, [key, "--dry-run"], [key])
                self.assertEqual(code, 1)
                self.assertGreaterEqual(context.codec.locks, 1)


class TestOps507Regressions(unittest.TestCase):
    def test_review_follows_function_that_gains_parameter_types(self) -> None:
        old_id = new_id("function", "api", "src/Pay.java", "Pay.apply")
        new_place = CodePlace("api", "src/Pay.java", "Pay.apply(String)", 10, 14)
        node_row = {
            "id": old_id, "type": "function", "label": "Pay.apply",
            "summary": "function Pay.apply in src/Pay.java",
            "attrs_json": canonical_json({"symbol": "Pay.apply"}),
            "origin": "extract", "confidence": "confirmed",
        }
        ev_row = {
            "row_key": f"node:{old_id}", "seq": 1, "source": "api", "kind": "code",
            "locator_json": canonical_json({"path": "src/Pay.java", "line": 10, "line_end": 14, "symbol": "Pay.apply"}),
            "anchor_json": "{}",
        }
        old_sha = compute_row_sha256("node", node_row, [ev_row])
        review_row = {
            "row_key": f"node:{old_id}", "round": 1, "row_sha256": old_sha,
            "verdict": "pass", "reason": "checked", "reviewer_checklist_version": "1", "reviewed_at": "2026-12-29T00:00:00Z",
        }
        rows = Rows({"node": [node_row], "evidence": [ev_row], "review": [review_row]})
        renames = find_renames(rows, (), {("api", "src/Pay.java"): [new_place]}, {}, {}, lambda _ev: 10)
        self.assertEqual(renames.nodes.get(old_id), new_place.node_id)
        moved_rows, moved_keys = take_along(rows, renames)
        new_key = f"node:{new_place.node_id}"
        self.assertEqual(moved_keys[new_key], [f"node:{old_id}"])
        verdict = latest_verdicts(moved_rows)[new_key]
        self.assertEqual(verdict["verdict"], "pass")
        new_node = moved_rows.table("node")[0]
        new_ev = moved_rows.table("evidence")
        self.assertEqual(verdict["row_sha256"], compute_row_sha256("node", new_node, new_ev))

    def test_scoped_fallback_ok_does_not_mask_other_failed_server(self) -> None:
        src = Source("api", "code", "api", "main")
        plan = MapPlan({"api": (src, "deadbeef")}, MapConfig(), frozenset(), {})
        reader = SimpleNamespace(name="java-calls", side="call", servers=("java", "python"), language=lambda _p: "java")
        found = RouteMap(
            read_by={"api": {"java-calls": 1}},
            servers=[
                ServerUse("api", "java", "java", "", "missing", "not installed"),
                ServerUse("api", "python", "python", "", "failed", "timeout"),
            ],
        )
        tr = _Translator(found, plan, (reader,), {"api.java": "no java lsp here"}, {})  # type: ignore[arg-type]
        tr2 = _Translator(found, plan, (reader,), {"api.java": "no java lsp here", "api.python": "no py lsp here"}, {})  # type: ignore[arg-type]
        self.assertIn("api", tr.failed)
        self.assertIn("python", tr.failed["api"])
        self.assertIn("api.python", tr.failed["api"])
        self.assertNotIn("api", tr2.failed)

    def test_map_tell_run_prints_server_summary_and_timings(self) -> None:
        found = RouteMap(
            servers=[
                ServerUse("api", "java", "java", "1.0", "used", "ok"),
                ServerUse("web", "typescript", "typescript", "", "missing", "not installed"),
            ],
        )
        done = DrawOutcome(
            written=SimpleNamespace(ok=True),  # type: ignore[arg-type]
            failed={},
            found=found,
            timings={"api": {"server_start": 1.25, "query": 0.4, "write": 0.1}},
            open_gaps_by_source={"api": 2, "web": 1},
        )
        out = StringIO()
        with redirect_stdout(out):
            map_cli._tell_run(done)
        text = out.getvalue()
        self.assertIn("servers: used=1 unavailable=1 fallback=1", text)
        self.assertIn("timing api: server_start=1.25s query=0.40s write=0.10s", text)

    def test_store_fresh_mentions_upgrade_rebuild(self) -> None:
        pack = SimpleNamespace(raw_fingerprint="packhash")
        result = store_fresh(pack, "dumphash", "oldhash123456", "")  # type: ignore[arg-type]
        self.assertEqual(result.name, C4)
        self.assertFalse(result.ok)
        self.assertIn("version upgrade or schema change", result.detail)
        self.assertNotEqual(compute_fingerprint(pack.raw_fingerprint, "dumphash"), "oldhash123456")


if __name__ == "__main__":
    unittest.main()
