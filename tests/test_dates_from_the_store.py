"""The dates of a row are read from the store of the view; the stored files are asked only for a row that no store holds."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.vcs.git_facts import command_scope  # noqa: E402
from kagkit.application import view_uc  # noqa: E402
from kagkit.domain.model import TABLE_SPECS  # noqa: E402
from scripts._wiring import load_kb_context, make_evidence_adapters, make_vcs_by_kind, make_view  # noqa: E402
from test_fresh_read import GitKBCase  # noqa: E402

NOW = datetime(2100, 1, 1, tzinfo=timezone.utc)


class _DatedCase(GitKBCase):
    codec_name = "sqldump-3"

    def setUp(self) -> None:
        super().setUp()
        env = mock.patch.dict(os.environ, KAG_CACHE_DIR=str(self.tmp / "machine"))
        env.start()
        self.addCleanup(env.stop)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        toml = self.kb / "kb.toml"
        text = toml.read_text(encoding="utf-8").replace('"sqldump"', f'"{self.codec_name}"').replace('cache = "null"', 'cache = "sqlite-cache"')
        toml.write_text(text, encoding="utf-8")
        self.register()

    @contextmanager
    def view(self) -> Iterator[tuple[Any, view_uc.CheckedView]]:
        with command_scope(), tempfile.TemporaryDirectory() as work:
            ctx = load_kb_context(str(self.kb), sources="skip")
            stores, cache, notes = make_view(ctx.cfg, ctx.kb_dir, Path(work))
            view, errors = view_uc.open_view(
                ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir),
                kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache,
            )
            self.assertEqual(errors, [])
            yield ctx, view

    @contextmanager
    def kept_view(self) -> Iterator[tuple[Any, view_uc.CheckedView]]:
        """A view that comes from what the one before it kept: nothing is checked again."""
        with self.view():
            pass
        with mock.patch.object(view_uc, "build_view", side_effect=AssertionError("checked again")), self.view() as found:
            yield found


class DatesFromTheStoreTest(_DatedCase):
    def setUp(self) -> None:
        super().setUp()
        codec, dumps = SqlDumpCodec(self.codec_name), str(self.kb / "dumps")
        rows = codec.read(dumps)
        edge = rows.table("edge")[0]
        others = {edge["src"], edge["dst"]}
        refuted = next(n["id"] for n in rows.table("node") if n["id"] not in others)
        passage = rows.table("chunk")[0]["chunk_id"]
        rows.upsert("chunk_node", {"chunk_id": passage, "node_id": edge["src"], "origin": "agent", "confidence": "heuristic"})
        codec.write(dumps, rows)
        self.ok("review", "add", "--row-key", f"node:{refuted}", "--verdict", "refuted", "--reason", "no such function")
        self.ok("build")
        self.relation = f"edge:{edge['src']}|{edge['rel']}|{edge['dst']}"
        self.link = f"chunk_node:{passage}|{edge['src']}"
        self.refuted = f"node:{refuted}"
        self.keys = [*(k for k in codec.load(dumps).times if k.split(":")[0] in TABLE_SPECS), "node:not.there"]  # a line of the KB is no row
        self.assertLessEqual({self.relation, self.link, self.refuted}, set(self.keys))

    def test_every_row_has_the_dates_of_the_stored_files(self) -> None:
        for how in (self.view, self.kept_view):
            with how() as (ctx, view):
                wanted = ctx.codec.record_dates(str(ctx.dump_dir), self.keys, NOW)
                self.assertTrue(wanted[self.relation].recorded_at)
                self.assertEqual(view_uc.dates_of(view, ctx.codec, str(ctx.dump_dir), self.keys, NOW), wanted)

    def test_a_row_of_the_store_needs_no_stored_file(self) -> None:
        with self.kept_view() as (ctx, view):
            held = list(view.full.row_times(self.keys).rows)
            self.assertLessEqual({self.relation, self.link}, set(held))
            self.assertNotIn(self.refuted, held)
            wanted = ctx.codec.record_dates(str(ctx.dump_dir), held, NOW)
            with mock.patch.object(type(ctx.codec), "record_dates", side_effect=AssertionError("the stored files were read")):
                self.assertEqual(view_uc.dates_of(view, ctx.codec, str(ctx.dump_dir), held, NOW), wanted)

    def test_the_kept_view_holds_no_date(self) -> None:
        with self.view() as (ctx, _):
            lines = ctx.codec.load(str(ctx.dump_dir)).times
        written = {line[at] for of_row in lines.values() for line in of_row for at in ("created_at", "updated_at") if line[at]}
        self.assertTrue(written)
        [kept] = (self.tmp / "machine").rglob("view.json")
        text = kept.read_text(encoding="utf-8")
        meta = json.loads(text)["meta"]
        self.assertNotIn("times", meta)
        self.assertIs(meta["timed"], True)
        self.assertEqual({at for at in written if at in text}, set())


class WikiWithoutTimesTest(_DatedCase):
    codec_name = "sqldump"

    def test_its_rows_have_no_date(self) -> None:
        keys = ["node:not.there"]
        for how in (self.view, self.kept_view):
            with how() as (ctx, view):
                self.assertFalse(view.timed)
                self.assertEqual(view_uc.dates_of(view, ctx.codec, str(ctx.dump_dir), keys, NOW), ctx.codec.record_dates(str(ctx.dump_dir), keys, NOW))


if __name__ == "__main__":
    unittest.main()
