"""A question reads what the check found for the rows in hand: from the kept view, not from the stored files."""

from __future__ import annotations

import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application import view_uc  # noqa: E402
from scripts import answer, query  # noqa: E402
from scripts._wiring import close_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind, make_view  # noqa: E402
from test_fresh_read import CODE_V2, DOC_V2, GitKBCase, commit_push  # noqa: E402
from test_view_reuse import timeless  # noqa: E402

OLD, NEW, OTHER = "decision.thirty", "decision.fourteen", "decision.ten"
ASKED = (
    ("refund window",), (OLD,), ("apply_refund",), ("refund window", "--include-stale"), ("refund window", "--in-force"),
    ("--type", "decision", "--sort", "updated"), ("refund window", "--sort", "updated"),
)
OLD_CODE = "return amount\n"  # what the original no longer says


def decision(name: str, label: str, day: str) -> str:
    attrs = {"state": "valid", "decided_on": day, "decided_by": "product owner"}
    return json.dumps({"id": name, "type": "decision", "label": label, "summary": "", "attrs_json": json.dumps(attrs),
                       "origin": "agent", "confidence": "heuristic"})


def relation(src: str, dst: str) -> str:
    return json.dumps({"src": src, "rel": "replaces", "dst": dst, "origin": "agent", "confidence": "heuristic"})


class AQuestionReadsItsRows(GitKBCase):
    """A changed original, a replaced decision, a refuted relation and a row that counts lower than stored."""

    def setUp(self) -> None:
        super().setUp()
        self.machine = self.tmp / "machine"
        env = mock.patch.dict(os.environ, KAG_CACHE_DIR=str(self.machine))
        env.start()
        self.addCleanup(env.stop)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        toml = self.kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('"sqldump"', '"sqldump-4"').replace('cache = "null"', 'cache = "sqlite-cache"'), encoding="utf-8")
        self.register()
        quote = ("--evidence", "guide:guide.md:Refund rule")
        for name, label, day in ((OLD, "refund window thirty days", "2026-01-05"), (NEW, "refund window fourteen days", "2026-02-05"),
                                 (OTHER, "refund window ten days", "2026-03-05")):
            self.ok("record", "node", "--json", decision(name, label, day), *quote)
        for src in (NEW, OTHER):
            self.ok("record", "edge", "--json", relation(src, OLD), *quote)
        self.ok("review", "add", "--row-key", f"edge:{OTHER}|replaces|{OLD}", "--verdict", "refuted", "--reason", "it says nothing of ten days")
        codec, dumps = SqlDumpCodec("sqldump-4"), str(self.kb / "dumps")
        rows = codec.read(dumps)
        rows.upsert("node", dict(rows.get("node", (NEW,)), confidence="confirmed"))  # no review backs it
        codec.write(dumps, rows)
        commit_push(self.author, {"code/app.py": CODE_V2, "docs/guide.md": DOC_V2}, "v2")
        self.ok("fetch")

    def said(self, command: object, *args: str) -> str:
        out, errors = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(errors):
            code = command.main([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, out.getvalue() + errors.getvalue())
        return timeless(out.getvalue())

    def forget(self) -> None:
        shutil.rmtree(self.machine / "views", ignore_errors=True)

    def test_a_kept_view_answers_without_the_stored_files(self) -> None:
        commands = [(command, asked) for command in (query, answer) for asked in ASKED]
        wanted = [self.said(command, *asked) for command, asked in commands]
        read_table = SqlDumpCodec.read_table

        def sources_only(codec: SqlDumpCodec, dump_dir: str, table: str) -> object:
            if table != "source":
                raise AssertionError(f"the stored table {table!r} was read")
            return read_table(codec, dump_dir, table)

        part = SqlDumpCodec.part

        def source_part_only(codec: SqlDumpCodec, dump_dir: str, tables: tuple[str, ...]) -> object:
            if set(tables) != {"source"}:
                raise AssertionError(f"the stored tables {tables!r} were read")
            return part(codec, dump_dir, tables)

        refused = {name: mock.Mock(side_effect=AssertionError(f"the stored files were read: {name}")) for name in ("load", "read", "record_dates", "notes")}
        with mock.patch.multiple(SqlDumpCodec, read_table=sources_only, part=source_part_only, **refused):
            self.assertEqual([self.said(command, *asked) for command, asked in commands], wanted)
        self.assertEqual([name for name, asked in refused.items() if asked.called], [])

    def test_a_new_view_and_the_kept_one_say_the_same(self) -> None:
        for command in (query, answer):
            for asked in (("refund window",), ("apply_refund",), (OLD, "--include-stale"), ("refund window", "--include-refuted")):
                with self.subTest(command=command.__name__, asked=asked):
                    self.forget()
                    new = self.said(command, *asked)
                    self.assertEqual(self.said(command, *asked), new)
        for name in (OLD, NEW, OTHER):  # the case holds what it is meant to hold
            self.assertIn(name, self.said(query, "refund window", "--include-stale"))
        self.assertIn("1 refuted", self.said(query, OLD))

    def test_the_text_that_left_an_original_stands_in_no_kept_file(self) -> None:
        self.assertIn(OLD_CODE.strip(), self.said(query, "apply_refund"))  # it is read again from git and shown
        kept = [p for p in (self.machine / "views").rglob("*") if p.is_file()]
        self.assertTrue({"view.json", "proof.json", "findings.db"} <= {p.name for p in kept})
        forms = (OLD_CODE.encode(), json.dumps(OLD_CODE)[1:-1].encode())
        self.assertEqual([p.name for p in kept if any(form in p.read_bytes() for form in forms)], [])

    def test_the_findings_cannot_be_walked(self) -> None:
        self.addCleanup(close_snapshots)  # Windows removes no file that is held, and the folder of this test goes before the program ends
        with command_scope(), tempfile.TemporaryDirectory() as work:
            ctx = load_kb_context(str(self.kb))
            stores, cache, notes = make_view(ctx.cfg, ctx.kb_dir, Path(work))
            view, errors = view_uc.open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache,
            )
            self.assertEqual(errors, [])
            for found in (view.stale, view.superseded, view.downgraded, view.refuted, view.by_person, view.decisions):
                with self.assertRaises(TypeError):
                    iter(found)
            self.assertIn(f"edge:{OTHER}|replaces|{OLD}", view.refuted)
            self.assertIn(f"node:{NEW}", view.downgraded)
            self.assertIn(f"node:{OLD}", view.stale)
            self.assertEqual(view.decisions[OLD]["replaced_by"], NEW)
            self.assertEqual(view.refuted_at[OTHER], [f"edge:{OTHER}|replaces|{OLD}"])


if __name__ == "__main__":
    unittest.main()
