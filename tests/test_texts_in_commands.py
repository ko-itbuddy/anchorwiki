"""A computer that lacks the texts of a wiki has them back before a command answers, and one that lacks none does nothing for it."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.vcs.git_facts import forget  # noqa: E402
from kagkit.application import texts_uc, view_uc  # noqa: E402
from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.cut_files import StoredPieces  # noqa: E402
from kagkit.application.ingest_uc import cut_mark  # noqa: E402
from kagkit.application.view_uc import open_view  # noqa: E402
from kagkit.domain.chunking import chunk_markdown_sections  # noqa: E402
from kagkit.domain.model import TABLE_ORDER, Rows  # noqa: E402
from kagkit.domain.personal_data import Settings  # noqa: E402
from scripts import _wiring, answer, fetch, query  # noqa: E402
from tests.test_fresh_read import git  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.test_view_reuse import timeless  # noqa: E402

LIBRARY = ROOT / "examples" / "town-library"
QUESTION = "loan period"


class TwoComputersCase(unittest.TestCase):
    """The folder `a` with a wiki whose files hold no text and with the originals beside it, and `b`, its clone. Each has a cache of its own."""

    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        here = self.home / "a" / "library"
        shutil.copytree(LIBRARY / "regulations", here / "regulations")
        (here / "kb" / "dumps").mkdir(parents=True)
        settings = (LIBRARY / "kb" / "kb.toml").read_text(encoding="utf-8")
        (here / "kb" / "kb.toml").write_text(settings.replace("sqldump-4", "sqldump-5"), encoding="utf-8", newline="\n")
        (here / "kb" / ".gitignore").write_text(".state/\nkb.db*\n", encoding="utf-8", newline="\n")
        self.rows = SqlDumpCodec("sqldump-4").read(str(LIBRARY / "kb" / "dumps"))
        SqlDumpCodec("sqldump-5").write(str(here / "kb" / "dumps"), self.rows)
        git(here, "init", "-q", "-b", "main")
        git(here, "add", "-A")
        git(here, "commit", "-qm", "wiki")

    def clone(self) -> None:
        subprocess.run(["git", "clone", "-q", str(self.home / "a" / "library"), str(self.home / "b" / "library")], check=True)
        git(self.home / "b" / "library", "remote", "remove", "origin")  # a folder of this computer as an address would have to be accepted

    @contextmanager
    def on(self, computer: str) -> Iterator[str]:
        """The wiki of this computer, for the commands in the block."""
        forget()
        with mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(self.home / f"cache-{computer}")}):
            yield str(self.home / computer / "library" / "kb")
            _wiring.close_snapshots()

    def have_all(self) -> None:
        """As on the computer that took the originals in."""
        with self.on("a") as kb:
            ctx = _wiring.load_kb_context(kb, sources="skip")
            ctx.codec.keep_texts(str(ctx.dump_dir), {str(c["chunk_id"]): str(c["text"]) for c in self.rows.table("chunk")})

    def texts(self, kb: str) -> dict[str, Any]:
        ctx = _wiring.load_kb_context(kb, sources="skip")
        with ctx.codec.look(str(ctx.dump_dir), "chunk") as look:
            return {c["chunk_id"]: c["text"] for c in look.find("chunk")}


class TextsInCommandsTest(TwoComputersCase):
    def the_same(self, main: Any, *how: str) -> None:
        def asked(computer: str) -> list[str]:
            with self.on(computer) as kb:
                return [timeless(str(part).replace(str(self.home / computer), "")) for part in run(main, QUESTION, "--kb", kb, *how)]

        self.have_all()
        self.clone()
        first = asked("a")
        self.assertEqual(first[0], "0", first)
        self.assertIn("lib-rules", first[1])
        self.assertEqual(asked("b"), first)

    def test_a_clone_answers_like_the_first_computer(self) -> None:
        self.the_same(answer.main)

    def test_a_clone_finds_what_the_first_computer_finds(self) -> None:
        self.the_same(query.main, "--sync", "always")

    def test_a_clone_has_the_texts_after_its_first_command(self) -> None:
        self.clone()
        with self.on("b") as kb:
            _wiring.load_kb_context(kb)
            self.assertEqual(self.texts(kb), {c["chunk_id"]: c["text"] for c in self.rows.table("chunk")})

    def test_a_wiki_that_lacks_nothing_pays_one_look(self) -> None:
        """Counted: started processes and opened originals, with the wiring and without."""
        self.have_all()

        def count() -> tuple[int, int]:
            started, opened = [], []
            with self.on("a") as kb, mock.patch.object(subprocess.Popen, "__init__", autospec=True, side_effect=_told(started, subprocess.Popen.__init__)), \
                    mock.patch.object(_wiring, "make_evidence_adapters", side_effect=AssertionError("a reader was made")), \
                    mock.patch.object(Path, "read_bytes", autospec=True, side_effect=_told(opened, Path.read_bytes)), \
                    mock.patch.object(Path, "read_text", autospec=True, side_effect=_told(opened, Path.read_text)), \
                    mock.patch.object(texts_uc, "bring_texts", side_effect=AssertionError("texts were looked for")):
                _wiring.load_kb_context(kb)
            return len(started), sum("regulations" in str(args[0]) for args in opened)

        count()  # what one command keeps for the next is there now
        with mock.patch.object(_wiring, "bring_missing_texts"):
            before = count()
        self.assertEqual(count(), before)
        self.assertEqual(before[1], 0)

    def test_a_cache_that_cannot_be_written_is_no_error(self) -> None:
        (self.home / "cache-a").write_text("a file where the folder should be", encoding="utf-8")
        with self.on("a") as kb:
            ctx = _wiring.load_kb_context(kb)
            with ctx.codec.look(str(ctx.dump_dir), "chunk") as look:
                self.assertEqual(look.missing_texts(), [])  # used for this one run

    def test_an_original_that_is_not_here_is_no_error(self) -> None:
        with self.on("a") as kb:
            git(Path(kb).parent, "rm", "-qr", "regulations")
            git(Path(kb).parent, "commit", "-qm", "gone")
            ctx = _wiring.load_kb_context(kb)
            with ctx.codec.look(str(ctx.dump_dir)) as look:
                self.assertEqual(len(look.missing_texts()), len(self.rows.table("chunk")))
                self.assertEqual([(one.source, one.reason) for one in look.texts_tried()], list(ctx.unseen().items()))

    def test_texts_that_cannot_be_kept_are_said_and_no_error(self) -> None:
        with self.on("a") as kb, mock.patch.object(texts_uc, "bring_texts", side_effect=OSError("no room")), mock.patch.object(_wiring, "_warn") as said:
            _wiring.load_kb_context(kb)
        self.assertIn("no room", said.call_args.args[0])

    def test_a_wiki_whose_passages_cannot_be_read_is_loaded(self) -> None:
        """So that the check can say what is wrong with it."""
        with self.on("a") as kb:
            passages = Path(kb) / "dumps" / "chunk.sql"
            passages.write_text(passages.read_text(encoding="utf-8") + "<<<<<<< no line\n", encoding="utf-8")
            with mock.patch.object(texts_uc, "bring_texts", side_effect=AssertionError("texts were looked for")):
                self.assertEqual(str(_wiring.load_kb_context(kb).kb_dir), kb)

    def test_a_fetch_looks_again(self) -> None:
        with self.on("a") as kb, mock.patch.object(fetch, "bring_missing_texts") as brought:
            self.assertEqual(run(fetch.main, "--kb", kb)[0], 0)
        self.assertEqual(brought.call_args.kwargs, {"again": True})

    def test_a_view_without_text_is_not_reused(self) -> None:
        def shown(ctx: _wiring.KBContext) -> set[Any]:
            with tempfile.TemporaryDirectory() as work:
                stores, cache, notes = _wiring.make_view(ctx.cfg, ctx.kb_dir, Path(work))
                view, errors = open_view(
                    ctx.fs, ctx.codec, ctx.clock, ctx.pack, _wiring.make_vcs_by_kind(), _wiring.make_evidence_adapters(ctx.kb_dir),
                    kb_dir=str(ctx.kb_dir), dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache)
                self.assertEqual(errors, [])
                return {row["text"] for row in view.full.load_all().table("chunk")}

        with self.on("a") as kb:
            ctx = _wiring.load_kb_context(kb, sources="skip")
            self.assertEqual(shown(ctx), {None})
            _wiring.bring_missing_texts(ctx)
            self.assertEqual(shown(ctx), {row["text"] for row in self.rows.table("chunk")})
            with mock.patch.object(view_uc, "build_view", side_effect=AssertionError("checked again")):
                self.assertNotIn(None, shown(ctx))  # that one is kept

    def test_a_database_that_was_built_without_the_texts_is_out_of_date(self) -> None:
        with self.on("a") as kb:
            ctx = _wiring.load_kb_context(kb, sources="skip")
            dumps = str(ctx.dump_dir)
            built = build_kb(ctx.codec, ctx.store, ctx.clock, dumps, ctx.pack)
            self.assertEqual((built.ok, ctx.store.fingerprint()), (True, built.fingerprint))
            _wiring.bring_missing_texts(ctx)
            self.assertNotEqual(ctx.store.fingerprint(), built.fingerprint)
            again = build_kb(ctx.codec, ctx.store, ctx.clock, dumps, ctx.pack)
            self.assertEqual((again.fingerprint, ctx.store.fingerprint()), (built.fingerprint, built.fingerprint))

    def test_the_mark_of_a_cut_knows_whether_the_texts_are_here(self) -> None:
        bare = Rows.in_order({t: [{**c, "text": None} for c in self.rows.table(t)] if t == "chunk" else self.rows.table(t) for t in TABLE_ORDER})
        self.assertNotEqual(cut_mark(self.rows, "lib-rules", "x"), cut_mark(bare, "lib-rules", "x"))


    def test_a_document_whose_text_is_not_here_is_read_again(self) -> None:
        text = "# Leave\n\nTwenty five days a year.\n"
        piece = {"source": "s", "locator_json": '{"doc_id":"leave.md"}', "anchor_json": "{}", "parent_id": None}
        pieces = [{**piece, "chunk_id": c.chunk_id, "text": c.text} for c in chunk_markdown_sections("s", "leave.md", text)]
        for there, kept in ((pieces, pieces), ([{**p, "text": None} for p in pieces], [])):
            rows = Rows()
            rows.set_table("chunk", there)
            stored = StoredPieces(rows, Settings(), ("s",))
            stored.__dict__["_hashes"] = {("s", "leave.md"): "same"}
            self.assertEqual(stored.unchanged("s", "leave.md", text, lambda: "same"), kept)


def _told(calls: list[Any], real: Any) -> Any:
    def call(*args: Any, **named: Any) -> Any:
        calls.append(args)
        return real(*args, **named)

    return call


if __name__ == "__main__":
    unittest.main()
