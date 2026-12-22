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

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.gateway import apply_gateway_changes  # noqa: E402
from kagkit.domain.answer_schema import validate_ai_response_against_packet  # noqa: E402
from kagkit.domain.decision import open_decisions, standing, stored_problems  # noqa: E402
from kagkit.domain.model import Change, Rows  # noqa: E402
from kagkit.domain.pack_schema import lint_pack  # noqa: E402
from scripts import add_source, answer, build, check, ingest, init, query, record, review  # noqa: E402
from tests.test_map_kb import run  # noqa: E402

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
            Rows.empty(), [Change("upsert", "node", n) for n in nodes] + [Change("upsert", "edge", e) for e in edges], PACK)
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

    def test_a_circle_or_an_open_successor_replaces_nothing(self) -> None:
        circle = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), edges=(link(NEW, OLD), link(OLD, NEW)))
        self.assertEqual({k["state"] for k in standing(circle, PACK).values()}, {"valid"})
        self.assertEqual(sum("circle" in p for p in stored_problems(circle, PACK)[0]), 2)
        waits = decision(NEW, state="open", question="q", owner="lead", default="none")
        early = self.rows(valid(OLD, "2026-01-05"), waits, edges=(link(NEW, OLD),))
        self.assertEqual(standing(early, PACK)[OLD]["state"], "valid")
        self.assertEqual(open_decisions(early, PACK), {NEW})
        self.assertTrue(any("only a valid decision" in p for p in stored_problems(early, PACK)[0]))

    def test_two_successors_conflict_and_a_refuted_one_does_not(self) -> None:
        rows = self.rows(valid(OLD, "2026-01-05"), valid(NEW, "2026-02-05"), valid(OTHER, "2026-02-01"),
                         edges=(link(NEW, OLD), link(OTHER, OLD)))
        known = standing(rows, PACK)
        self.assertEqual((known[OLD]["replaced_by"], known[NEW]["conflicts_with"], known[OTHER]["conflicts_with"]), (NEW, [OTHER], [NEW]))
        known = standing(rows, PACK, refuted={f"node:{NEW}"})
        self.assertEqual((known[OLD]["replaced_by"], known[OLD]["newest_problem"], known[OTHER]["conflicts_with"]), (OTHER, "", []))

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
        chunks = SqlDumpCodec().read(str(self.kb / "dumps")).table("chunk")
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
        self.add(link(OTHER, OLD, "same_subject"), table="edge")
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
