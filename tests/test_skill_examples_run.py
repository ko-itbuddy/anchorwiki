"""The commands and rows that the skills show are run as they stand there, in every pack they name."""

from __future__ import annotations

import json
import re
import shlex
import subprocess
import tomllib
from pathlib import Path
import unittest
from collections.abc import Iterator

from scripts import add_source, build, check, delete, eval as eval_script, init, pack, query, record, review, update
from tests.test_peers import PeersCase, run

ROOT = Path(__file__).resolve().parents[1]
SOURCES = ROOT / "agent-src"
COMMANDS = {"add_source": add_source, "check": check, "eval": eval_script, "init": init, "update": update}
RULE_TYPES = {
    "code-repo": "policy_rule", "policy-docs": "obligation", "jira-tickets": "requirement",
    "confluence-wiki": "spec_rule", "ui-design": "spec_rule", "marketing": "spec_rule",
}


def text_of(name: str) -> str:
    return (SOURCES / name).read_text(encoding="utf-8")


def objects(text: str) -> list[dict]:
    """Every JSON object that stands in backticks or in the quotes of a command."""
    found = []
    for at in (m.end() - 1 for m in re.finditer(r"[`']\{\"", text)):
        try:
            found.append(json.JSONDecoder().raw_decode(text[at - 1:])[0])
        except ValueError:
            continue
    return found


def shown_node_calls() -> Iterator[tuple[str, str]]:
    """(file, the call) for every call that writes a node, as skills, agents, guides and examples show it."""
    pages = [*SOURCES.rglob("*.md"), *(ROOT / "docs").rglob("*.md"), *ROOT.glob("README*.md"), *(ROOT / "examples").rglob("*.md")]
    for page in pages:
        for line in page.read_text(encoding="utf-8").replace("\\\n", " ").splitlines():
            for start in ("record.py node ", "record node "):
                before, found, call = line.partition(start)
                if found and before.count("`") % 2:  # between marks: the call ends where they close
                    call = call.split("`")[0]
                if found and "--json" in call:
                    yield str(page.relative_to(ROOT)), start + call


class ShownCallsTest(unittest.TestCase):
    def test_no_shown_call_would_be_refused_as_not_linked(self) -> None:
        calls = list(shown_node_calls())
        self.assertGreaterEqual(len(calls), 3, calls)  # the skill `record` and the guide of both languages
        for page, call in calls:
            if " --gap " in call or " --merge-into " in call:
                continue
            for options in (("--say",), ("--ask",), ("--to", "--from", "--alone", "--replaces")):
                self.assertTrue(any(f" {option} " in call for option in options), f"{page}: a call without {options[0]}: {call[:80]}")


class SkillExamplesTest(PeersCase):
    def wiki(self, pack_name: str) -> Path:
        kb = self.tmp / pack_name / "kb"
        docs = self.tmp / pack_name / "docs"
        docs.mkdir(parents=True)
        (docs / "refund.md").write_text("# Refund\n\nA refund takes seven days.\n", encoding="utf-8")
        self.ok(init, "--pack", str(ROOT / "packs" / pack_name), "--name", "t", "--visibility", "private", "--kb", str(kb))
        self.ok(add_source, "docs", str(docs), "--kind", "doc", "--kb", str(kb))
        self.ok(update, "--kb", str(kb))
        return kb

    def rule(self, pack_name: str) -> dict:
        skill = text_of("skills/record/skill.src.md")
        row = next(o for o in objects(skill) if o.get("type") == "policy_rule")
        row |= {"id": "rule.refund", "label": "refund", "summary": "A refund takes seven days."}
        if pack_name == "code-repo":
            row["attrs_json"] = {"doc_id": "refund.md"}
        else:
            row |= {"type": RULE_TYPES[pack_name], "attrs_json": {}}
        self.assertIn(f"`{row['type']}`", skill.replace('"policy_rule"', "`policy_rule`"))
        self.assertIn(f"`{pack_name}`", skill)
        return row

    def record(self, kb: Path, table: str, row: dict, *more: str) -> str:
        return self.ok(record, table, "--json", json.dumps(row), *more, "--kb", str(kb))

    def test_a_rule_and_a_decision_can_be_recorded(self) -> None:
        by_hand = set()
        for types in (ROOT / "packs").glob("*/types.toml"):
            evidence_path = types.parent / "evidence.toml"
            has_doc = evidence_path.is_file() and "doc" in tomllib.loads(evidence_path.read_text(encoding="utf-8")).get("kinds", {})
            if has_doc and any(t.get("writer") not in ("tool", "tool-only") for t in tomllib.loads(types.read_text(encoding="utf-8"))["types"].values()):
                by_hand.add(types.parent.name)
        self.assertEqual(set(RULE_TYPES), by_hand)
        states = [o for o in objects(text_of("skills/record/skill.src.md")) if "state" in o]
        self.assertEqual([o["state"] for o in states], ["open", "valid"])
        for pack_name in RULE_TYPES:
            with self.subTest(pack=pack_name):
                kb, row = self.wiki(pack_name), self.rule(pack_name)
                self.record(kb, "node", row, "--evidence", "docs:refund.md:Refund")
                said = self.refused(record, "node", "--json", json.dumps(row | {"id": "rule.x", "type": "no_such"}), "--evidence", "docs:refund.md:Refund", "--kb", str(kb))
                self.assertIn("'no_such' is no type of this knowledge base", said)
                self.assertIn(row["type"], said.partition("Allowed:")[2], said)
                for state in states:
                    state = state | ({"decided_on": "2026-01-05"} if "decided_on" in state else {})
                    made = row | {"id": f"decision.{state['state']}", "type": "decision", "attrs_json": state}
                    args = ("node", "--json", json.dumps(made), "--evidence", "docs:refund.md:Refund", "--kb", str(kb))
                    if pack_name in ("code-repo", "jira-tickets"):
                        self.ok(record, *args)
                    else:
                        self.assertIn("'decision' is no type of this knowledge base", self.refused(record, *args))

    def test_the_rows_of_words(self) -> None:
        kb = self.wiki("policy-docs")
        self.record(kb, "node", self.rule("policy-docs"), "--evidence", "docs:refund.md:Refund")
        rows = {table: json.loads(text) for table, text in re.findall(r"- `(\w+)`: `(\{.*\})`", text_of("skills/build-terms/skill.src.md"))}
        self.assertEqual(set(rows), {"concept", "term", "node_concept", "concept_rel"})
        self.record(kb, "concept", rows["concept"] | {"key": "money", "phrase": "money"})
        said = {"<key>": "refund", "<word>": "refund", "<other word>": "money back", "<id>": "rule.refund", "<place>": "docs:refund.md"}
        for table in ("concept", "term", "node_concept", "concept_rel"):
            row = {column: said.get(value, value) for column, value in rows[table].items()}
            self.record(kb, table, row | ({"dst": "money"} if table == "concept_rel" else {}))

    def test_the_reviewer_sees_the_original(self) -> None:
        kb = self.wiki("policy-docs")
        self.record(kb, "node", self.rule("policy-docs"), "--evidence", "docs:refund.md:Refund")
        self.ok(build, "--kb", str(kb))
        plan = next(o for o in objects(text_of("agents/kb-reviewer.md")) if "steps" in o)
        plan["steps"][0]["args"]["text"] = "refund"
        file = self.tmp / "plan.json"
        file.write_text(json.dumps(plan), encoding="utf-8")
        said = self.ok(query, "--plan", str(file), "--kb", str(kb))
        self.assertIn("> A refund takes seven days.", said)
        self.assertIn("- same refund.md", said)
        plan["steps"].pop()
        file.write_text(json.dumps(plan), encoding="utf-8")
        self.assertNotIn("> A refund takes seven days.", self.ok(query, "--plan", str(file), "--kb", str(kb)))

    def test_the_preview_of_a_deletion_counts_the_reviews(self) -> None:
        kb = self.wiki("policy-docs")
        self.record(kb, "node", self.rule("policy-docs"), "--evidence", "docs:refund.md:Refund")
        args = ("node:rule.refund", "--reason", "a test", "--kb", str(kb))
        self.assertIn("with it: reviews 0, places of evidence 1", self.ok(delete, *args))
        self.ok(review, "add", "--row-key", "node:rule.refund", "--verdict", "unresolved", "--reason", "no idea", "--kb", str(kb))
        self.assertIn("with it: reviews 1, places of evidence 1", self.ok(delete, *args))

    def test_a_new_pack_gets_as_far_as_its_questions(self) -> None:
        subprocess.run(["git", "init", "-q", str(self.tmp)], check=True)  # a pack lies in the repository of its knowledge base
        made = self.tmp / "tea"
        self.ok(pack, "new", "tea", "--dest", str(made))
        self.ok(pack, "lint", str(made))
        lines = re.findall(r"^   \d\. `uv run scripts/(\w+)\.py ([^`]*)`", text_of("skills/new-pack/skill.src.md"), re.M)
        self.assertEqual([name for name, _ in lines], ["init", "add_source", "update", "check", "eval"])
        subprocess.run(["git", "-C", str(self.tmp), "add", "."], check=True)
        subprocess.run(["git", "-C", str(self.tmp), "-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "a pack"], check=True)
        for name, words in lines:
            args = [word.replace("packs/<name>", str(made)).replace("<name>", "tea") for word in shlex.split(words)]
            code, said = run(COMMANDS[name], *args)
            self.assertEqual(code, 0, f"{name}: {said}")
            if name == "eval":
                self.assertRegex(said, r"cited=1/1")
