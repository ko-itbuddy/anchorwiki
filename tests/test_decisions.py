"""Decisions: open ones are no facts, a replaced one never comes back unnoticed, conflicts are shown."""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tests.living_codec import WikiCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application import seed_uc  # noqa: E402
from kagkit.application.gateway import apply_gateway_changes  # noqa: E402
from kagkit.domain.alignment import judge_each  # noqa: E402
from kagkit.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from kagkit.domain.decision import arranged, back_in_force, describe, doubts, is_open, lost_originals, older_notes, standing, stored_problems, write_problem  # noqa: E402
from kagkit.domain.model import Change, Rows  # noqa: E402
from kagkit.domain.pack_schema import lint_pack  # noqa: E402
from scripts import add_source, answer, build, check, fetch, ingest, init, query, record, review, words  # noqa: E402
from tests.test_map_kb import run  # noqa: E402
from tests.effort import must_end  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
OLD, NEW, NEWEST, OTHER, WAITS = (f"decision.{n}" for n in ("seven", "fourteen", "thirty", "ten", "gift"))
MINUTES = {
    "seven": "The refund window is seven days.", "fourteen": "The refund window is fourteen days.",
    "thirty": "The refund window is thirty days.",
}


def decision(name: str, **attrs: str) -> dict:
    return {
        "id": name, "type": "decision", "label": attrs.pop("label", name), "summary": attrs.pop("summary", ""),
        "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic",
    }


def valid(name: str, day: str, **more: str) -> dict:
    return decision(name, state="valid", decided_on=day, decided_by="product owner", **more)


def link(src: str, dst: str, rel: str = "replaces") -> dict:
    return {"src": src, "rel": rel, "dst": dst, "origin": "agent", "confidence": "heuristic"}


class StandingTest(unittest.TestCase):
    """The rules on rows alone."""

    def rows(self, *nodes: dict, edges: tuple[dict, ...] = ()) -> Rows:
        rows, done = apply_gateway_changes(
            Rows.empty(), [Change("upsert", "node", n) for n in nodes] + [Change("upsert", "edge", e) for e in edges], PACK, faults_of)
        self.assertTrue(done.ok, done.error)
        return rows

    def chain(self) -> Rows:
        return self.rows(
            valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), valid(NEWEST, "2026-03-05"),
            edges=(link(NEW, OLD), link(NEWEST, NEW)))

    def test_a_chain_leads_to_the_newest(self) -> None:
        known = standing(self.chain(), PACK)
        self.assertEqual({i: k["state"] for i, k in known.items()}, {OLD: "replaced", NEW: "replaced", NEWEST: "valid"})
        self.assertEqual((known[OLD]["replaced_by"], known[OLD]["way"]), (NEWEST, [NEW, NEWEST]))

    def test_trouble_with_the_newest_does_not_bring_the_old_one_back(self) -> None:
        for given, said in (
            ({"refuted": {f"node:{NEWEST}"}}, "refuted"),
            ({"changed": {f"node:{NEWEST}": "quote changed"}}, "quote changed"),
            ({"changed": {f"edge:{NEWEST}|replaces|{NEW}": "quote changed"}}, "quote changed"),
        ):
            with self.subTest(said):
                known = standing(self.chain(), PACK, **given)
                self.assertEqual([(known[i]["state"], known[i]["newest_problem"]) for i in (OLD, NEW)], [("replaced", said)] * 2)

    def test_a_refuted_replacement_does_not_count(self) -> None:
        known = standing(self.chain(), PACK, refuted={f"edge:{NEWEST}|replaces|{NEW}"})
        self.assertEqual((known[NEW]["state"], known[OLD]["replaced_by"]), ("valid", NEW))

    def test_what_a_deletion_brings_back_into_force_is_named(self) -> None:
        rows = Rows()
        for i, name in enumerate((OLD, NEW, NEWEST)):
            rows.upsert("node", valid(name, f"2026-0{i + 1}-05"))
        rows.upsert("edge", link(NEW, OLD))
        rows.upsert("edge", link(NEWEST, NEW))
        for keys, back in (
            ([f"node:{NEWEST}"], [NEW]), ([f"edge:{NEWEST}|replaces|{NEW}"], [NEW]), ([f"node:{NEW}"], [OLD]),
            ([f"node:{NEWEST}", f"node:{NEW}"], [OLD]), ([f"node:{OLD}"], []), ([], []),
        ):
            with self.subTest(keys):
                self.assertEqual(back_in_force(rows, PACK, keys), back)
        self.assertEqual(len(rows.table("edge")), 2)

    def test_a_circle_or_an_open_successor_replaces_nothing(self) -> None:
        circle = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), edges=(link(NEW, OLD), link(OLD, NEW)))
        known = standing(circle, PACK)
        self.assertEqual([(known[i]["state"], known[i]["conflicts_with"]) for i in (OLD, NEW)], [("valid", [NEW]), ("valid", [OLD])])
        self.assertEqual(sum("circle" in p for p in stored_problems(circle, PACK)[0]), 2)
        waits = decision(NEW, state="open", question="q", owner="lead", default="none")
        early = self.rows(valid(OLD, "2026-01-05"), waits, edges=(link(NEW, OLD),))
        self.assertEqual(standing(early, PACK)[OLD]["state"], "valid")
        self.assertTrue(is_open(standing(early, PACK)[NEW]))
        self.assertTrue(any("only a valid decision" in p for p in stored_problems(early, PACK)[0]))

    def part(self, **given) -> Rows:
        return self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05", changed="the window, not who pays"),
                         edges=(link(NEW, OLD, "amends"),), **given)

    def test_a_changed_part_is_said_at_both_ends_and_the_rest_holds(self) -> None:
        known = standing(self.part(), PACK)
        self.assertEqual([known[i]["state"] for i in (OLD, NEW)], ["valid", "valid"])
        self.assertIn(f"[partly changed by {NEW}: the window, not who pays; the rest still holds]", describe(known[OLD]))
        self.assertIn(f"[changes a part of {OLD}: the window, not who pays]", describe(known[NEW]))
        self.assertTrue(any(OLD in w and NEW in w and "나머지는" in w for w in doubts([OLD], known)))
        self.assertEqual(arranged([OLD], known, {OLD, NEW}), [OLD, NEW])
        self.assertEqual([p for p in stored_problems(self.part(), PACK)[0] if p.startswith("edge:")], [])  # the rows here quote nothing

    def test_a_change_of_a_part_that_review_refuted_is_not_told(self) -> None:
        known = standing(self.part(), PACK, refuted={f"edge:{NEW}|amends|{OLD}"})
        self.assertNotIn("changed", describe(known[OLD]))
        doubted = standing(self.part(), PACK, refuted={f"node:{NEW}"})
        self.assertIn("review refuted it", describe(doubted[OLD]))

    def test_what_a_change_of_a_part_may_not_be(self) -> None:
        said = valid(NEW, "2026-02-05", changed="the window")
        for rows, problem in (
            (self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), edges=(link(NEW, OLD, "amends"),)), '"changed"'),
            (self.rows(valid(OLD, "2026-01-05"), decision(NEW, state="open", question="q", owner="lead", default="none", changed="x"),
                       edges=(link(NEW, OLD, "amends"),)), "only a valid decision"),
            (self.rows(valid(OLD, "2026-01-05", changed="y"), said, edges=(link(NEW, OLD, "amends"), link(OLD, NEW, "amends"))), "circle"),
            (self.rows(valid(OLD, "2026-01-05"), said, edges=(link(NEW, OLD, "amends"), link(NEW, OLD))), "whole or a part"),
        ):
            with self.subTest(problem):
                self.assertTrue(any(problem in p for p in stored_problems(rows, PACK)[0]), stored_problems(rows, PACK))

    def test_a_write_that_would_change_a_part_wrongly_is_refused(self) -> None:
        silent = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"))
        self.assertIn('"changed"', write_problem(silent, PACK, "edge", link(NEW, OLD, "amends"), True))
        said = self.part()
        self.assertEqual(write_problem(said, PACK, "edge", link(NEW, OLD, "amends"), True), "")
        both = self.rows(valid(OLD, "2026-01-05", changed="y"), valid(NEW, "2026-02-05", changed="x"), edges=(link(NEW, OLD, "amends"),))
        self.assertIn("circle", write_problem(both, PACK, "edge", link(OLD, NEW, "amends"), True))
        self.assertIn("whole or a part", write_problem(said, PACK, "edge", link(NEW, OLD), True))
        self.assertIn('"changed"', write_problem(said, PACK, "node", valid(NEW, "2026-02-05"), True))

    def test_older_decisions_that_a_new_one_may_concern_are_shown_five_at_most(self) -> None:
        many = [f"decision.d{n}" for n in range(7)]
        rows = self.rows(valid(OLD, "2026-01-05", label="seven"), valid(NEW, "2026-02-05"), *(valid(i, "2026-01-01") for i in many),
                         edges=(link(NEW, OLD),))
        said = older_notes(rows, PACK, OTHER, [OTHER, OLD, "module.x", *many])
        self.assertEqual([i for i in (OTHER, OLD, "module.x", *many) if any(line.startswith(f"  {i} ") for line in said)], many[:5])
        for word in ("may concern", '"rel": "replaces"', '"rel": "amends"', '"changed"', "Nothing is linked by itself"):
            self.assertIn(word, "\n".join(said))
        self.assertEqual(older_notes(rows, PACK, OTHER, [OTHER, OLD]), [])

    def test_what_a_decision_in_force_points_to_and_is_gone_is_named_with_it(self) -> None:
        rule = {"id": "module.pay", "type": "module", "label": "pay", "summary": "", "attrs_json": json.dumps({"path": "pay.py"}), "origin": "agent", "confidence": "heuristic"}
        rows = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), valid(OTHER, "2026-02-05"), rule,
                         edges=(link(NEW, OLD), link(OTHER, "module.pay", "decides")))
        gone = {f"node:{OLD}": "minutes:seven.md", f"node:{NEW}": "minutes:fourteen.md", "node:module.pay": "api:pay.py"}
        self.assertEqual(lost_originals(rows, PACK, gone), [  # the replaced one holds no longer, so it is not named
            f"{NEW}: what it cites is not there any more: minutes:fourteen.md",
            f"{OTHER}: what it cites is not there any more: api:pay.py",
        ])
        self.assertEqual(lost_originals(rows, PACK, {}), [])

    def test_where_the_ways_part_every_end_is_named(self) -> None:
        nodes = (valid(OLD, "2026-01-05"), valid(NEW, "2026-02-01"), valid(OTHER, "2026-01-15"), valid(NEWEST, "2026-04-01"))
        rows = self.rows(*nodes, edges=(link(NEW, OLD), link(OTHER, OLD), link(NEWEST, OTHER)))
        known = standing(rows, PACK)
        self.assertEqual((known[OLD]["replaced_by"], known[OLD]["way"], known[OLD]["conflicts_with"]), (NEWEST, [OTHER, NEWEST], [NEW]))
        self.assertEqual((known[NEW]["conflicts_with"], known[NEWEST]["conflicts_with"], known[OTHER]["conflicts_with"]), ([NEWEST], [NEW], []))

    def test_an_earlier_successor_does_not_silently_take_the_place(self) -> None:
        rows = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-01"), valid(OTHER, "2026-03-01"), edges=(link(NEW, OLD), link(OTHER, OLD)))
        for given, said in (({"refuted": {f"node:{OTHER}"}}, "refuted"), ({"changed": {f"node:{OTHER}": "quote changed"}}, "quote changed")):
            with self.subTest(said):
                known = standing(rows, PACK, **given)
                self.assertEqual((known[OLD]["replaced_by"], known[OLD]["newest_problem"]), (OTHER, said))
                self.assertEqual((known[NEW]["state"], known[NEW]["conflicts_with"]), ("valid", [OTHER]))
                self.assertTrue(any(NEW in w and OTHER in w for w in doubts([NEW], known)))

    def test_trouble_on_the_way_is_named(self) -> None:
        known = standing(self.chain(), PACK, changed={f"edge:{NEW}|replaces|{OLD}": "quote changed"})
        self.assertEqual((known[OLD]["replaced_by"], known[OLD]["newest_problem"], known[OLD]["problem_at"]), (NEWEST, "quote changed", NEW))
        self.assertEqual(known[NEW]["newest_problem"], "")
        self.assertIn(f"the quote of {NEW} has changed", describe(known[OLD]))

    def test_the_same_subject_goes_on_with_the_successor(self) -> None:
        nodes = (valid(OLD, "2026-01-05"), valid(NEW, "2026-02-01"), valid(OTHER, "2026-01-15"))
        known = standing(self.rows(*nodes, edges=(link(OTHER, OLD, "same_subject"), link(NEW, OLD))), PACK)
        self.assertEqual((known[NEW]["conflicts_with"], known[OTHER]["conflicts_with"]), ([OTHER], [NEW]))
        settled = standing(self.rows(*nodes, edges=(link(OTHER, OLD, "same_subject"), link(NEW, OLD), link(NEW, OTHER))), PACK)
        self.assertEqual([k["conflicts_with"] for k in settled.values()], [[], [], []])

    def test_two_circles_have_nothing_to_do_with_each_other(self) -> None:
        a, b, c, d, x = (f"decision.{n}" for n in "abcdx")
        nodes = [valid(n, "2026-01-05") for n in (a, b, c, d, x)]
        edges = (link(a, b), link(b, a), link(c, d), link(d, c), link(x, a), link(c, x))
        known = standing(self.rows(*nodes, edges=edges), PACK)
        self.assertEqual({i: k["conflicts_with"] for i, k in known.items()}, {a: [], b: [c], c: [b, d], d: [c], x: []})
        self.assertEqual((known[x]["state"], known[x]["replaced_by"], known[a]["replaced_by"]), ("replaced", c, c))

    def test_a_long_chain_ends_at_its_newest(self) -> None:
        names = [f"decision.n{i:04}" for i in range(1001)]  # more than Python calls itself
        rows = Rows.empty()
        rows.set_table("node", [valid(n, "2026-01-05") for n in names])
        rows.set_table("edge", [link(b, a) for a, b in zip(names, names[1:])])
        with must_end("a chain of 1001 decisions"):
            known = standing(rows, PACK)
        self.assertEqual((known[names[0]]["replaced_by"], len(known[names[0]]["way"])), (names[-1], 1000))

    def test_rows_from_before_have_no_state(self) -> None:
        rows = self.rows(decision(OLD))
        self.assertEqual(standing(rows, PACK)[OLD]["state"], "not recorded")
        self.assertEqual(stored_problems(rows, PACK), ([], [f"node:{OLD}: state not recorded"], 1))

    def test_the_pack_is_checked(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for old, new, said in (
                ('role = "replaces"', 'role = "replace"', "invalid role 'replace'"),
                ('decided_on = "date?"', 'decided_on = "text?"', 'decided_on = "date?"'),
                ('src = ["option"]\ndst = ["decision"]', 'src = ["option"]\ndst = ["decision"]\nrole = "replaces"', "may only join"),
            ):
                with self.subTest(said):
                    target = Path(folder) / str(len(os.listdir(folder)))
                    shutil.copytree(ROOT / "packs" / "code-repo", target)
                    types = target / "types.toml"
                    text = types.read_text(encoding="utf-8")
                    self.assertIn(old, text)
                    types.write_text(text.replace(old, new), encoding="utf-8")
                    self.assertTrue(any(said in e for e in lint_pack(TomlPackLoader().load(str(target)))))


class DecisionKbTest(unittest.TestCase):
    """The commands, on invented minutes, a document and a chat note."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.enterClassContext(mock.patch.dict(os.environ, KAG_CACHE_DIR=str(cls.root / "cache")))

    def setUp(self) -> None:
        self.home = Path(tempfile.mkdtemp(dir=self.root))
        self.kb = self.home / "kb"
        texts = {
            "minutes": {f"{k}.md": f"# {k}\n\n## Refunds\n\n{v}\n" for k, v in MINUTES.items()},
            "chat": {"ten.md": "# ten\n\n## Refunds\n\nThe refund window is ten days, I think.\n",
                     "gift.md": "# gift\n\n## Gift cards\n\nWho pays the gift card fee is not decided.\n"},
        }
        self.ok(init, "--pack", str(ROOT / "packs" / "code-repo"))
        for name, kind in (("minutes", "minutes"), ("chat", "note")):
            (self.home / name).mkdir()
            for file, text in texts[name].items():
                (self.home / name / file).write_text(text, encoding="utf-8")
            self.ok(add_source, name, str(self.home / name), "--kind", kind)
        self.ok(fetch)
        self.ok(ingest)

    def ok(self, script, *args: str) -> str:
        done = run(script.main, *args, "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        return done[1]

    def refused(self, said: str, row: dict, table: str = "node", quote: str = "") -> None:
        done = run(record.main, table, "--json", json.dumps(row), *self.quote(quote), "--kb", str(self.kb))
        self.assertEqual(done[0], 1, done)
        self.assertIn(said, done[2])

    def quote(self, word: str) -> tuple[str, ...]:
        if not word:
            return ()
        chunks = WikiCodec().read(str(self.kb / "dumps")).table("chunk")
        chunk = next(c for c in chunks if word in c["text"] and json.loads(c["locator_json"])["section"] != "root")
        kind = {"minutes": "minutes", "chat": "note"}[chunk["source"]]
        return ("--evidence", json.dumps({"kind": kind, **{k: chunk[k] for k in ("source", "locator_json", "anchor_json")}}))

    def add(self, row: dict, quote: str = "", table: str = "node") -> str:
        return self.ok(record, table, "--json", json.dumps(row), *self.quote(quote))

    def window(self, name: str, word: str, day: str) -> None:
        self.add(valid(name, day, label=f"refund window {word} days"), word)

    def waits(self, default: str = "none") -> None:
        self.add(decision(WAITS, label="gift card fee", state="open", question="Who pays the gift card fee?",
                          owner="finance lead", default=default), "gift card fee")

    def packet(self, question: str, *more: str) -> dict:
        return json.loads(self.ok(answer, question, "--format", "json", *more))

    def test_a_part_is_recorded_with_what_it_changes_and_shown_with_the_old_one(self) -> None:
        self.window(OLD, "seven", "2026-01-05")
        self.window(NEW, "fourteen", "2026-02-05")
        self.refused('"changed"', link(NEW, OLD, "amends"), "edge", "fourteen")
        self.add(valid(NEW, "2026-02-05", label="refund window fourteen days", changed="the number of days"), "fourteen")
        self.add(link(NEW, OLD, "amends"), "fourteen", "edge")
        self.refused("whole or a part", link(NEW, OLD), "edge", "fourteen")
        self.refused('"changed"', valid(NEW, "2026-02-05", label="refund window fourteen days"), quote="fourteen")
        self.ok(build)
        facts = {f["id"]: f for f in self.packet("refund window seven days")["facts"]}
        self.assertEqual(facts[OLD]["decision"]["amended_by"], [{"by": NEW, "changed": "the number of days", "problem": ""}])
        self.assertIn(f"partly changed by {NEW}: the number of days", self.ok(query, "refund window seven days"))

    def test_a_new_decision_is_saved_with_the_older_ones_it_may_concern_shown_first(self) -> None:
        self.window(OLD, "seven", "2026-01-05")
        self.ok(build)
        said = self.add(valid(NEW, "2026-02-05", label="refund window fourteen days"), "fourteen")
        self.assertLess(said.index(f"  {OLD} "), said.index("ok record node"))
        edges = WikiCodec().read(str(self.kb / "dumps")).table("edge")
        self.assertEqual([e for e in edges if e["rel"] in ("replaces", "amends")], [])  # nothing is linked by itself

    def test_check_names_the_decision_and_the_file_that_is_gone(self) -> None:
        self.window(OLD, "seven", "2026-01-05")
        self.ok(build)
        (self.home / "minutes" / "seven.md").unlink()  # a file that setUp made
        self.ok(fetch)
        self.ok(ingest)
        done = run(check.main, "--kb", str(self.kb))
        self.assertIn(f"{OLD}: what it cites is not there any more: minutes:seven.md", done[1] + done[2])

    def replaced(self) -> None:
        self.window(OLD, "seven", "2026-01-05")
        self.window(NEW, "fourteen", "2026-02-05")
        self.add(link(NEW, OLD), "fourteen", "edge")

    def test_what_is_missing_is_refused_with_its_name(self) -> None:
        self.refused('write "none" as the default', decision(WAITS, state="open", question="q", owner="finance lead"))
        self.refused("needs: question, owner", decision(WAITS, state="open", default="none"))
        self.refused("a quote from a registered source", valid(OLD, "2026-01-05"))
        self.refused("needs: decided_on, decided_by", decision(OLD, state="valid"), quote="seven")
        self.refused("'replaced' is not stored", decision(OLD, state="replaced"), quote="seven")
        self.refused("is 'open' or 'valid', not ''", decision(OLD), quote="seven")
        self.replaced()
        self.refused("in a circle", link(OLD, NEW), "edge")
        self.waits()
        self.refused("only a valid decision replaces", link(WAITS, OLD), "edge")
        self.refused("an open decision replaces nothing", decision(NEW, state="open", question="q", owner="o", default="none"))

    def test_a_section_of_a_document_is_cited_by_its_name(self) -> None:
        row = json.dumps(valid(OLD, "2026-01-05"))
        self.ok(record, "node", "--json", row, "--evidence", "minutes:seven.md:Refunds")
        rows = WikiCodec().read(str(self.kb / "dumps"))
        own, = (e for e in rows.table("evidence") if e["row_key"] == f"node:{OLD}")
        chunk = next(c for c in rows.table("chunk") if "seven" in c["text"])
        self.assertEqual((own["kind"], own["locator_json"], own["anchor_json"]), ("minutes", chunk["locator_json"], chunk["anchor_json"]))
        for heading in ("Refunds#1", "Refunds #1", " Refunds "):
            self.ok(record, "node", "--json", row, "--evidence", f"minutes:seven.md:{heading}")
        done = run(record.main, "node", "--json", row, "--evidence", "minutes:seven.md:Nothing", "--kb", str(self.kb))
        self.assertEqual((done[0], "cannot cite minutes:seven.md" in done[2]), (2, True), done)

    def test_an_address_is_warned_about_and_a_role_is_not(self) -> None:
        row = valid(OLD, "2026-01-05")
        self.assertNotIn("note", self.add(row, "seven"))
        attrs = json.dumps({**json.loads(row["attrs_json"]), "decided_by": "someone@example.com"})
        self.assertIn("decided_by looks like an e-mail address", self.add({**row, "attrs_json": attrs}, "seven"))
        self.ok(build)
        self.assertIn("WARN C17_decisions", run(check.main, "--kb", str(self.kb))[1])

    def test_the_successor_comes_first_even_when_only_the_old_one_fits(self) -> None:
        self.replaced()
        for question in ("refund window", "seven"):
            with self.subTest(question):
                packet = self.packet(question)
                ids = [f["id"] for f in packet["facts"] if f["type"] == "decision"]
                self.assertEqual(ids, [NEW, OLD])
                self.assertEqual([f["decision"]["state"] for f in packet["facts"] if f["type"] == "decision"], ["valid", "replaced"])
                self.assertEqual(packet["result"], "found")
                shown = self.ok(query, question)
                self.assertLess(shown.index(f"{NEW} (decision)"), shown.index(f"{OLD} (decision)"))
                self.assertIn("[valid since 2026-02-05]", shown)
                self.assertIn(f"[replaced by {NEW}]", shown)
        self.ok(build)
        self.assertIn("ok C17_decisions 2", run(check.main, "--kb", str(self.kb))[1])

    def judged(self, question: str, strong: list[str], weak: list[str]) -> tuple[str, list[tuple[str, bool]]]:
        """The answer when the search holds `strong` for answers and `weak` for weak rows."""
        with mock.patch.object(seed_uc, "judge_each", return_value=(dict.fromkeys(strong, 1.0), {i: ["refund"] for i in weak})):
            packet = self.packet(question)
        return packet["result"], [(f["id"], f["weak"]) for f in packet["facts"] if f["type"] == "decision"]

    def test_the_order_holds_among_answers_and_among_weak_rows_but_not_across(self) -> None:
        self.replaced()
        self.waits()
        ask = "refund window gift card fee"
        for strong, weak, said, listed in (
            ([OLD], [NEW], "found", [(NEW, False), (OLD, False)]),  # an answer leads to it: no longer weak
            ([OLD], [], "found", [(NEW, False), (OLD, False)]),
            ([NEW], [OLD], "found", [(NEW, False), (OLD, True)]),
            ([], [OLD], "weak", [(NEW, True), (OLD, True)]),  # what a weak row leads to is no better
            ([WAITS], [NEW], "undecided", [(WAITS, False), (NEW, True), (OLD, True)]),
            ([NEW], [WAITS], "found", [(NEW, False), (OLD, False), (WAITS, True)]),
            ([], [WAITS], "weak", [(WAITS, True)]),  # a weak row does not say that the question is open
        ):
            with self.subTest(strong=strong, weak=weak):
                self.assertEqual(self.judged(ask, strong, weak), (said, listed))

    def test_the_text_lists_an_open_answer_before_weak_rows(self) -> None:
        self.replaced()
        self.waits()
        with mock.patch.object(seed_uc, "judge_each", return_value=({WAITS: 1.0}, {NEW: ["refund"]})):
            shown = self.ok(query, "gift card fee refund window")
        at = [shown.index(f"{i} (decision)") for i in (WAITS, NEW, OLD)]
        self.assertEqual(at, sorted(at), shown)
        self.assertIn("not decided yet: 1", shown[:at[0]])

    def test_a_later_step_does_not_make_an_answer_weaker(self) -> None:
        self.replaced()
        def ask(*texts: str) -> dict:
            steps = [{"op": "Seed", "args": {"text": text}, "out": f"s{i}"} for i, text in enumerate(texts)]
            steps.append({"op": "Output", "args": {"vars": [s["out"] for s in steps]}, "out": "o"})
            (self.home / "plan.json").write_text(json.dumps({"question": "refund", "steps": steps}), encoding="utf-8")
            return json.loads(self.ok(answer, "--plan", str(self.home / "plan.json"), "--format", "json"))

        def found(numbers: list[str], words_: list[str], total: int, holders: dict, ids: set, named: set = frozenset(), both: bool = True) -> tuple[dict, dict]:
            return ({NEW: 1.0}, {}) if "fourteen" in words_ else ({}, {OLD: ["seven"]})

        with mock.patch.object(seed_uc, "judge_each", side_effect=found):
            packet = ask("fourteen", "seven")
        self.assertEqual(packet["result"], "found")
        self.assertEqual({f["id"]: f["weak"] for f in packet["facts"]}, {NEW: False, OLD: True})
        self.ok(words, "--row", OLD, "--add", "moneyback span")
        self.ok(build)
        packet = ask("fourteen", "moneyback span")
        self.assertEqual([f["id"] for f in packet["facts"]], [NEW])

    def test_a_replaced_decision_is_the_last_lead(self) -> None:
        self.replaced()
        self.waits()
        for one in (OLD, WAITS):
            self.ok(words, "--row", one, "--add", "moneyback span", "--reason", "both")
        self.ok(words, "--row", OLD, "--add", "moneyback span sum", "--reason", "fits better")
        self.ok(build)
        self.assertEqual([f["id"] for f in self.packet("moneyback span sum")["leads"]], [WAITS, OLD])

    def test_the_text_and_the_table_keep_the_order_and_every_mark(self) -> None:
        self.replaced()
        self.waits()
        # The question names two things, so each row holds a part of it. Here all are answers: the order is what is tested.
        sound = lambda *args, **more: judge_each(*args, **{**more, "both": False})  # noqa: E731
        self.enterContext(mock.patch.object(seed_uc, "judge_each", side_effect=sound))
        text = self.ok(query, "refund window gift card fee")
        places = [text.index(part) for part in (f"] {NEW} (", "not decided yet: 1", f"] {WAITS} (", "no longer in force: 1", f"] {OLD} (")]
        self.assertEqual(places, sorted(places), text)
        shown = self.ok(answer, "refund window gift card fee").split("## 2b.")[1].split("## 3.")[0]
        self.assertRegex(shown, rf"`\[open\]` `\[heuristic:미확인\]` `{WAITS}`.*원본 날짜.*위키에")
        path = next(self.home.glob("*/gift.md"))
        path.write_text(path.read_text(encoding="utf-8").replace("gift", "present"), encoding="utf-8")
        shown = self.ok(answer, "gift card fee", "--include-stale").split("## 2b.")[1].split("## 3.")[0]
        self.assertRegex(shown, r"\[changed\].*\[not certain: the quote of this one has changed\]")

    def test_a_passage_that_an_open_decision_brought_says_so(self) -> None:
        self.waits()
        plan = self.home / "plan.json"
        plan.write_text(json.dumps({"question": "gift card fee", "steps": [
            {"op": "Seed", "args": {"text": "gift card fee"}, "out": "s1"}, {"op": "Chunks", "args": {"var": "s1"}, "out": "s2"},
            {"op": "Source", "args": {"var": "s2"}, "out": "s3"},
            {"op": "Output", "args": {"vars": ["s2", "s3"]}, "out": "o"}]}), encoding="utf-8")
        text = self.ok(query, "--plan", str(plan))
        self.assertRegex(text.split("[s2]")[1].split("[s3]")[0], rf"\[undecided: {WAITS}\]")
        self.assertRegex(text.split("[s3]")[1], rf"\[undecided: {WAITS}\]")
        fact = json.loads(self.ok(answer, "--plan", str(plan), "--format", "json"))["facts"][0]
        self.assertEqual((fact["type"], fact["undecided"]), ("chunk", [WAITS]))
        table = self.ok(answer, "--plan", str(plan))
        for part in (table.split("## 2.")[1].split("## 3.")[0], table.split("## 4.")[1]):
            self.assertIn(f"**[undecided: {WAITS}]**", part)

    def test_a_lead_says_how_the_decision_stands(self) -> None:
        self.replaced()
        self.waits()
        self.ok(words, "--row", OLD, "--add", "moneyback span")
        self.ok(words, "--row", WAITS, "--add", "wrapping cost")
        self.ok(build)
        for asked, one, said, shown in (
            ("moneyback span", OLD, rf"\[replaced by {NEW}\]", rf"replaced by {NEW}"),
            ("wrapping cost", WAITS, r"\[undecided\] .*\[open: finance lead decides", "undecided: 아직 정해지지 않음"),
        ):
            with self.subTest(asked):
                packet = self.packet(asked)
                self.assertEqual((packet["facts"], packet["undecided"], [f["id"] for f in packet["leads"]]), ([], [], [one]))
                self.assertEqual(packet["leads"][0]["decision"]["state"], "replaced" if one == OLD else "open")
                self.assertRegex(self.ok(query, asked).split("[leads]")[1], rf"{one} .*in this KB: .*{said}")
                self.assertRegex(self.ok(answer, asked).split("## 6.")[1], rf"`{one}`.*원본 날짜.*위키에.*{shown}")

    def test_a_changed_or_refuted_successor_is_named(self) -> None:
        self.replaced()
        path = self.home / "minutes" / "fourteen.md"
        before = path.read_text(encoding="utf-8")
        path.write_text(before.replace("fourteen days", "forty days"), encoding="utf-8")
        for _ in range(2):  # the second time from the kept view
            packet = self.packet("seven")
            old = next(f for f in packet["facts"] if f["id"] == OLD)
            self.assertEqual((old["decision"]["state"], old["decision"]["newest_problem"]), ("replaced", "quote changed"))
            self.assertTrue(any(NEW in w and OLD in w for w in packet["warnings"]), packet["warnings"])
            self.assertIn("what holds now is not certain", self.ok(query, "seven"))
        path.write_text(before, encoding="utf-8")
        self.ok(review, "add", "--row-key", f"node:{NEW}", "--verdict", "refuted", "--reason", "read it")
        old = next(f for f in self.packet("seven")["facts"] if f["id"] == OLD)
        self.assertEqual((old["decision"]["replaced_by"], old["decision"]["newest_problem"]), (NEW, "refuted"))

    def test_a_refuted_one_that_is_asked_for_does_not_look_valid(self) -> None:
        self.replaced()
        self.ok(review, "add", "--row-key", f"node:{NEW}", "--verdict", "refuted", "--reason", "read it")
        shown = self.ok(query, "fourteen", "--include-refuted")
        self.assertIn("[refuted, not in force]", shown)
        self.assertNotIn("[valid since 2026-02-05]", shown)
        self.assertEqual([f["id"] for f in self.packet("refund window", "--include-refuted")["facts"] if f["type"] == "decision"], [OLD, NEW])

    def test_plans_relations_and_quotes_know_the_state_too(self) -> None:
        self.replaced()
        rule = {"id": "rule.refund", "type": "policy_rule", "label": "refund rule", "summary": "", "origin": "agent",
                "confidence": "heuristic", "attrs_json": json.dumps({"doc_id": "seven.md"})}
        codec = WikiCodec()  # stored earlier without evidence: minutes cannot support a rule
        rows = codec.read(str(self.kb / "dumps"))
        rows.upsert("node", rule)
        self.assertFalse(codec.write(str(self.kb / "dumps"), rows))
        self.add(link(OLD, "rule.refund", "decides"), "seven", "edge")
        plan = self.home / "plan.json"
        plan.write_text(json.dumps({"question": "q", "steps": [
            {"op": "Seed", "args": {"text": "refund window", "types": ["decision"]}, "out": "s"},
            {"op": "Filter", "args": {"var": "s", "field": "state", "op": "==", "value": "valid"}, "out": "f"},
            {"op": "Count", "args": {"var": "s", "by": "state"}, "out": "c"},
            {"op": "Expand", "args": {"var": "s"}, "out": "g"},
            {"op": "Output", "args": {"vars": ["f", "c", "g"]}, "out": "o"}]}), encoding="utf-8")
        shown = self.ok(query, "--plan", str(plan))
        self.assertIn("[f] 1 node(s)", shown)
        self.assertIn("{'group': 'replaced', 'count': 1}", shown)
        text = self.ok(answer, "refund window")
        self.assertRegex(text, rf"`{OLD}` --`decides`--> `rule.refund` .*\[{OLD}: replaced\]")
        quotes = text.partition("## 4.")[2].partition("## 5.")[0].splitlines()
        self.assertTrue(any("seven" in q and f"[replaced by {NEW}]" in q for q in quotes), quotes)

    def test_a_row_that_relations_lead_to_keeps_a_fitting_type(self) -> None:
        self.replaced()
        row = {**valid(NEW, "2026-02-05"), "type": "option", "attrs_json": "{}"}
        self.refused("cannot become 'option'", row, quote="fourteen")
        self.window(OTHER, "thirty", "2026-01-05")
        rule = {**valid(OTHER, "2026-01-05"), "type": "policy_rule", "attrs_json": json.dumps({"doc_id": "x"})}
        self.refused("evidence of the kind 'minutes'", rule)
        self.refused("an open decision replaces nothing", decision(NEW, state="open ", question="q", owner="o", default="none"))

    def test_an_open_one_is_no_fact(self) -> None:
        self.waits()
        packet = self.packet("gift card fee")
        self.assertEqual((packet["result"], packet["undecided"]), ("undecided", [WAITS]))
        self.assertEqual(packet["facts"][0]["decision"]["default"], "")
        shown = self.ok(answer, "gift card fee")
        table, _, rest = shown.partition("## 2b.")
        self.assertNotIn(WAITS, table)
        self.assertIn("그때까지 쓰는 것 없음", rest.split("## 3.")[0])
        said = self.ok(query, "gift card fee")
        self.assertIn("RESULT undecided", said)
        self.assertRegex(said, rf"not decided yet: 1.*\n.*{WAITS} .*\[undecided\] \[open: finance lead decides, nothing is in use until then\]")
        self.waits("the shop pays")
        self.assertIn("그때까지 쓰는 것: the shop pays", self.ok(answer, "gift card fee"))
        self.assertIn("until then the shop pays]", self.ok(query, "gift card fee"))

    def test_what_holds_comes_before_what_is_open(self) -> None:
        self.waits()
        self.add(valid(OLD, "2026-01-05", label="refund window and the gift card"), "seven")
        packet = self.packet("gift card fee refund window")
        self.assertEqual([f["id"] for f in packet["facts"]][:2], [OLD, WAITS])

    def test_a_conflict_shows_both_and_the_higher_authority_first(self) -> None:
        self.window(OTHER, "ten", "2026-05-01")  # a chat note, and newer
        self.window(OLD, "seven", "2026-01-05")  # minutes
        self.add(link(OTHER, OLD, "same_subject"), "seven", "edge")
        for question in ("ten", "seven"):
            with self.subTest(question):
                packet = self.packet(question)
                self.assertEqual([f["id"] for f in packet["facts"] if f["type"] == "decision"], [OLD, OTHER])
                self.assertTrue(any("어긋납니다" in w and w.index(OLD) < w.index(OTHER) for w in packet["warnings"]), packet["warnings"])
        self.assertIn(f"[conflicts with {OTHER}]", self.ok(query, "seven"))

    def test_a_reply_that_states_an_open_or_replaced_one_as_fact_fails(self) -> None:
        self.replaced()
        self.waits()
        packet = self.packet("gift card fee refund window")
        rendered = self.ok(answer, "gift card fee refund window")
        self.assertEqual(validate_ai_response_against_packet(rendered, packet), (True, []))
        for name, said in ((WAITS, "not taken yet"), (OLD, "was replaced by")):
            _, errors = validate_ai_response_against_packet(f"- `{name}` applies. 미확인 @v1", packet)
            self.assertTrue(any(said in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
