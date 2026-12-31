"""Unreviewed everyday words never change an answer: what only they find stands behind it.

The main test is a property. For random small KBs and questions, the answer of a KB with
unreviewed words is equal, row for row and mark for mark, to that of the same KB without them.
"""

from __future__ import annotations

import collections
import dataclasses
import io
import json
import random
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from asking import decisions_in  # noqa: E402
from tests.living_codec import WikiCodec, plant_rows  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.application.fetch_uc import STAMP_REL  # noqa: E402
from gungye_wiki.application.query_uc import execute_query  # noqa: E402
from gungye_wiki.domain.alignment import LEADS, OWN_WORDS  # noqa: E402
from gungye_wiki.domain.answer_schema import build_answer_packet, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.logical_form import PlanStep, QueryPlan  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, Rows  # noqa: E402
from gungye_wiki.domain.refuted import without_refuted  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256, row_key_for_row  # noqa: E402
from scripts import answer, query, words  # noqa: E402
from hosted import accept_places  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
WORDS = "환불 기간 주문 취소 배송 쿠폰 회원 등급 결제 주차 예약 반납 refund order parking gizmo desk lane coupon".split()
STRANGE = "언제 어떻게 sprocket 점심 schedule holiday 날씨 speed".split()  # in no row
OWN = (("term", "concept"), ("node_concept", "concept"), ("concept", "key"))
KBS = 60  # random KBs, each asked three times


def said(rows: Rows, node: str, word: str, confidence: str = "heuristic") -> None:
    concept = OWN_WORDS + node
    rows.upsert("concept", {"key": concept, "phrase": node, "confidence": "heuristic"})
    rows.upsert("node_concept", {"node_id": node, "concept": concept, "evidence": "", "confidence": "heuristic"})
    rows.upsert("term", {"term": word, "concept": concept, "origin": "agent", "evidence": "", "confidence": confidence})


def undecided(rows: Rows, node: str) -> None:
    """The row becomes an open decision; what it was related to, it is to decide."""
    attrs = {"state": "open", "question": "How long?", "owner": "finance lead", "default": "none"}
    rows.upsert("node", {**rows.get("node", (node,)), "type": "decision", "attrs_json": json.dumps(attrs)})
    for edge in [e for e in rows.table("edge") if node in (e["src"], e["dst"])]:
        rows.delete("edge", (edge["src"], edge["rel"], edge["dst"]))
        for item in [e for e in rows.table("evidence") if e["row_key"] == row_key_for_row("edge", edge)]:
            rows.delete("evidence", (item["row_key"], item["seq"]))
        other = edge["dst"] if edge["src"] == node else edge["src"]
        rel = "same_subject" if rows.get("node", (other,))["type"] == "decision" else "decides"
        rows.upsert("edge", {**edge, "src": node, "rel": rel, "dst": other, "origin": "agent", "confidence": "heuristic"})


def small_kb(nodes: list[tuple[str, str, str]], edges: list[tuple[str, str]] = [], filler: int = 0) -> Rows:
    rows = Rows.empty()
    more = [(f"rule.f{i:02d}", f"filler item {i}", f"unrelated text number {i} zz{i}") for i in range(filler)]
    for nid, label, summary in [*nodes, *more]:
        rows.upsert("node", {"id": nid, "type": "function", "label": label, "summary": summary, "attrs_json": json.dumps({"path": "x.py", "symbol": label}),
                             "origin": "agent", "confidence": "heuristic"})
    for src, dst in edges:
        rows.upsert("edge", {"src": src, "rel": "calls", "dst": dst, "origin": "agent", "confidence": "heuristic"})
    return rows


def bare(rows: Rows) -> Rows:
    """The same KB without its unreviewed everyday words."""
    out = rows.copy()
    out.set_table("term", [t for t in rows.table("term") if not t["concept"].startswith(OWN_WORDS) or t["confidence"] == "confirmed"])
    left = {t["concept"] for t in out.table("term")}
    for table, column in OWN[1:]:
        out.set_table(table, [r for r in rows.table(table) if not r[column].startswith(OWN_WORDS) or r[column] in left])
    return out


def random_kb(rng: random.Random) -> Rows:
    known = rng.sample(WORDS, rng.randint(3, 12))  # few words: many rows share one, so some fits are weak

    def text(low: int, high: int) -> str:
        return " ".join(rng.choice(known) for _ in range(rng.randint(low, high)))

    ids = [f"rule.r{i:02d}" for i in range(rng.randint(3, 16))]
    rows = small_kb(
        [(nid, text(1, 2), text(0, 4)) for nid in ids],
        [tuple(rng.sample(ids, 2)) for _ in range(rng.randint(0, len(ids)))],
        filler=rng.choice((0, 5, 40)),
    )
    for node in list(rows.table("node")):
        rows.upsert("node", dict(node, confidence=rng.choice(("heuristic", "heuristic", "confirmed"))))
    rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
    for i in range(rng.randint(0, 6)):
        rows.upsert("chunk", {"chunk_id": f"c{i}", "source": "docs", "locator_json": json.dumps({"doc_id": "d.md", "section": f"s{i}"}),
                              "anchor_json": "{}", "parent_id": None, "text": text(2, 8)})
        for nid in rng.sample(ids, rng.randint(0, 2)):
            rows.upsert("chunk_node", {"chunk_id": f"c{i}", "node_id": nid, "origin": "agent", "confidence": "heuristic"})
    for i in range(rng.randint(0, 3)):
        rows.upsert("concept", {"key": f"k{i}", "phrase": text(1, 2), "confidence": "heuristic"})
        rows.upsert("term", {"term": text(1, 2), "concept": f"k{i}", "origin": "agent", "evidence": "", "confidence": "heuristic"})
        for nid in rng.sample(ids, rng.randint(0, 2)):
            rows.upsert("node_concept", {"node_id": nid, "concept": f"k{i}", "evidence": "", "confidence": "heuristic"})
        if i:
            rows.upsert("concept_rel", {"src": f"k{i}", "rel": rng.choice(("synonym", "isA")), "dst": "k0", "evidence": "", "confidence": "heuristic"})
    for nid in rng.sample(ids, rng.randint(0, 2)):
        undecided(rows, nid)
    for nid in rng.sample(ids, rng.randint(1, len(ids))):
        for _ in range(rng.randint(1, 3)):
            said(rows, nid, " ".join(rng.sample([*known, *rng.sample(WORDS, 3)], rng.randint(1, 3))), rng.choice(("heuristic", "heuristic", "heuristic", "confirmed")))
    return rows


PLANS = {
    "default": None,
    "types": (PlanStep("Seed", {"types": ["function"], "limit": 4}, "s1"), PlanStep("Expand", {"var": "s1", "depth": 1}, "s2"),
              PlanStep("Chunks", {"var": "s2"}, "s3"), PlanStep("Output", {"vars": ["s1", "s2", "s3"]}, "out")),
    "count": (PlanStep("Seed", {}, "s1"), PlanStep("Count", {"var": "s1"}, "s2"), PlanStep("Output", {"vars": ["s1", "s2"]}, "out")),
    "filter": (PlanStep("Seed", {}, "s1"), PlanStep("Filter", {"var": "s1", "field": "confidence", "op": "==", "value": "confirmed"}, "s2"),
               PlanStep("Output", {"vars": ["s2"]}, "out")),
}


class LeadsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stamp = self.folder / STAMP_REL
        stamp.parent.mkdir()
        stamp.write_text(json.dumps({"docs": SystemClock().now().isoformat()}), encoding="utf-8")

    def index(self, rows: Rows, name: str) -> SqliteStore:
        store = SqliteStore(str(self.folder / f"{name}.db"))
        store.rebuild(rows, PACK, "x")
        return store

    def ask(self, store: SqliteStore, question: str, steps=None, superseded=None):
        """(the outcome, the packet as JSON, the table)."""
        done = execute_query(
            decisions=decisions_in(store, PACK),
            fs=LocalFS(), codec=WikiCodec(), store=store, clock=SystemClock(), pack=PACK, evidence_adapters={},
            kb_dir=str(self.folder), dump_dir=str(self.folder), check_store_fresh=False, question=question, superseded=superseded,
            plan=QueryPlan(question=question, steps=steps) if steps else None,
        )
        self.assertTrue(done.ok, done.errors)
        packet = build_answer_packet(question=question, kb="kb", bundle=done.bundle, ev_by_key={}, adapter_by_kind={}, leads=done.leads)
        packet = dataclasses.replace(packet, result=done.result, near=tuple(done.near), left_out=done.left_out, leads_left_out=done.leads_left_out)
        return done, packet.to_dict(), render_answer_markdown(packet)

    def test_the_answer_is_the_same_without_the_unreviewed_words(self) -> None:
        seen: collections.Counter[str] = collections.Counter()
        for seed in range(KBS):
            rng = random.Random(seed)
            rows = random_kb(rng)
            stores = self.index(rows, "with"), self.index(bare(rows), "without")
            for _ in range(3):
                question = " ".join(rng.sample([*WORDS, *STRANGE], rng.randint(1, 6)))
                for name in ("default", rng.choice(list(PLANS)[1:])):
                    steps = PLANS[name]
                    with self.subTest(seed=seed, question=question, plan=name):
                        (one, packet, table), (other, bare_packet, bare_table) = (self.ask(s, question, steps) for s in stores)
                        for part in dataclasses.fields(one):
                            if part.name not in ("leads", "leads_left_out", "rendered_text"):
                                self.assertEqual(getattr(one, part.name), getattr(other, part.name), part.name)
                        self.assertEqual((other.leads, other.leads_left_out), ([], 0))
                        self.assertEqual(one.rendered_text.split("\n[leads]")[0], other.rendered_text)
                        self.assertEqual({**packet, "leads": [], "leads_left_out": 0}, bare_packet)
                        self.assertEqual(table.split("\n\n## 6. ")[0].rstrip(), bare_table.rstrip())
                        self.assertLessEqual(len(one.leads), LEADS)
                        self.assertTrue(all(n["found_by"] for n in one.leads))
                        self.assertFalse({n["id"] for n in one.leads} & {n["id"] for n in one.bundle.get("s1", {}).get("items", [])})
                        seen[f"{one.result}{' with leads' if one.leads else ''}"] += 1
                        seen["left out"] += bool(one.leads_left_out)
                        seen["filtered"] += name == "filter" and bool(one.leads)
        # The test says something only when all of this really came up.
        for kind in ("found", "weak", "nothing", "undecided"):
            self.assertGreater(seen[f"{kind} with leads"], 2, seen)
        self.assertGreater(seen["left out"], 0, seen)
        self.assertEqual(seen["filtered"], 0)

    def test_the_example_answers_the_same_without_them(self) -> None:
        shown = []
        for keep in (True, False):
            kb, _, _ = _shop_kb_copy(self)
            accept_places(self, kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
            dumps = str(kb / "dumps")
            rows = WikiCodec().read(dumps)  # its words were reviewed: take the verdicts back
            rows.set_table("review", [r for r in rows.table("review") if "|say." not in r["row_key"]])
            rows.set_table("term", [{**t, "confidence": "heuristic"} if t["concept"].startswith("say.") else t for t in rows.table("term")])
            WikiCodec().write(dumps, rows if keep else bare(rows))
            packets = []
            for question in ("환불 기간이 어떻게 돼?", "돈 돌려받기", "주문 점심 메뉴 추천"):
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.assertEqual(answer.main([question, "--kb", str(kb), "--format", "json"]), 0)
                packets.append(json.loads(out.getvalue()))
            shown.append(packets)
        led = 0
        for one, other in zip(*shown, strict=True):
            led += bool(one["leads"])
            self.assertEqual(other["leads"], [])
            for key in ("result", "facts", "edges", "warnings", "near", "left_out", "undecided", "counts"):
                self.assertEqual(one[key], other[key], key)
        self.assertGreater(led, 1)

    def test_a_row_beside_a_weak_one_is_weak_whatever_words_lead_there(self) -> None:
        lanes = [(f"rule.p{i}", f"p{i}", f"parking lane {i}") for i in range(8)]
        rows = small_kb([("rule.w", "permit", "parking desk"), ("rule.l", "other", "nothing"), ("rule.n", "neighbour", "something else"), *lanes],
                        [("rule.w", "rule.n"), ("rule.l", "rule.n")], filler=30)
        said(rows, "rule.l", "sprocket")
        done, packet, table = self.ask(self.index(rows, "kb"), "sprocket parking refund coupon schedule holiday")
        self.assertEqual(done.result, "weak")
        self.assertEqual({f["id"]: f["weak"] for f in packet["facts"]}["rule.n"], True)
        self.assertEqual([(f["id"], f["in_answer"]) for f in packet["leads"]], [("rule.l", True)])  # and says that it stands above too
        self.assertIn("rule.l", [f["id"] for f in packet["facts"]])
        self.assertIn("[also in the answer, beside another row]", done.rendered_text)
        self.assertIn("위의 표에도 있음", table.split("## 6. ")[1])
        seed_only = (PlanStep("Seed", {}, "s1"), PlanStep("Expand", {"var": "s1"}, "s2"), PlanStep("Output", {"vars": ["s1"]}, "out"))
        self.assertNotIn("in_answer", self.ask(self.index(rows, "kb"), "sprocket parking refund coupon schedule holiday", seed_only)[1]["leads"][0])

    def test_a_replaced_row_is_the_last_lead(self) -> None:
        rows = small_kb([(f"rule.{i}", f"row {i}", "thing") for i in "abcd"], filler=30)
        rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        for i in "abcd":
            said(rows, f"rule.{i}", "sprocket")
        said(rows, "rule.a", "sprocket sprocket wheel")
        rows.upsert("evidence", {"row_key": "node:rule.a", "seq": 1, "kind": "doc", "source": "docs", "locator_json": "{}", "anchor_json": "{}"})
        store = self.index(rows, "kb")
        for replaced, first, left in ((None, "rule.a", "rule.d"), ({("node:rule.a", 1): "newer"}, "rule.b", "rule.a")):
            done = self.ask(store, "sprocket wheel", superseded=replaced or {})[0]
            ids = [n["id"] for n in done.leads]
            self.assertEqual((ids[0], len(ids), left in ids, done.leads_left_out), (first, 3, False, 1))

    def test_what_rests_on_an_undecided_row_says_so(self) -> None:
        rows = small_kb([("rule.a", "gizmo charge", "daily"), ("rule.b", "other", "thing")], [("rule.a", "rule.b")])
        undecided(rows, "rule.a")
        rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        rows.upsert("chunk", {"chunk_id": "c", "source": "docs", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "some passage"})
        rows.upsert("chunk_node", {"chunk_id": "c", "node_id": "rule.a", "origin": "agent", "confidence": "heuristic"})
        done, packet, table = self.ask(self.index(rows, "kb"), "gizmo")
        self.assertRegex(done.rendered_text, r"c \[undecided: rule\.a\]: some passage")
        self.assertEqual([e.get("undecided") for e in packet["edges"]], [["rule.a"]])
        self.assertIn("--`decides`--> `rule.b` **[undecided: rule.a]**", table)
        path = (PlanStep("Path", {"a": "rule.a", "b": "rule.b"}, "p"), PlanStep("Output", {"vars": ["p"]}, "out"))
        self.assertRegex(self.ask(self.index(rows, "kb"), "gizmo", path)[0].rendered_text, r"--> rule\.b .*\[undecided: rule\.a\]")

    def test_an_excerpt_of_an_undecided_row_says_so(self) -> None:
        kb, _, _ = _shop_kb_copy(self)
        accept_places(self, kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        rows = WikiCodec().read(str(kb / "dumps"))
        undecided(rows, "rule.refund_window")
        WikiCodec().write(str(kb / "dumps"), rows)
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(query.main(["환불 가능 기간", "--kb", str(kb)]), 0)
        self.assertRegex(out.getvalue().split("source excerpt(s)")[1], r"\(환불 가능 기간\) \[undecided\]")

    def test_a_refuted_word_does_not_come_back_with_other_spaces(self) -> None:
        rows = small_kb([("rule.a", "one", "thing"), ("rule.b", "two", "thing")])
        for word in ("드론 택배", "드론택배", "Drone-Mail", "다른 말"):
            said(rows, "rule.a", word)
        said(rows, "rule.b", "드론 택배")
        for word in ("드론 택배", "Drone-Mail"):
            term = rows.get("term", (word, OWN_WORDS + "rule.a"))
            rows.upsert("review", {"row_key": row_key_for_row("term", term), "round": 1, "verdict": "refuted", "row_sha256": compute_row_sha256("term", term, []),
                                   "reason": "no", "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00Z"})
        left = {(t["concept"], t["term"]) for t in without_refuted(rows).table("term")}
        self.assertEqual(left, {("say.rule.a", "다른 말"), ("say.rule.b", "드론 택배")})
        dumps = self.folder / "kb" / "dumps"
        dumps.mkdir(parents=True)
        (dumps.parent / "kb.toml").write_text(
            f'pack = "packs/code-repo"\nstore = "sqlite"\ncodec = "{DEFAULT_FORMAT}"\ncache = "sqlite-cache"\n', encoding="utf-8")
        plant_rows(str(dumps), rows)  # one word has capital letters, which no write takes
        for word, code, says in (("드론  택배", 1, "refuted"), ("drone mail", 1, "refuted"), ("다른말", 0, "new=0"), ("새 말;새말", 0, "new=1")):
            out = io.StringIO()
            with redirect_stdout(out), redirect_stderr(out):
                self.assertEqual(words.main(["--kb", str(dumps.parent), "--row", "rule.a", "--add", word, "--reason", "r"]), code, out.getvalue())
            self.assertIn(says, out.getvalue())


if __name__ == "__main__":
    unittest.main()
