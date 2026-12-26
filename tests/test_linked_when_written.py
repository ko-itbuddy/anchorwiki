"""What is written by hand goes in linked: its question is asked at once, and what is not linked is counted."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.application.hygiene_uc import linking
from kagkit.domain.model import Rows
from scripts import add_source, check, eval as eval_script, init, record
from scripts._wiring import load_kb_context
from tests.test_map_kb import run as run_script

NOTES = "# Shade\n\nThe lamp paints the shade of the ghost by itself.\n\n# Arm\n\nThe arm of the ghost keeps following the walker.\n"
SHADE, ARM = "notes:notes.md:Shade", "notes:notes.md:Arm"
LAMP, WALK = "rule.ghost-shade", "rule.ghost-walk"


def rule(node: str, label: str, summary: str) -> str:
    return json.dumps({"id": node, "type": "policy_rule", "label": label, "summary": summary,
                       "attrs_json": {"doc_id": "notes.md"}, "origin": "agent", "confidence": "heuristic"})


# The lamp's row has "shade" many times; the walker's row has only "arm", and not in its name.
LAMP_ROW = rule(LAMP, "The lamp paints the shade",
                "The lamp paints the shade of the ghost by itself: nobody paints a shade by hand, the shade is the work of the lamp.")
WALK_ROW = rule(WALK, "Following the walker", "The arm of the ghost keeps following the walker.")
WALK_SAID = rule(WALK, "Following the walker", "The shade arm of the ghost keeps following the walker.")
WALK_ASKED = ("--say", "arm; follow", "--alone", "because nothing stands beside it yet", "--ask", "shade arm")


class LinkedWhenWritten(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        docs, self.kb = self.tmp / "docs", str(self.tmp / "kb")
        docs.mkdir()
        (docs / "notes.md").write_text(NOTES, encoding="utf-8")
        for words in (("init", "-q", "-b", "main"), ("add", "-A"),
                      ("-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "s")):
            subprocess.run(("git", *words), cwd=docs, check=True)
        self.assertEqual(self.run_(init, "--pack", "packs/code-repo")[0], 0)
        self.assertEqual(self.run_(add_source, "notes", str(docs), "--kind", "doc")[0], 0)

    def run_(self, script, *args: str) -> tuple[int, str, str]:
        return run_script(script.main, *args, "--kb", self.kb)

    def node(self, row: str, place: str, *more: str) -> tuple[int, str, str]:
        return self.run_(record, "node", "--json", row, "--evidence", place, *more)

    def kept(self) -> dict[str, dict]:
        data = json.loads((self.tmp / "eval.linked.json").read_text(encoding="utf-8"))
        return {q["expected"][0]: q for q in data["questions"]}

    def stored(self, node: str) -> bool:
        ctx = load_kb_context(self.kb, sources="skip")
        with ctx.codec.look(str(ctx.dump_dir), "node") as unit:
            return unit.get("node", (node,)) is not None

    def test_a_question_that_another_row_wins_ends_with_3_until_the_row_says_its_words(self) -> None:
        code, out, err = self.node(LAMP_ROW, SHADE, "--say", "shade; paint", "--alone", "because it is the first", "--ask", "lamp shade")
        self.assertEqual(code, 0, out + err)

        code, out, err = self.node(WALK_ROW, ARM, *WALK_ASKED)
        self.assertEqual(code, 3, out + err)
        self.assertIn(f"{LAMP} (The lamp paints the shade) came first", err)
        self.assertTrue(self.stored(WALK), "what was written stays")
        self.assertFalse(self.kept()[WALK]["first"])
        self.assertIn("1 of 2 items written by hand are not linked (question not first 1)", self.run_(check)[1])

        code, out, err = self.node(WALK_SAID, ARM, *WALK_ASKED)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.kept()[WALK]["first"])
        self.assertNotIn("linked:", self.run_(check)[1])
        code, out, err = self.run_(eval_script)
        self.assertEqual(code, 0, out + err)

    def test_a_call_without_the_new_options_is_stored_and_said_to_be_not_linked(self) -> None:
        code, out, err = self.node(LAMP_ROW, SHADE)
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{LAMP} is stored but not linked: no neighbour, no everyday words, no question", err)
        self.assertFalse((self.tmp / "eval.linked.json").exists())

    def test_a_relation_that_does_not_fit_writes_nothing(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE)[0], 0)
        code, out, err = self.node(WALK_ROW, ARM, "--to", "contains", LAMP, "--say", "arm", "--ask", "shade arm")
        self.assertEqual(code, 1, out + err)
        self.assertIn("the relation contains:", err)
        self.assertFalse(self.stored(WALK))
        self.assertFalse((self.tmp / "eval.linked.json").exists())

    def test_a_relation_and_the_words_go_in_with_the_row(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE)[0], 0)
        decided = json.dumps({"id": "decision.ghost-light", "type": "decision", "label": "Keep the light", "summary": "The light stays.",
                              "attrs_json": {"state": "open", "question": "keep it?", "owner": "maker", "default": "none"},
                              "origin": "agent", "confidence": "heuristic"})
        code, out, err = self.node(decided, SHADE, "--to", "decides", LAMP, "--say", "switch off", "--ask", "keep the light")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.kept()["decision.ghost-light"]["first"], True)
        self.assertNotIn("decision.ghost-light is stored but not linked", err)

    def test_the_lines_of_a_file_take_the_same(self) -> None:
        line = {"table": "node", "row": json.loads(LAMP_ROW), "evidence": [SHADE], "say": "shade", "ask": "lamp shade",
                "alone": "because it is the first"}
        file = self.tmp / "rows.jsonl"
        file.write_text(json.dumps(line) + "\n", encoding="utf-8")
        code, out, err = self.run_(record, "many", "--file", str(file))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.kept()[LAMP]["first"])

    def test_what_a_program_drew_is_never_asked_for_links(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE)[0], 0)
        ctx = load_kb_context(self.kb, sources="skip")
        drawn = Rows.empty()
        drawn.set_table("node", [{**json.loads(WALK_ROW), "attrs_json": "{}", "origin": "extract"}])
        self.assertEqual(linking(drawn, ctx.pack, []).written, 0)


if __name__ == "__main__":
    unittest.main()
