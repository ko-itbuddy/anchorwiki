"""Regression cases for deletion history, writes and offline scores."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from kagkit.adapters import git_merge
from kagkit.adapters.git_merge import _refuse_if_purged, _screen_taken_rows, parse_take_key
from kagkit.domain.model import DumpState, Rows
from kagkit.domain.redaction import MASK
from scripts import eval as evaluate
from scripts import migrate, record
from tests.test_peers import run
from tests.test_removal import KB, rows_of


class DeletedTakeTest(unittest.TestCase):
    def test_before_and_after_rename(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        move = root / "id-migration-1.json"
        move.write_text(json.dumps({"moved_paths": {"x": "y"}}), encoding="utf-8")
        gone = KB(rows_of()).delete("node:x").deleted.purge(["node:x"], "2026-07")
        for node in ("x", "y"):
            term = f"term:pear|say.{node}"
            for name in (term, f"deleted_row:{term}", f"evidence:{term}#1"):
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "purged"):
                    _refuse_if_purged(root, name, *parse_take_key(name), gone.lines())

    def test_screen_deleted_terms_by_both_names(self) -> None:
        key = "term:pear|fruit"
        for text, problem in (("token=orchardplum", "assignment"), ("gardenmarker", "personal data")):
            term = {"term": "pear", "concept": "fruit", "evidence": text, "origin": "agent", "confidence": "heuristic"}
            kb = KB(rows_of(term=[term])).delete(key)
            state = DumpState(kb.rows, "", [], deletions=kb.deleted)
            for name in (key, f"deleted_row:{key}"):
                with self.subTest(name=name, problem=problem):
                    taken = [(name, *parse_take_key(name), "abc", state)]
                    personal = SimpleNamespace(patterns=(("garden", "gardenmarker"),))
                    errors = _screen_taken_rows(taken, {}, {}, kb.deleted.lines(), None, personal)
                    self.assertIn(problem, " ".join(errors))

    def test_personal_checks_run_even_without_custom_patterns(self) -> None:
        key = "term:pear|fruit"
        term = {"term": "pear", "concept": "fruit", "evidence": "orchard", "origin": "agent", "confidence": "heuristic"}
        kb = KB(rows_of(term=[term])).delete(key)
        state = DumpState(kb.rows, "", [], deletions=kb.deleted)
        taken = [(key, *parse_take_key(key), "abc", state)]
        with mock.patch.object(git_merge, "find_personal", wraps=git_merge.find_personal) as find:
            self.assertFalse(_screen_taken_rows(taken, {}, {}, kb.deleted.lines(), None, SimpleNamespace(patterns=())))
            find.assert_any_call("orchard", ())


class WriteOutcomeTest(unittest.TestCase):
    def setUp(self) -> None:
        self.ctx = mock.MagicMock()
        self.ctx.codec.masked = {}
        self.enterContext(mock.patch("scripts._wiring.with_texts_to_build", return_value=self.ctx))
        self.build = self.enterContext(mock.patch("kagkit.application.build_uc.build_kb"))

    def test_status_after_successful_write(self) -> None:
        for status in (7, 6, 1):
            with self.subTest(status=status):
                self.build.reset_mock()
                self.assertEqual(record._told(self.ctx, status), status)
                self.build.assert_called_once()

    def test_failed_question_masks_inline_assignment(self) -> None:
        out = io.StringIO()
        with mock.patch("scripts._linked.ask_and_keep", side_effect=ValueError("invalid input token=orchardplum")), \
                mock.patch("scripts._linked.tell_not_linked"), redirect_stderr(out):
            code = record._after(self.ctx, [("x", {"ask": "where", "alone": "", "say": "pear"})])
        self.assertEqual(code, 1)
        self.assertIn("token=" + MASK, out.getvalue())

    def test_build_diagnostics_are_masked(self) -> None:
        message = "invalid input token=orchardplum"
        self.enterContext(mock.patch("kagkit.adapters.vcs.push_hook.refresh_owned_hooks"))
        self.enterContext(mock.patch.object(migrate, "load_kb_context", return_value=self.ctx))
        self.enterContext(mock.patch.object(migrate, "with_texts_to_build", return_value=self.ctx))
        self.enterContext(mock.patch.object(migrate, "build_kb", self.build))
        self.build.return_value = SimpleNamespace(ok=False, errors=[message])
        for error in (None, ValueError(message)):
            self.build.side_effect = error
            out = io.StringIO()
            with redirect_stderr(out):
                self.assertEqual(record._told(self.ctx, 0), 1)
            for output in (out.getvalue(), migrate._build_moved("wiki")[1]):
                with self.subTest(output=output):
                    self.assertIn("token=" + MASK, output)
                    self.assertNotIn("orchardplum", output)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(record._told(self.ctx, 7), 1)

    def test_only_a_move_builds_and_a_warning_keeps_the_move(self) -> None:
        for moved in (False, True):
            with self.subTest(moved=moved):
                with mock.patch.object(migrate, "load_kb_context"), mock.patch.object(migrate, "Moves") as moves, \
                        mock.patch.object(migrate, "AroundTheMove"), mock.patch.object(migrate, "lines_to_take_over", return_value=[]), \
                        mock.patch.object(migrate, "_lines_of_move", return_value=["moved", "ok"] if moved else ["ok"]), \
                        mock.patch.object(migrate, "_mask_read", return_value=[]), \
                        mock.patch.object(migrate, "_build_moved", return_value=(False, "WARN database")) as build:
                    moves.return_value.backup = None
                    code, out = run(migrate, "--kb", "./wiki", "--format")
                    self.assertEqual(build.call_count, int(moved))
                    self.assertEqual(code, 0, out)
                    self.assertEqual("WARN database" in out, moved)


class OfflineScoreTest(unittest.TestCase):
    def test_only_missing_passages_warn_about_scores(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        queries = root / "eval.json"
        queries.write_text('[{"question":"pears","expected":[]}]', encoding="utf-8")
        ctx = mock.MagicMock(kb_dir=root / "wiki")
        unit = ctx.codec.look.return_value.__enter__.return_value
        unit.everything.return_value = Rows.empty()
        self.enterContext(mock.patch.object(evaluate, "load_kb_context", return_value=ctx))
        self.enterContext(mock.patch.object(evaluate, "run_eval", return_value=[]))
        self.enterContext(mock.patch.object(evaluate, "compute_fingerprint", return_value="hash"))
        ctx.store.fingerprint.return_value = "hash"
        for missing in ([], [{"source": "trees"}]):
            unit.missing_texts.return_value = missing
            errors = io.StringIO()
            with redirect_stderr(errors):
                code = evaluate.main(["--kb", str(ctx.kb_dir), "--eval", str(queries), "--offline"])
            out = errors.getvalue()
            self.assertEqual(code, 0, out)
            self.assertIn("WARN eval --offline", out)
            self.assertEqual("no text on this computer" in out, bool(missing))
            self.assertEqual("scores may be lower" in out, bool(missing))
            self.assertEqual("ingest.py --kb" in out, bool(missing))
