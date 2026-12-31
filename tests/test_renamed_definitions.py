"""A definition that a reader now calls by a longer name takes its rows along: grade, evidence, relations, times."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.call_graph import sites  # noqa: E402
from gungye_wiki.adapters.call_graph.reader import TsFunctionCallReader  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.peer_folder import _moved_ids  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.application.map_write_uc import write_map  # noqa: E402
from gungye_wiki.application.removal_uc import delete_rows, purge_rows  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, promote_row  # noqa: E402
from gungye_wiki.domain.code_map import CallKey, CodeMap, CodePlace, MapCall, MapGap, MapRoute, SourceIndex  # noqa: E402
from gungye_wiki.domain.row_hash import confirmed_problems, latest_verdicts  # noqa: E402
from gungye_wiki.domain.row_time import times_of  # noqa: E402
from scripts import add_source, check, init, promote, review, update  # noqa: E402
from scripts._wiring import make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from tests.test_lsp import HAS_PARSERS  # noqa: E402
from tests.test_map_write import PACK, commit, git  # noqa: E402
from tests.test_peers import run  # noqa: E402
from tests.hashes import read_of, sha_of  # noqa: E402
from tests.living_codec import WikiCodec, read_rows, whole_state  # noqa: E402

FILE = "src/Card.tsx"
CARD = """import { memo } from 'react'
export const Card = memo(() => {
  const save = () => {
    pay()
    send(which)
  }
  save()
})
export const Tile = memo(() => {
  const open = () => {
    pay()
  }
})
function pay() {}
"""
EARLY, LATE = (datetime(2026, 12, day, tzinfo=timezone.utc) for day in (1, 9))


def place(name: str, first: int, last: int, path: str = FILE) -> CodePlace:
    return CodePlace("web", path, name, first, last)


FILE_ITSELF, PAY = place("", 1, 1), place("pay", 14, 14)
SAVE, OPEN_ = place("save", 3, 6), place("open", 10, 12)
CARD_, TILE = place("Card", 2, 8), place("Tile", 9, 13)
CARD_SAVE, TILE_OPEN = place("Card.save", 3, 6), place("Tile.open", 10, 12)


def seen(card: CodePlace, save: CodePlace, open_: CodePlace) -> dict:
    """The same calls, by the names of one reader."""
    return {
        "routes": (MapRoute("web", "POST", "/cards", FILE, 14, 14),),
        "calls": (MapCall("calls", save, PAY, 4, 4, "pay"), MapCall("calls", card, save, 7, 7, "save"),
                  MapCall("calls", open_, PAY, 11, 11, "pay")),
        "gaps": (MapGap(save, 5, 5, "http", "url-dynamic", "requests", CallKey("POST", "", "API"), raw="send", tool="ts@1"),),
    }


BEFORE = seen(FILE_ITSELF, SAVE, OPEN_)
NOW = seen(CARD_, CARD_SAVE, TILE_OPEN)
DEFINED = {("web", FILE): (CARD_, CARD_SAVE, TILE, TILE_OPEN, PAY)}
OLD, NEW = SAVE.node_id, CARD_SAVE.node_id
OLD_CALL, NEW_CALL = (f"edge:{src.node_id}|calls|{dst.node_id}" for src, dst in ((FILE_ITSELF, SAVE), (CARD_, CARD_SAVE)))


class RenamedCase(unittest.TestCase):
    @command_scope()
    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.web, self.kb, self.dumps = root / "web", root / "kb", str(root / "kb" / "dumps")
        self.web.mkdir()
        git(self.web, "init", "-b", "main")
        commit(self.web, {FILE: CARD})
        self.fs, self.clock = LocalFS(ROOT), FixedClock(EARLY)
        self.codec = WikiCodec(clock=self.clock)
        init_kb(self.fs, TomlPackLoader(), self.codec, self.clock, kb_dir=str(self.kb), pack_rel="packs/code-repo",
                pack_abs=str(ROOT / "packs" / "code-repo"))
        self.record("source", {"name": "web", "kind": "code", "location": "../web", "main_branch": "main", "settings_json": "{}"})
        self.write(BEFORE, {("web", FILE): (SAVE, OPEN_, PAY)})

    def record(self, table: str, row: dict, evidence: list | None = None, gap: str = "") -> None:
        done = record_row(self.codec, self.dumps, PACK, faults_of, table, row, evidence, gap_id=gap)
        self.assertTrue(done.ok, done.error)

    @command_scope()
    def write(self, found: dict, defined: dict = DEFINED, dry_run: bool = False):
        index = SourceIndex("web", git(self.web, "rev-parse", "HEAD"), {"tree": "1"}, {"requests": "full", "calls": "full"},
                            called=frozenset(path for _, path in defined) if defined else None)
        done = write_map(self.fs, self.codec, PACK, faults_of, make_vcs_by_kind()["code"], make_evidence_adapters(self.kb)["code"],
                         CodeMap((index,), defined=defined, **found), kb_dir=str(self.kb), dump_dir=self.dumps, dry_run=dry_run)
        self.assertTrue(done.ok, done.errors)
        self.assertEqual(done.refused, ())
        return done

    def approve(self, *keys: str) -> None:
        for key in keys:
            done = add_review_verdict(self.codec, self.clock, self.dumps, PACK, faults_of, row_key=key, expected_sha256=sha_of(self.dumps, key), verdict="pass", reason="read it")
            self.assertTrue(done.ok, done.error)
            done = promote_row(self.codec, self.dumps, PACK, faults_of, key)
            self.assertTrue(done.ok, done.error)

    def rows(self):
        return read_rows(self.codec, self.dumps)

    def grade(self, key: str) -> str | None:
        table, _, rest = key.partition(":")
        row = self.rows().get(table, tuple(rest.split("|")))
        return row["confidence"] if row else None

    def times(self) -> dict[str, str]:
        state = whole_state(self.codec, self.dumps)
        return {k: t["created_at"][:10] for k, t in times_of(state.rows, state.times).items()}


class TestTakenAlong(RenamedCase):
    def test_a_reviewed_function_and_a_reviewed_call_keep_their_grade_and_their_review(self) -> None:
        self.approve(f"node:{OLD}", OLD_CALL, f"edge:{OLD}|calls|{PAY.node_id}")
        self.clock.set(LATE)
        done = self.write(NOW)
        for old, new in ((f"node:{OLD}", f"node:{NEW}"), (OLD_CALL, NEW_CALL),
                         (f"edge:{OLD}|calls|{PAY.node_id}", f"edge:{NEW}|calls|{PAY.node_id}")):
            with self.subTest(new):
                self.assertEqual((self.grade(old), self.grade(new)), (None, "confirmed"))
                self.assertEqual(latest_verdicts(self.rows())[new]["verdict"], "pass")
        self.assertEqual(confirmed_problems(self.rows()), {})
        self.assertEqual((done.deleted, done.lowered), ((f"node:{FILE_ITSELF.node_id}",), ()))
        self.assertEqual(done.renamed, {OLD: NEW, OPEN_.node_id: TILE_OPEN.node_id})

    def test_what_is_renamed_is_as_old_as_before_and_what_is_new_is_new(self) -> None:
        self.clock.set(LATE)
        self.write(NOW)
        times = self.times()
        for key in (f"node:{NEW}", NEW_CALL, f"node:{TILE_OPEN.node_id}", f"edge:{TILE_OPEN.node_id}|calls|{PAY.node_id}"):
            self.assertEqual(times[key], "2026-12-01", key)
        self.assertEqual(times[f"node:{CARD_.node_id}"], "2026-12-09")

    def test_the_words_of_the_tool_say_the_new_name(self) -> None:
        self.approve(f"node:{OLD}")
        self.write(NOW)
        row = self.rows().get("node", (NEW,))
        self.assertEqual((row["label"], row["summary"]), ("Card.save", f"function Card.save in {FILE}"))
        self.assertEqual(json.loads(row["attrs_json"])["symbol"], "Card.save")

    def test_a_relation_that_a_person_filled_in_stays_filled(self) -> None:
        gap = next(n["id"] for n in self.rows().table("node") if n["type"] == "gap")
        edge = {"src": OLD, "rel": "requests", "dst": "route.web/POST /cards", "origin": "agent", "confidence": "heuristic"}
        self.record("edge", edge, gap=gap)
        self.write(NOW)
        key = f"edge:{NEW}|requests|route.web/POST /cards"
        self.assertEqual(self.grade(key), "heuristic")
        gaps = [json.loads(n["attrs_json"]) for n in self.rows().table("node") if n["type"] == "gap"]
        self.assertEqual([(g["from"], g["state"], g["filled_by"]) for g in gaps], [(NEW, "filled", key)])

    def test_a_deleted_function_does_not_come_back_under_its_new_name(self) -> None:
        key = f"node:{OPEN_.node_id}"
        self.assertTrue(delete_rows(self.codec, self.dumps, PACK, self.clock, [key], reason="not ours", apply=True).ok)
        self.write(NOW)
        self.assertIsNone(self.grade(f"node:{TILE_OPEN.node_id}"))
        self.write(NOW)
        self.assertIsNone(self.grade(f"node:{TILE_OPEN.node_id}"))

    def test_a_purged_function_of_which_only_the_name_is_left_does_not_come_back(self) -> None:
        key = f"node:{OPEN_.node_id}"
        self.assertTrue(delete_rows(self.codec, self.dumps, PACK, self.clock, [key], reason="not ours", apply=True).ok)
        done = purge_rows(self.codec, self.dumps, self.clock, [key], apply=True)
        self.assertTrue(done.ok, done)
        self.write(NOW)
        self.assertIsNone(self.grade(f"node:{TILE_OPEN.node_id}"))

    def test_another_knowledge_base_finds_the_item_by_its_old_id(self) -> None:
        self.write(NOW)
        self.assertEqual(_moved_ids(self.kb)(OLD), NEW)

    def test_the_second_time_nothing_changes_and_a_dry_run_writes_nothing(self) -> None:
        files = lambda: {p.relative_to(self.kb): p.read_bytes() for p in self.kb.rglob("*") if p.is_file()}  # noqa: E731
        before = files()
        self.assertEqual(self.write(NOW, dry_run=True).renamed.get(OLD), NEW)
        self.assertEqual(files(), before)
        self.write(NOW)
        after = files()
        self.assertEqual((self.write(NOW).renamed, files()), ({}, after))


class TestLeftAlone(RenamedCase):
    def test_a_function_whose_text_has_changed_too_is_not_taken_for_the_same(self) -> None:
        self.approve(f"node:{OLD}")
        commit(self.web, {FILE: CARD.replace("send(which)", "post(which)")})
        done = self.write(NOW)
        self.assertNotIn(OLD, done.renamed)
        self.assertEqual((self.grade(f"node:{OLD}"), self.grade(f"node:{NEW}")), ("confirmed", "tool-checked"))
        self.assertNotIn(f"node:{NEW}", latest_verdicts(self.rows()))

    def test_a_name_that_is_still_there_keeps_its_rows(self) -> None:
        still = {("web", FILE): (*DEFINED[("web", FILE)], SAVE)}
        self.assertNotIn(OLD, self.write(NOW, still).renamed)

    def test_a_file_that_was_not_read_keeps_its_rows(self) -> None:
        only_routes = {"routes": BEFORE["routes"]}
        self.assertEqual(self.write(only_routes, {}).renamed, {})
        self.assertEqual(self.grade(f"node:{OLD}"), "tool-checked")

    def test_lines_that_moved_are_followed(self) -> None:
        commit(self.web, {FILE: "// a note\n" + CARD})

        def lower(p: CodePlace) -> CodePlace:
            return place(p.qualname, p.line + 1, p.line_end + 1)

        names = [lower(p) for p in (CARD_, CARD_SAVE, TILE, TILE_OPEN, PAY)]
        found = {"calls": (MapCall("calls", names[1], names[4], 5, 5, "pay"), MapCall("calls", names[0], names[1], 8, 8, "save"))}
        done = self.write(found, {("web", FILE): tuple(names)})
        self.assertEqual(done.renamed.get(OLD), NEW)


@unittest.skipUnless(HAS_PARSERS, "needs the tree-sitter parsers")
class TestWholeUpdate(unittest.TestCase):
    def test_the_first_update_by_the_new_reader_moves_reviewed_rows(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shop, kb = root / "shop", ("--kb", str(root / "kb"))
        shop.mkdir()
        git(shop, "init", "-b", "main")
        commit(shop, {"src/Card.tsx": CARD})

        def done(command, *args: str) -> str:
            code, out = run(command, *args, *kb)
            self.assertEqual(code, 0, out)
            return out

        done(init, "--pack", "packs/code-repo")
        config = root / "kb" / "kb.toml"
        config.write_text(config.read_text(encoding="utf-8")
                          + '\n[fallback_ok]\nshop = "a test without a language server"\n', encoding="utf-8")
        done(add_source, "shop", str(shop), "--kind", "code")
        with patch.object(sites, "wrapped", lambda *_: None), patch.object(TsFunctionCallReader, "version", "4"):
            done(update)
        old, new = (f"fn.shop/src/Card.tsx::{name}" for name in ("save", "Card.save"))
        done(review, "add", "--row-key", f"node:{old}", *read_of(root / "kb", f"node:{old}"), "--verdict", "pass", "--reason", "read it")
        done(promote, f"node:{old}")
        self.assertIn(f"renamed {old} -> {new}", done(update))
        rows = WikiCodec().read(str(root / "kb" / "dumps"))
        self.assertIsNone(rows.get("node", (old,)))
        self.assertEqual(rows.get("node", (new,))["confidence"], "confirmed")
        self.assertIn("C9_confirmed_reviewed 1", done(check))


if __name__ == "__main__":
    unittest.main()
