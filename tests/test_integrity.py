"""Stored examples, decisions and the search store after writes."""

import json
import os
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.git_merge import _companion_notes, _refuse_if_purged, _replace_row_from_commit, parse_take_key
from gungye_wiki.application.check_uc import _stored_values
from gungye_wiki.application.db_write_uc import DbFacts, ReadSource, _Drawer, _Merge
from gungye_wiki.application.import_items_uc import _File, _Import
from gungye_wiki.application.words_uc import next_words_review
from gungye_wiki.domain.imported import ImportFile, Item, Names, Place, Review
from gungye_wiki.domain.model import Drift, DriftStatus, DumpState, Rows, Source
from gungye_wiki.domain.redaction import find_values
from scripts import add_source, build, check, delete, ingest, migrate, record, restore, words
from scripts._wiring import load_kb_context
from tests.living_codec import read_rows, write_rows
from tests.test_peers import PeersCase, run
from tests.test_removal import KB, PACK, node, proof, rows_of, verdict


class StoredTemplateTest(unittest.TestCase):
    def test_only_literal_in_a_template(self) -> None:
        prefix = "* 예: name=value|name=value|token="
        for text, safe in ((prefix + "value", True), (prefix + "orchardplum", False), ("username=value|token=value", False),
                           (prefix + "value token=orchardplum", False), ("example: token=value", False),
                           ("* 예: name=value|token=value#orchardplum", False)):
            with self.subTest(text=text):
                rows = Rows({"node": [{**node("a", text), "origin": "extract"}]})
                self.assertEqual(_stored_values(LocalFS(), "unused", rows, []).ok, safe)

    def test_long_line(self) -> None:
        self.assertFalse(find_values("a" * 1048576 + " " + "name=value|" * 30 + "token=value", words=True))


class ExtractionReviewTest(unittest.TestCase):
    def test_only_matching_uncertain_rows_take_a_review(self) -> None:
        line = "orders = []"
        review = Review("reader", "2026-01-01", "pass", "checked definition", line)
        item = Item("a", "module", "orders", Place("app", "orders.py", 1, line), (1, 1), review=review)
        given = ImportFile("catalog", Names(), (item,), ())
        code = mock.Mock()
        code.sources = {"app": Source("app", "code", ".")}
        code.file.return_value = _File([line], {}, {})
        unit = mock.Mock()
        unit.deletions.return_value.keys.return_value = set()
        unit.everything.return_value = Rows({})
        first = _Import(unit, PACK, given, code, "")
        first.items()
        key, proposed = next(iter(first.taken.items()))
        facts = DbFacts(sources={"app": ReadSource("a", {}, {}, {})})
        adapter = mock.Mock()
        drawer = _Drawer(code.sources, facts, adapter, PACK)
        drawer._put("node", proposed.row, [proposed.evidence], exact=False)
        row = drawer.rows[key][1]

        def take(grade: str, entry: Item = item) -> _Import:
            unit.everything.return_value = Rows({"node": [{**row, "confidence": grade}], "evidence": [proposed.evidence]})
            work = _Import(unit, PACK, replace(given, items=(entry,)), code, "")
            work.items()
            work.reviews(True)
            return work

        self.assertEqual(take("tool-checked").outcome().unused[0].why, "already certain from the code")
        self.assertEqual(take("confirmed").outcome().confirmed, 0)
        work = take("heuristic")
        self.assertEqual(work.outcome().confirmed, 1)
        reviewed = work.after()
        self.assertEqual(reviewed.table("node")[0]["confidence"], "confirmed")
        for status in (DriftStatus.SAME, DriftStatus.CHANGED):
            adapter.is_current.return_value = Drift(status)
            merge = _Merge(reviewed, drawer, code.sources, adapter, PACK)
            merge.draw()
            grades = [c.row["confidence"] for c in merge.changes if c.table == "node"]
            self.assertEqual(grades, [] if status == DriftStatus.SAME else ["heuristic"])
        adapter.is_current.return_value = Drift(DriftStatus.SAME)
        drawer.rows[key] = ("node", {**row, "summary": "changed"}, [proposed.evidence])
        changed = _Merge(reviewed, drawer, code.sources, adapter, PACK)
        changed.draw()
        self.assertEqual([c.row["confidence"] for c in changed.changes if c.table == "node"], ["heuristic"])
        for other in (replace(item, summary="different"), replace(item, review=replace(review, saw="orders = {}"))):
            self.assertEqual(take("heuristic", other).outcome().confirmed, 0)


class WikiCase(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(self.tmp), "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache")}))
        kb = self.new_kb("wiki")
        self.args = ("--kb", str(kb))
        self.ctx = load_kb_context(str(kb), sources="skip")
        self.folder = str(self.ctx.dump_dir)
        self.concept = {"key": "fruit", "phrase": "fruit", "confidence": "heuristic"}


class CachedWikiCase(WikiCase):
    def setUp(self) -> None:
        super().setUp()
        docs = self.ctx.kb_dir / "docs"
        docs.mkdir()
        (docs / "trees.md").write_text("# Trees\n\nPears grow here.\n", encoding="utf-8")
        self.ok(add_source, "trees", str(docs), "--kind", "doc", *self.args)
        self.ok(ingest, *self.args)
        self.ok(build, *self.args)

    def fresh(self) -> None:
        code, out = run(check, *self.args)
        self.assertIn("ok C4_store_fresh", out)
        self.assertEqual(code, 0, out)


class RecordStoreTest(CachedWikiCase):
    def test_record(self) -> None:
        self.ok(record, "concept", "--json", json.dumps(self.concept), *self.args)
        self.fresh()


class MigratedStoreTest(CachedWikiCase):
    def new_kb(self, folder: str, *args: str) -> Path:
        kb = self.tmp / folder
        kb.mkdir()
        (kb / "kb.toml").write_text('pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "sqldump-4"\ncache = "sqlite-cache"\n', encoding="utf-8")
        return kb

    def test_format_move_with_stale_store(self) -> None:
        rows = read_rows(self.ctx.codec, self.folder)
        rows.upsert("concept", self.concept)
        self.assertFalse(write_rows(self.ctx.codec, self.folder, rows))
        self.ok(migrate, "--format", *self.args)
        self.assertEqual(load_kb_context(self.args[1], sources="skip").cfg.codec, "sqldump-6")
        self.fresh()


class TermHistoryTest(unittest.TestCase):
    def test_word_of_one_node_with_its_evidence_and_verdict(self) -> None:
        key = "term:pear|say.x"
        term = {"term": "pear", "concept": "say.x", "origin": "agent", "confidence": "heuristic", "evidence": ""}
        kb = KB(rows_of(concept=[{"key": "say.x", "phrase": "fruit", "confidence": "heuristic"}],
                        term=[term], evidence=[proof(key)], review=[verdict(key, 1, "refuted")]))
        evidence = list(kb.rows.table("evidence"))
        kb.delete(key)
        self.assertFalse(any(kb.rows.table(t) for t in ("term", "evidence", "review")))
        kb.restore(key)
        self.assertEqual(kb.rows.table("evidence"), evidence)
        self.assertEqual(kb.rows.table("review"), [verdict(key, 1, "refuted")])
        kb.delete("node:x")
        self.assertFalse(kb.deleted.lost(kb.rows))
        kb.restore("node:x")
        self.assertEqual(kb.rows.table("term"), [term])
        kb.delete(key).delete("node:x")
        cleared = kb.deleted.purge(["node:x"], "2026-07")
        self.assertFalse(cleared.holding(key))


class TermMergeTest(unittest.TestCase):
    def test_take_a_deletion_and_warn_about_the_hidden_word(self) -> None:
        key = "term:pear|fruit"
        table, pk = parse_take_key(key)
        term = {"term": "pear", "concept": "fruit", "origin": "agent", "confidence": "heuristic", "evidence": ""}
        kb = KB(rows_of(term=[term])).delete(key)
        state = DumpState(kb.rows, "", [], deletions=kb.deleted)
        rows, uids = {"term": [term]}, {"term": [42]}
        lines: list[dict] = []
        _replace_row_from_commit(key, table, pk, "abc", state, rows, uids, lines)
        self.assertEqual((rows["term"], uids["term"], lines), ([], [], kb.deleted.lines()))
        self.assertTrue(_companion_notes(Path("."), [(key, table, pk, "abc", state)], rows, lines))
        cleared = kb.deleted.purge([key], "2026-07")
        with self.assertRaisesRegex(ValueError, "purged"):
            _refuse_if_purged(Path("."), key, table, pk, cleared.lines())

    def test_no_old_copy_after_purge(self) -> None:
        kb = KB(rows_of()).delete("node:x")
        lines = kb.deleted.purge(["node:x"], "2026-07").lines()
        key = "term:pear|say.x"
        for name in (key, f"evidence:{key}#1", f"deleted_row:{key}"):
            with self.subTest(name=name):
                table, pk = parse_take_key(name)
                with self.assertRaisesRegex(ValueError, "purged"):
                    _refuse_if_purged(Path("."), name, table, pk, lines)


class JoinedWordTest(unittest.TestCase):
    def test_only_unscoped_review_includes_a_join(self) -> None:
        rows = rows_of(concept=[{"key": "fruit", "phrase": "Fruit", "confidence": "heuristic"}],
                       term=[{"term": "pear", "concept": "fruit", "origin": "agent", "confidence": "heuristic",
                              "evidence": "chosen by reader: 3 rows"}])
        self.assertIsNone(next_words_review(rows, PACK, "x"))
        item = next_words_review(rows, PACK)
        self.assertEqual(item and item.words[0]["row_key"], "term:pear|fruit")


class DecisionsTest(WikiCase):
    def test_decisions(self) -> None:
        answers = self.tmp / "answers.json"
        answers.write_text(json.dumps({"new": [{"key": "pear", "words": ["배", "pear"], "reason": "orchard"}]}), encoding="utf-8")
        self.ok(words, "--answers", str(answers), *self.args)
        decisions = json.loads(self.ok(words, "--decisions", *self.args))
        self.assertEqual(len(decisions), 2)
        out = self.ok(words, "--review", *self.args)
        self.assertNotIn("review none", out)
        waiting = json.loads(out)["words"]
        self.assertEqual({w["word"] for w in waiting}, {d["word"] for d in decisions})
        file = self.tmp / "judgments.json"
        file.write_text(json.dumps([{**w, "verdict": "pass", "reason": "both grow on trees"} for w in waiting]), encoding="utf-8")
        self.ok(words, "--judge", str(file), *self.args)
        self.assertIn("no everyday word", self.refused(words, "--judge", str(file), *self.args))
        self.assertIn("review none", self.ok(words, "--review", *self.args))
        self.assertEqual({d["verdict"] for d in json.loads(self.ok(words, "--decisions", *self.args))}, {"passed"})


class TermRemovalTest(CachedWikiCase):
    def test_one_term(self) -> None:
        self.assertEqual(self.ctx.cfg.codec, "sqldump-6")
        answers = self.tmp / "answers.json"
        answers.write_text(json.dumps({"new": [{"key": "fruit", "words": ["과일", "pear"], "reason": "orchard"}]}), encoding="utf-8")
        self.ok(words, "--answers", str(answers), *self.args)
        key = "term:pear|fruit"

        def keys() -> set[tuple]:
            return set(read_rows(self.ctx.codec, self.folder).by_key("term"))

        before = keys()
        self.assertIn(("pear", "fruit"), before)
        self.ok(delete, key, "--reason", "retired word", "--reinstates", "none", "--apply", *self.args)
        self.assertIn("retired word", self.ok(delete, "--list", *self.args))
        self.assertIn("ok C19_times_and_deletions", self.ok(check, "--gate", "merge", *self.args))
        self.assertEqual(keys(), before - {("pear", "fruit")})
        self.ok(restore, key, "--apply", *self.args)
        self.assertEqual(keys(), before)
        with self.ctx.codec.look(self.folder) as unit:
            self.assertFalse(unit.deletions().lost(unit.everything()))
            self.assertTrue(any(line["restored_at"] for line in unit.deletions().lines()))
        self.ok(delete, key, "--reason", "replaced", "--reinstates", "none", "--apply", *self.args)
        self.ok(delete, key, "--purge", "--apply", *self.args)
        self.assertIn("purged", self.refused(restore, key, "--apply", *self.args))
