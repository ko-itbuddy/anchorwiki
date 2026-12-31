"""Regression cases for deletion history, writes and offline scores."""

import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from gungye_wiki.adapters import git_merge
from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.git_merge import _refuse_if_purged, _screen_taken_rows, parse_take_key
from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.redaction import MASK
from gungye_wiki.domain.shell_words import quoted
from scripts import eval as evaluate
from scripts import migrate, record
from tests.test_peers import run
from tests.test_removal import KB, proof, rows_of, verdict


class DeletedTakeTest(unittest.TestCase):
    def test_take_counts_missing_companions_after_rename(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        move = root / "id-migration-1.json"
        move.write_text(json.dumps({"moved_paths": {"x": "y"}}), encoding="utf-8")
        moves = git_merge.deleted._moves(root, (), include_seen=True)
        old, current = "term:pear|say.x", "term:pear|say.y"
        original = Rows({"evidence": [proof(old, 1)], "review": [verdict(old, 1)]})
        state = DumpState(original, "", [])
        take = (old, *parse_take_key(old), "abc", state)
        rows = {
            "evidence": [dict(original.table("evidence")[0], row_key=current, seq=2)],
            "review": [dict(original.table("review")[0], row_key=current, round=2)],
        }
        term = {"term": "pear", "concept": "say.y", "evidence": "pear", "origin": "agent", "confidence": "heuristic"}
        lines = KB(rows_of(term=[term])).delete(current).deleted.lines()
        self.assertEqual(git_merge._companion_notes(root, [take], rows, [], moves=moves), [])
        notes = git_merge._companion_notes(root, [take], rows, lines, moves=moves)
        self.assertIn("missing here: 0 evidence, 0 review", " ".join(notes))
        missing = git_merge._companion_notes(root, [take], {}, lines, moves=moves)
        self.assertIn("missing here: 1 evidence, 1 review", " ".join(missing))

    def test_take_renamed_deletion_by_any_name(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        move = root / "id-migration-1.json"
        move.write_text(json.dumps({"moved_paths": {"x": "y"}}), encoding="utf-8")
        moves = git_merge.deleted._moves(root, (), include_seen=True)
        old, current = "term:pear|say.x", "term:pear|say.y"
        for text, problem in (("token=orchardplum", "assignment"), ("gardenmarker", "personal data")):
            term = {"term": "pear", "concept": "say.x", "evidence": text, "origin": "agent", "confidence": "heuristic"}
            kb = KB(rows_of(term=[term])).delete(old)
            state = DumpState(kb.rows, "", [], deletions=kb.deleted)
            original = kb.deleted.lines()
            for name in (old, current, f"deleted_row:{old}", f"deleted_row:{current}"):
                with self.subTest(name=name, problem=problem):
                    take = (name, *parse_take_key(name), "abc", state)
                    lines = [dict(original[0], row_key=current, moves=json.dumps([move.name]), reason="later")]
                    rows = {"term": [dict(term, concept="say.y", evidence="safe")]}
                    uids = {"term": [1]}
                    git_merge._replace_row_from_commit(*take, rows, uids, lines, moves=moves)
                    self.assertEqual(lines, original)
                    if take[1] == "term":
                        self.assertEqual((rows["term"], uids["term"]), ([], []))
                        notes = " ".join(git_merge._companion_notes(root, [take], rows, lines))
                        self.assertIn("still hides", notes)
                        self.assertIn(f"restore.py {quoted(current)}", notes)
                    personal = SimpleNamespace(patterns=(("garden", "gardenmarker"),))
                    errors = _screen_taken_rows([take], {}, rows, lines, None, personal, moves=moves)
                    self.assertIn(problem, " ".join(errors))

    def test_plan_uses_deletion_state_after_takes(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (root / "id-migration-1.json").write_text(json.dumps({"moved_paths": {"x": "y"}}), encoding="utf-8")
        old, current = "term:pear|say.x", "term:pear|say.y"
        term = {"term": "pear", "concept": "say.x", "evidence": "pear", "origin": "agent", "confidence": "heuristic"}
        kb = KB(rows_of(term=[term])).delete(old)
        deletion = dict(kb.deleted.lines()[0], uid="0000000000002")
        restoration = dict(kb.deleted._line(old, 2, restored_at="2026-06"), uid="0000000000003")
        gone = sqldump6.encode_tables({}, {}, deleted_lines=[deletion])
        restored = sqldump6.encode_tables(
            {"term": [term]}, {"term": [1]}, deleted_lines=[deletion, restoration]
        )
        fmt = "sqldump-6"
        codec = mock.MagicMock()
        codec.change.return_value.__enter__.return_value.keep.return_value = []
        self.enterContext(mock.patch.object(git_merge, "_git_in", return_value=b"abc"))
        for hidden, before, source in ((True, restored, gone), (False, gone, restored)):
            chosen = {old: "abc"}
            if not hidden:
                chosen[f"deleted_row:{old}"] = "abc"
            with self.subTest(hidden=hidden), git_merge.files_apart(before, root) as dumps, mock.patch.object(
                git_merge, "_commit_in", return_value=git_merge.Commit(source, fmt)
            ):
                _, torn, summary, refused = git_merge.plan_commit_takes(dumps.parent, fmt, lambda: codec, chosen)
                self.assertEqual((torn, refused), ([], []))
                notes = " ".join(summary)
                self.assertIn("term:", notes)
                if hidden:
                    self.assertIn("still hides", notes)
                    self.assertIn(f"restore.py {quoted(current)}", notes)
                else:
                    self.assertNotIn("still hides", notes)

    def test_live_email_and_deletion_reasons(self) -> None:
        key = "term:pear|fruit"
        email = "alice@company.co.kr"
        personal = SimpleNamespace(patterns=())
        for reason in ("", email, "token=orchardplum"):
            with self.subTest(reason=reason):
                term = {"term": "pear", "concept": "fruit", "evidence": "pear" if reason else email,
                        "origin": "agent", "confidence": "heuristic"}
                kb = KB(rows_of(term=[term]))
                if reason:
                    kb.delete(key)
                state = DumpState(kb.rows, "", [], deletions=kb.deleted)
                taken = [(key, *parse_take_key(key), "abc", state)]
                # Older commits can hold raw reasons that delete() now masks on write.
                lines = [dict(line, reason=reason) for line in kb.deleted.lines()]
                if reason:
                    self.assertEqual(lines[0]["reason"], reason)
                errors = _screen_taken_rows(taken, {}, {"term": [] if reason else [term]}, lines, None, personal)
                self.assertIn("assignment" if reason.startswith("token") else "personal data found (email)", " ".join(errors))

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
    term = {"term": "pear", "concept": "fruit", "origin": "agent", "evidence": "pear", "confidence": "heuristic"}

    def setUp(self) -> None:
        self.ctx = mock.MagicMock()
        self.ctx.codec.masked = {}
        self.enterContext(mock.patch("scripts._wiring.with_texts_to_build", return_value=self.ctx))
        self.build = self.enterContext(mock.patch("gungye_wiki.application.build_uc.build_kb"))

    def test_status_after_successful_write(self) -> None:
        for status in (7, 6, 1):
            with self.subTest(status=status):
                self.build.reset_mock()
                self.assertEqual(record._told(self.ctx, status), status)
                self.build.assert_called_once()

    def _batch(self) -> tuple[str, str, str]:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "input"
        path.write_text(json.dumps({"table": "term", "row": self.term}), encoding="utf-8")
        return "many", "--file", str(path)

    def test_link_notice_failure_still_builds(self) -> None:
        with mock.patch.object(record, "load_kb_context", return_value=self.ctx), \
                mock.patch.object(record, "_written", return_value=record._Round(applied=1)), \
                mock.patch("scripts._linked.tell_not_linked", side_effect=RuntimeError("boom token=orchardplum")):
            code, out = run(record, *self._batch(), "--kb", "./wiki")
        self.build.assert_called_once()
        self.assertEqual(code, 1)
        self.assertIn("token=" + MASK, out)
        self.assertNotIn("orchardplum", out)

    def test_context_and_batch_errors_mask_inline_assignments(self) -> None:
        failure = RuntimeError("invalid input token=orchardplum")
        batch = self._batch()
        for script, args, writing in ((record, batch, False), (record, batch, True),
                                      (record, ("term", "--json", json.dumps(self.term)), False),
                                      (migrate, ("--format",), False), (migrate, (), False)):
            with self.subTest(script=script.__name__, args=args, writing=writing), \
                    mock.patch.object(script, "load_kb_context", side_effect=None if writing else failure), \
                    mock.patch.object(record, "_written", side_effect=failure):
                code, out = run(script, *args, "--kb", "./wiki")
                self.assertEqual(code, 1, out)
                self.assertIn("invalid input token=" + MASK, out)
                self.assertNotIn("orchardplum", out)

    def test_failed_question_masks_inline_assignment(self) -> None:
        out = io.StringIO()
        with mock.patch("scripts._linked.ask_and_keep", side_effect=ValueError("invalid input token=orchardplum")), \
                mock.patch("scripts._linked.tell_not_linked"), redirect_stderr(out):
            code = record._after(self.ctx, [("x", {"ask": "where", "alone": "", "say": "pear"})])
        self.assertEqual(code, 1)
        self.assertIn("token=" + MASK, out.getvalue())

    def test_build_diagnostics_are_masked(self) -> None:
        message = "invalid input token=orchardplum"
        self.enterContext(mock.patch("gungye_wiki.adapters.vcs.push_hook.refresh_owned_hooks"))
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
            self.assertEqual("WARN eval scores may be lower:" in out, bool(missing))
            self.assertEqual("ingest.py --kb" in out, bool(missing))
