"""One wiki with the packs of several domains."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from itertools import combinations, permutations
from pathlib import Path
from unittest import mock

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS, pack_line, with_packs
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.unit import LivingChange  # noqa: E402
from gungye_wiki.application import kb_packs_uc
from gungye_wiki.application.gateway import apply_gateway_changes, record_row
from gungye_wiki.application.migrate_uc import apply_pending_migrations, check_migrations
from gungye_wiki.domain.model import Change, KBConfig
from gungye_wiki.domain.pack_merge import merge_packs
from gungye_wiki.domain.pack_schema import lint_pack
from gungye_wiki.domain.pack_steps import numbered
from tests.made_tables import make, statements
from gungye_wiki.domain.writer_rules import writer_of
from scripts import add_source, build, init, pack as pack_script, review
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script
from tests.test_removal import AUTHOR
from tests.living_codec import read_rows, write_rows

ROOT = Path(__file__).resolve().parents[1]
SHIPPED = {p.parent.name: p.parent for p in sorted((ROOT / "packs").glob("*/types.toml"))}
TOGETHER = [n for n in SHIPPED if n != "work-log"]  # decisions of the journal are written by a tool alone, those of the others by anyone
LOADER = TomlPackLoader()

TICKET = '{"ticket_key":"SHOP-1","unit_id":"SHOP-1","origin_url":"https://tickets.example.com/SHOP-1"}'


def shipped(*names: str):
    return merge_packs([LOADER.load(str(SHIPPED[n])) for n in names], LOADER.catalogue())


def run(main, *args: str) -> tuple[int, str]:
    code, out, err = run_script(main, *args)
    return code, out + err


def item(name: str, kind: str, attrs: str = "{}") -> dict:
    return {"id": name, "type": kind, "label": name, "summary": "", "attrs_json": attrs, **AUTHOR}


def joined(src: str, rel: str, dst: str) -> dict:
    return {"src": src, "rel": rel, "dst": dst, **AUTHOR}


class Merging(unittest.TestCase):
    def test_one_pack_is_the_same_pack(self) -> None:
        for name in SHIPPED:
            one = LOADER.load(str(SHIPPED[name]))
            made = merge_packs([one], LOADER.catalogue())
            self.assertEqual({k: v for k, v in made.node_types.items() if k != "document"}, dict(one.node_types))
            self.assertEqual({k: v for k, v in made.rels.items() if k != "references"}, {k: v for k, v in one.rels.items() if k != "references"})
            self.assertTrue(all(rel.pairs is None for rel in one.rels.values()))
            self.assertNotIn("vocab_rel_pair", "".join(statements(one)))

    def test_every_pair_of_shipped_packs_and_all_but_the_journal_go_together(self) -> None:
        for names in [*combinations(SHIPPED, 2), tuple(TOGETHER)]:
            if set(names) in ({"work-log", "code-repo"}, {"work-log", "jira-tickets"}):
                continue
            with self.subTest(names):
                self.assertEqual(lint_pack(shipped(*names)), [])

    def test_the_journal_whose_decisions_only_a_tool_writes_is_refused_beside_decisions_of_anyone(self) -> None:
        for other in ("code-repo", "jira-tickets"):
            with self.subTest(other), self.assertRaisesRegex(ValueError, "type 'decision', writer: .*work-log says 'tool'"):
                shipped(other, "work-log")

    def test_inside_one_pack_only_its_own_pairs_count(self) -> None:
        both = shipped(*TOGETHER)
        for name in TOGETHER:
            one = LOADER.load(str(SHIPPED[name]))
            known = [t for t in one.node_types if not t.startswith("ext.")]
            others = [LOADER.load(str(p)) for n, p in SHIPPED.items() if n in TOGETHER and n != name]
            for rel, spec in both.rels.items():
                if rel.startswith("ext."):
                    continue
                for pair in ((a, b) for a in known for b in known if spec.allows(a, b)):
                    here = rel in one.rels and one.rels[rel].allows(*pair)
                    there = any(rel in o.rels and o.rels[rel].allows(*pair) for o in others)
                    self.assertTrue(here or there, (name, rel, pair))

    def test_relations_of_two_packs_are_not_mixed(self) -> None:
        references = shipped("code-repo", "confluence-wiki").rels["references"]
        self.assertTrue(references.allows("column", "column") and references.allows("page", "page"))
        self.assertFalse(references.allows("column", "page") or references.allows("page", "column"))

    def test_roles_join_types_of_two_packs(self) -> None:
        all_five = shipped(*TOGETHER)
        for src, rel, dst in (
            ("ticket", "changes", "function"), ("ticket", "changes", "column"), ("screen", "requests", "route"),
            ("function", "implements", "article"), ("requirement", "specifies", "table"), ("decision", "decides", "screen"),
        ):
            with self.subTest(rel):
                self.assertTrue(all_five.rels[rel].allows(src, dst))
                self.assertEqual(all_five.meaning(rel, src, dst).name, rel)
        self.assertFalse(all_five.rels["blocks"].allows("ticket", "function"))

    def test_only_decisions_replace_each_other_as_decisions(self) -> None:
        self.assertEqual(set(shipped(*TOGETHER).rels["replaces"].pairs), {("decision", "decision")})

    def test_what_only_a_person_refutes_stays_so_beside_other_packs(self) -> None:
        docs, log = (LOADER.load(str(SHIPPED[name])) for name in ("policy-docs", "work-log"))
        for both in (shipped("policy-docs", "work-log"), shipped("work-log", "policy-docs")):
            for of, protected in ((log, True), (docs, False)):
                other = docs if of is log else log
                own = [t for t in of.node_types if t not in other.node_types]
                self.assertTrue(own)
                self.assertEqual({both.person_refutes(t) for t in own}, {protected})
            self.assertTrue(both.person_refutes(None))
        self.assertFalse(docs.person_refutes(None))

    def test_the_order_of_the_list_changes_no_rule(self) -> None:
        names = ("code-repo", "jira-tickets", "ui-design")
        first, *rest = [shipped(*order) for order in permutations(names)]
        for other in rest:
            self.assertEqual({n: r.pairs for n, r in first.rels.items()}, {n: r.pairs for n, r in other.rels.items()})
            self.assertEqual({n: t.fields for n, t in first.node_types.items()}, {n: t.fields for n, t in other.node_types.items()})
            self.assertEqual({n: k.authority for n, k in first.evidence_kinds.items()}, {n: k.authority for n, k in other.evidence_kinds.items()})


class _Own(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def own(self, name: str, types: str, **files: str) -> Path:
        folder = self.tmp / name
        folder.mkdir()
        (folder / "pack.toml").write_text(f'name = "{name}"\nversion = "1"\n', encoding="utf-8")
        (folder / "types.toml").write_text(types, encoding="utf-8")
        for file, text in files.items():
            place = folder / file.replace("__", "/")
            place = place.with_name(place.name + ".toml")
            place.parent.mkdir(exist_ok=True)
            place.write_text(text, encoding="utf-8")
        return folder


class Clashes(_Own):
    def refused(self, *folders: Path) -> str:
        with self.assertRaises(ValueError) as caught:
            merge_packs([LOADER.load(str(f), beside=True) for f in folders], LOADER.catalogue())
        return str(caught.exception)

    def test_what_two_packs_say_differently_is_refused_with_both_names(self) -> None:
        start = '[types.thing]\nlabel_ko = "것"\nfields = { size = "int?" }\n[rels.carries]\nlabel_ko = "나름"\nsrc = ["thing"]\ndst = ["thing"]\n'
        for change, said in (
            (('"int?"', '"text?"'), "type 'thing', field 'size'"),
            (("fields =", 'role = "work"\nfields ='), ""),
            (("fields =", 'writer = "tool"\nfields ='), "type 'thing', writer"),
            (('"나름"', '"옮김"'), "relation 'carries', label_ko"),
            (("src =", 'writer = "tool"\nsrc ='), "relation 'carries', thing -> thing, writer"),
            (("src =", 'way = "two"\nat_src = { ko = "함께", en = "with" }\nsrc ='), "relation 'carries', meaning"),
        ):
            with self.subTest(said or "a role that only one says"):
                for old in ("one", "two"):
                    shutil.rmtree(self.tmp / old, True)
                packs = self.own("one", start), self.own("two", start.replace(*change))
                if said:
                    told = self.refused(*packs)
                    self.assertIn(said, told)
                    self.assertIn("two says", told)
                else:
                    merge_packs([LOADER.load(str(f), beside=True) for f in packs], LOADER.catalogue())

    def test_a_word_rule_for_every_type_means_the_types_of_its_pack(self) -> None:
        rule = '[[rules]]\nkind = "title_words"\nnode_types = ["*"]\n'
        one = self.own("one", '[types.thing]\nlabel_ko = "것"\n', terms=rule)
        two = self.own("two", '[types.shelf]\nlabel_ko = "선반"\n')
        both = merge_packs([LOADER.load(str(f), beside=True) for f in (one, two)], LOADER.catalogue())
        self.assertEqual([r.node_types for r in both.term_rules], [("thing",)])

    def test_a_pack_is_named_once(self) -> None:
        self.assertIn("named once", self.refused(SHIPPED["code-repo"], SHIPPED["code-repo"]))


class InAWiki(_Own):
    def setUp(self) -> None:
        super().setUp()
        self.kb = self.tmp / "kb"
        self.assertEqual(run(init.main, "--kb", str(self.kb), "--pack", "packs/code-repo")[0], 0)

    def dumps(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir() if p.is_file()}

    def add(self, folder: Path | str, *more: str) -> tuple[int, str]:
        return run(pack_script.main, "add", str(folder), "--kb", str(self.kb), *more)

    def opened(self):
        return load_kb_context(str(self.kb), sources="skip")

    def works(self) -> None:
        code, out = run(build.main, "--kb", str(self.kb))
        self.assertEqual(code, 0, out)
        ctx = self.opened()
        self.assertEqual(check_migrations(read_rows(ctx.codec, str(ctx.dump_dir)), ctx.pack), [])

    def test_a_pack_is_added_and_nothing_that_was_stored_changes(self) -> None:
        before = self.dumps()
        code, out = self.add("packs/jira-tickets")
        self.assertEqual(code, 0, out)
        self.assertIn('pack = ["packs/code-repo", "packs/jira-tickets"]', (self.kb / "kb.toml").read_text(encoding="utf-8"))
        for name, text in before.items():
            self.assertLessEqual(set(text.splitlines()), set(self.dumps()[name].splitlines()), name)
        rows = read_rows(self.opened().codec, str(self.kb / "dumps"))
        self.assertEqual({(r["version"], r["pack"]) for r in rows.table("schema_migration")}, {("0001", "code-repo"), ("jira-tickets/0001", "jira-tickets")})
        self.assertIn("pack:jira-tickets/terms.toml", {t["evidence"] for t in rows.table("term")})
        self.works()
        self.assertEqual(self.add("packs/jira-tickets")[0], 1)

    def test_the_list_may_be_turned_round(self) -> None:
        self.add("packs/jira-tickets")
        config = self.kb / "kb.toml"
        config.write_text(with_packs(config.read_text(encoding="utf-8"), ["packs/jira-tickets", "packs/code-repo"]), encoding="utf-8")
        self.works()

    def test_a_stop_at_each_point_leaves_a_wiki_that_opens(self) -> None:
        real = LocalFS.replace_text

        def half(fs, path, text):  # the file is written, and then the computer goes off
            real(fs, path, text)
            raise KeyboardInterrupt

        stops = {
            "before kb.toml": mock.patch.object(LocalFS, "replace_text", side_effect=KeyboardInterrupt),
            "after kb.toml": mock.patch.object(LocalFS, "replace_text", half),
            "before the dumps": mock.patch.object(kb_packs_uc, "apply_pending_migrations", side_effect=KeyboardInterrupt),
        }
        for name, stop in stops.items():
            with self.subTest(name):
                shutil.rmtree(self.kb)
                run(init.main, "--kb", str(self.kb), "--pack", "packs/code-repo")
                with stop, self.assertRaises(KeyboardInterrupt):
                    self.add("packs/jira-tickets")
                self.works()
                rows = read_rows(self.opened().codec, str(self.kb / "dumps"))
                there = "pack:jira-tickets/terms.toml" in {t["evidence"] for t in rows.table("term")}
                self.assertEqual(there, name != "before kb.toml")

    def test_the_refused_work_log_names_the_command_that_writes_into_it(self) -> None:
        config = (self.kb / "kb.toml").read_bytes()
        code, out = self.add("packs/work-log")
        self.assertEqual((code, (self.kb / "kb.toml").read_bytes()), (1, config), out)
        self.assertIn("these packs do not go together", out)
        self.assertRegex(out.splitlines()[-1], r"^The work log is a wiki of its own.*: uv run scripts/log\.py add done ['\"]\[project\] what you did['\"]$")

    def test_what_fails_leaves_kb_toml_as_it_was(self) -> None:
        config, dumps = (self.kb / "kb.toml").read_bytes(), self.dumps()
        with mock.patch.object(LivingChange, "keep", side_effect=OSError(28, "No space left on device")):
            code, out = self.add("packs/jira-tickets")
        self.assertEqual((code, (self.kb / "kb.toml").read_bytes(), self.dumps()), (1, config, dumps), out)

    def test_a_relation_across_two_packs_is_taken_and_a_wrong_one_is_not(self) -> None:
        self.add("packs/jira-tickets")
        ctx = self.opened()
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.set_table("node", [
            item("t", "ticket", TICKET), item("u", "ticket", TICKET), item("f", "function", '{"path":"a.py","symbol":"f"}')])
        good, wrong = ({**joined("t", rel, "f"), "confidence": "heuristic"} for rel in ("changes", "blocks"))
        self.assertEqual([e for e in faults_of(_with(rows, good), ctx.pack) if "Relation" in e], [])
        self.assertIn("no pack joins a 'ticket' to a 'function' with 'blocks'", "".join(faults_of(_with(rows, wrong), ctx.pack)))
        self.assertEqual(writer_of(rows, ctx.pack, "edge", good), "")
        out, result = apply_gateway_changes(rows, [Change("upsert", "edge", good)], ctx.pack, faults_of)
        self.assertTrue(result.ok, result.error)
        self.assertEqual(len(out.table("edge")), 1)

    def test_a_two_way_relation_is_one_row_whichever_end_is_said_first(self) -> None:
        self.add("packs/jira-tickets")
        ctx = self.opened()
        self.assertEqual(ctx.pack.meaning("relates_to", "ticket", "ticket").way, "two")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        for name in "abcd":
            rows.upsert("node", {**item(name, "ticket", TICKET), "confidence": "heuristic"})
        rows.upsert("edge", {**joined("d", "relates_to", "c"), "confidence": "heuristic"})  # stored the other way round
        rows.upsert("source", {"name": "app", "kind": "code", "location": "../app", "main_branch": "main", "settings_json": "{}"})
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        line = {"kind": "code", "source": "app", "locator_json": {"path": "a.py", "line": 1, "line_end": 1},
                "anchor_json": {"commit": "0" * 40, "sha256": "0" * 64}}
        for src, rel, dst in (("b", "relates_to", "a"), ("a", "relates_to", "b"), ("c", "relates_to", "d"), ("b", "blocks", "a")):
            row = {**joined(src, rel, dst), "confidence": "heuristic"}
            done = record_row(ctx.codec, str(ctx.dump_dir), ctx.pack, faults_of, "edge", row, [line])
            self.assertTrue(done.ok, done.error)
        stored = {(e["src"], e["rel"], e["dst"]) for e in read_rows(ctx.codec, str(ctx.dump_dir)).table("edge")}
        self.assertEqual(stored, {("a", "relates_to", "b"), ("d", "relates_to", "c"), ("b", "blocks", "a")})

    def test_the_search_database_refuses_a_pair_that_no_pack_joins(self) -> None:
        merged = shipped("code-repo", "confluence-wiki")
        db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(db.close)
        make(db, merged)
        self.assertGreater(db.execute("SELECT count(*) FROM vocab_rel_pair WHERE rel = 'references'").fetchone()[0], 1)
        self.assertEqual(db.execute("SELECT count(*) FROM vocab_rel_pair WHERE rel = 'references' AND src = 'column' AND dst = 'page'").fetchone()[0], 0)
        questions = re.findall(r"EXISTS \(\s*(SELECT 1 FROM [^)]*vocab_rel_pair[^)]*?)\s*\)", "".join(statements(merged)))
        self.assertEqual(len(questions), 4)
        for asked in questions:
            plan = [row[3] for row in db.execute("EXPLAIN QUERY PLAN " + re.sub(r"NEW\.\w+", "'x'", asked))]
            self.assertTrue(plan and all(step.startswith("SEARCH ") for step in plan), plan)

    def git(self, *words: str) -> tuple[int, str]:
        done = subprocess.run(
            ["git", "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", *words],
            cwd=self.kb, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout + done.stderr

    def two_branches(self) -> str:
        """Two people added a pack each and wrote a fact with it. Gives `kb.toml` as the merge leaves it."""
        self.git("init", "-q", "-b", "main"), self.git("add", "-A"), self.git("commit", "-qm", "start")
        for name, node in (("jira-tickets", item("t", "ticket", TICKET)), ("ui-design", item("s", "screen", '{"unit_id":"s"}'))):
            self.git("checkout", "-q", "-b", name, "main")
            self.assertEqual(self.add(f"packs/{name}")[0], 0)
            ctx = self.opened()
            rows = read_rows(ctx.codec, str(ctx.dump_dir))
            rows.upsert("node", {**node, "confidence": "heuristic"})
            write_rows(ctx.codec, str(ctx.dump_dir), rows)
            self.git("add", "-A"), self.git("commit", "-qm", name)
        code, out = self.git("merge", "jira-tickets")
        self.assertEqual(code, 1, out)
        open_ = self.git("diff", "--name-only", "--diff-filter=U")[1].split()
        self.assertIn("kb.toml", open_)
        for name in open_:  # of the facts a person keeps the lines of both sides
            if name != "kb.toml":
                place = self.kb / name
                lines = place.read_text(encoding="utf-8").splitlines(keepends=True)
                place.write_text("".join(x for x in lines if not x.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8")
        return (self.kb / "kb.toml").read_text(encoding="utf-8")

    def keep(self, text: str, *packs: str) -> None:
        kept = re.sub(r"<<<<<<< .*?>>>>>>> [^\n]*\n", pack_line(packs) + "\n", text, flags=re.DOTALL)
        (self.kb / "kb.toml").write_text(kept, encoding="utf-8")

    def test_two_branches_that_added_a_pack_each_go_together(self) -> None:
        self.keep(self.two_branches(), "packs/code-repo", "packs/ui-design", "packs/jira-tickets")
        self.works()
        rows = read_rows(self.opened().codec, str(self.kb / "dumps"))
        self.assertEqual(sorted(r["version"] for r in rows.table("schema_migration")), ["0001", "jira-tickets/0001", "ui-design/0001"])
        self.assertLessEqual({"pack:jira-tickets/terms.toml", "pack:ui-design/terms.toml"}, {t["evidence"] for t in rows.table("term")})
        self.assertEqual({n["id"] for n in rows.table("node")}, {"s", "t"})
        words = [(t["term"], t["concept"]) for t in rows.table("term")]
        self.assertEqual(len(words), len(set(words)))

    def test_a_pack_that_a_merge_left_out_is_named_and_comes_back(self) -> None:
        self.keep(self.two_branches(), "packs/code-repo", "packs/ui-design")
        before = self.dumps()
        code, out = run(build.main, "--kb", str(self.kb))
        self.assertNotEqual(code, 0)
        self.assertIn("kb.toml does not name the pack 'jira-tickets'", out)
        self.assertNotIn("Traceback", out)
        self.assertEqual(self.dumps(), before)
        code, out = self.add("packs/jira-tickets")
        self.assertEqual(code, 0, out)
        self.works()
        self.assertIn("t", {n["id"] for n in read_rows(self.opened().codec, str(self.kb / "dumps")).table("node")})

    def test_a_row_is_reviewed_with_the_checklist_of_its_pack(self) -> None:
        self.add("packs/jira-tickets")
        ctx = self.opened()
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.set_table("node", [
            {**item("t", "ticket", TICKET), "confidence": "heuristic"},
            {**item("f", "function", '{"path":"a.py","symbol":"f"}'), "confidence": "heuristic"}])
        rows.set_table("edge", [{**joined("t", "changes", "f"), "confidence": "heuristic"}])
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        for key, folder in (("node:t", "jira-tickets"), ("node:f", "code-repo"), ("edge:t|changes|f", "jira-tickets")):
            code, out = run(review.main, "next", "--kb", str(self.kb), "--row-key", key)
            self.assertEqual(code, 0, out)
            told = json.loads(out)
            self.assertEqual(Path(told["checklist"]), SHIPPED[folder] / "reviewer.md")
            self.assertEqual("direction" in told, key.startswith("edge:"))
        self.assertIn("src t, dst f: the work src changes dst", told["direction"])

    def test_confirmed_facts_are_named_before_a_pack_lowers_them(self) -> None:
        own = self.own(
            "sizes", '[types.module]\nlabel_ko = "모듈"\nfields = { path = "text", size = "text?" }\n',
            migrations__0001_size='description = "size"\n[[steps]]\nop = "add_field"\ntype = "module"\nfield = "size"\ndefault = "small"\n')
        ctx = self.opened()
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.set_table("node", [{**item("m", "module", '{"path":"m.py"}'), "confidence": "confirmed"}])
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        before = self.dumps(), (self.kb / "kb.toml").read_bytes()
        code, out = self.add(own)
        self.assertEqual(code, 1)
        self.assertIn("module (1)", out)
        self.assertIn("--apply", out)
        self.assertEqual((self.dumps(), (self.kb / "kb.toml").read_bytes()), before)
        code, out = self.add(own, "--apply")
        self.assertEqual(code, 0, out)
        self.works()

    def test_a_source_that_the_wiki_has_no_pack_for_names_one(self) -> None:
        (self.tmp / "tickets").mkdir()
        words = ("tickets", str(self.tmp / "tickets"), "--kind", "design", "--kb", str(self.kb))
        code, out = run(add_source.main, *words)
        self.assertEqual(code, 1)
        self.assertIn("packs/jira-tickets", out)
        self.assertIn("scripts/pack.py add", out)
        self.assertEqual(self.add("packs/jira-tickets")[0], 0)
        self.assertEqual(run(add_source.main, *words)[0], 0)

    def test_a_wiki_with_one_pack_names_its_checklist(self) -> None:
        ctx = self.opened()
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        rows.set_table("node", [{**item("m", "module", '{"path":"m.py"}'), "confidence": "heuristic"}])
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        told = json.loads(run(review.main, "next", "--kb", str(self.kb))[1])
        self.assertEqual(Path(told["checklist"]), SHIPPED["code-repo"] / "reviewer.md")

    def test_a_small_pack_needs_two_files(self) -> None:
        own = self.own("places", '[types.shelf]\nlabel_ko = "선반"\nrole = "data"\n')
        code, out = self.add(own)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.opened().pack.rels["reads"].allows("function", "shelf"))
        self.works()

    def remove(self, name: str) -> tuple[int, str]:
        return run(pack_script.main, "remove", name, "--kb", str(self.kb))

    def test_a_pack_goes_only_when_no_fact_needs_it(self) -> None:
        self.add("packs/jira-tickets")
        ctx = self.opened()
        empty = read_rows(ctx.codec, str(ctx.dump_dir))
        rows = empty.copy()
        rows.upsert("node", {**item("t", "ticket", TICKET), "confidence": "heuristic"})
        write_rows(ctx.codec, str(ctx.dump_dir), rows)
        before = self.dumps(), (self.kb / "kb.toml").read_bytes()
        code, out = self.remove("jira-tickets")
        self.assertEqual(code, 1)
        self.assertIn("Row t: 'ticket' is no type", out)
        self.assertEqual((self.dumps(), (self.kb / "kb.toml").read_bytes()), before)
        self.assertEqual(self.remove("no-such")[0], 1)
        write_rows(ctx.codec, str(ctx.dump_dir), empty)
        code, out = self.remove("jira-tickets")
        self.assertEqual(code, 0, out)
        self.assertIn('pack = "packs/code-repo"\n', (self.kb / "kb.toml").read_text(encoding="utf-8"))
        self.works()
        self.assertEqual(self.remove("code-repo")[0], 1)  # the only one

    def test_the_first_pack_may_go_and_come_back(self) -> None:
        self.add("packs/jira-tickets")
        for step in (lambda: self.remove("code-repo"), lambda: self.add("packs/code-repo")):
            code, out = step()
            self.assertEqual(code, 0, out)
            self.works()

    def test_a_removal_that_is_stopped_leaves_a_wiki_that_opens(self) -> None:
        self.add("packs/jira-tickets")
        with mock.patch.object(LocalFS, "replace_text", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            self.remove("jira-tickets")
        self.works()
        self.assertEqual(len(self.opened().pack.parts), 2)

    def test_nothing_is_written_when_packs_clash(self) -> None:
        own = self.own("other", '[types.module]\nlabel_ko = "모듈"\nfields = { path = "int" }\n')
        before = self.dumps(), (self.kb / "kb.toml").read_bytes()
        code, out = self.add(own)
        self.assertEqual(code, 1)
        self.assertIn("type 'module', field 'path'", out)
        self.assertNotIn("Traceback", out)
        self.assertEqual((self.dumps(), (self.kb / "kb.toml").read_bytes()), before)


def _with(rows, edge):
    made = rows.copy()
    made.upsert("edge", edge)
    return made


class Settings(unittest.TestCase):
    def test_kb_toml_keeps_every_other_character(self) -> None:
        text = '# mine\npack = "packs/code-repo"   # the first\nstore = "sqlite"\n\n[kb]\nname = "pack = 1"\n'
        self.assertEqual(with_packs(text, ["a", "b"]), text.replace('"packs/code-repo"', '["a", "b"]'))
        with self.assertRaisesRegex(ValueError, "write this yourself"):
            with_packs('"pack" = "a"\n', ["a", "b"])

    def test_one_pack_is_written_as_every_version_reads_it(self) -> None:
        self.assertEqual(pack_line(KBConfig(pack="packs/code-repo").pack), 'pack = "packs/code-repo"')

    def test_the_numbers_belong_to_the_pack_that_was_recorded(self) -> None:
        both = shipped("jira-tickets", "code-repo")
        self.assertEqual(list(numbered(both, ())), ["0001", "code-repo/0001"])
        self.assertEqual(list(numbered(both, [{"version": "0001", "pack": "code-repo", "sha256": ""}])), ["jira-tickets/0001", "0001"])
        code = both.parts[1].migrations[0]  # recorded under a name that the pack no longer has
        self.assertEqual(list(numbered(both, [{"version": "0001", "pack": "old-name", "sha256": code.sha256}])), ["jira-tickets/0001", "0001"])


if __name__ == "__main__":
    unittest.main()
