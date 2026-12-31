"""What is written by hand goes in linked: its question is asked at once, and what is not linked is counted."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests
from gungye_wiki.adapters.questions_file import QuestionsFile
from gungye_wiki.adapters.vcs import auto_pull
from gungye_wiki.application.hygiene_uc import linking
from gungye_wiki.domain.model import Rows
from scripts import add_source, check, eval as eval_script, init, pack, record, words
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
LAMP_QUESTION = "who paints a shade by itself"
LAMP_ASKED = ("--say", "shade; paint", "--alone", "because it is the first", "--ask", LAMP_QUESTION)


class LinkedWhenWritten(unittest.TestCase):
    def setUp(self) -> None:
        required = mock.patch.object(record, "_not_linked", tests.REFUSAL)
        required.start()
        self.addCleanup(required.stop)
        self.tmp = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        docs, self.kb = self.tmp / "docs", str(self.tmp / "kb")
        docs.mkdir()
        (docs / "notes.md").write_text(NOTES, encoding="utf-8")
        for given in (("init", "-q", "-b", "main"), ("add", "-A"),
                      ("-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", "commit", "-qm", "s")):
            subprocess.run(("git", *given), cwd=docs, check=True)
        self.assertEqual(self.run_(init, "--pack", "packs/code-repo")[0], 0)
        self.assertEqual(self.run_(add_source, "notes", str(docs), "--kind", "doc")[0], 0)

    def run_(self, script, *args: str) -> tuple[int, str, str]:
        return run_script(script.main, *args, "--kb", self.kb)

    def node(self, row: str, place: str, *more: str) -> tuple[int, str, str]:
        return self.run_(record, "node", "--json", row, "--evidence", place, *more)

    def kept(self) -> dict[str, dict]:
        return {q["expected"][0]: q for q in QuestionsFile(Path(self.kb)).read()}

    def rows(self) -> Rows:
        ctx = load_kb_context(self.kb, sources="skip")
        with ctx.codec.look(str(ctx.dump_dir)) as unit:
            return unit.everything()

    def stored(self, node: str) -> bool:
        return self.rows().get("node", (node,)) is not None

    def review_all(self, node: str) -> tuple[int, str, str]:
        """What a reviewer does who passes every word of the row."""
        code, out, err = self.run_(words, "--review", "--row", node)
        self.assertEqual(code, 0, out + err)
        verdicts = [{"row_key": w["row_key"], "row_sha256": w["row_sha256"], "verdict": "pass", "reason": "people say it"}
                    for w in json.loads(out)["words"]]
        file = self.tmp / "verdicts.json"
        file.write_text(json.dumps(verdicts), encoding="utf-8")
        return self.run_(words, "--judge", str(file))

    def test_words_that_would_bring_the_row_first_wait_for_a_review_and_the_question_is_asked_again(self) -> None:
        code, out, err = self.node(LAMP_ROW, SHADE, *LAMP_ASKED)
        self.assertEqual(code, 0, out + err)

        code, out, err = self.node(WALK_ROW, ARM, *WALK_ASKED)
        self.assertEqual(code, 7, out + err)
        self.assertIn("2 words wait for a review", err)
        self.assertIn(f"--review --row {WALK}", err)
        self.assertTrue(self.stored(WALK), "what was written stays")
        self.assertEqual((self.kept()[WALK]["first"], self.kept()[WALK]["waits"]), (False, True))
        said = self.run_(check)[1]
        self.assertIn("1 of 2 items written by hand wait only for the review of their words", said)
        self.assertNotIn("are not linked", said)

        code, out, err = self.review_all(WALK)
        self.assertEqual(code, 0, out + err)
        self.assertIn(f"{WALK} came first", out)
        self.assertTrue(self.kept()[WALK]["first"])
        self.assertNotIn("waits", self.kept()[WALK])
        self.assertNotIn("linked:", self.run_(check)[1])
        code, out, err = self.run_(eval_script)
        self.assertEqual(code, 0, out + err)

    def test_a_question_with_words_that_stand_nowhere_names_them_and_what_came_instead(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        code, out, err = self.node(WALK_ROW, ARM, "--say", "follow", "--alone", "because nothing stands beside it yet",
                                   "--ask", "where does the shade trail")
        self.assertEqual(code, 6, out + err)
        self.assertIn(f"{LAMP} (The lamp paints the shade) came first", err)
        self.assertIn("Nothing was written", err)
        self.assertIn("stand nowhere in its name, summary or --say: shade, trail", err)
        self.assertFalse(self.stored(WALK))
        self.assertNotIn(WALK, self.kept())

    def test_a_row_that_would_not_be_linked_is_refused_and_told_what_to_add(self) -> None:
        code, out, err = self.node(LAMP_ROW, SHADE)
        self.assertEqual(code, 2, out + err)
        for said in (f"{LAMP} (The lamp paints the shade) is not stored: no neighbour, no everyday words, no question",
                     "--alone 'because it is the first item of this wiki'", "--say '", "--ask '"):
            self.assertIn(said, err)
        self.assertFalse(self.stored(LAMP))
        self.assertFalse((Path(self.kb) / "questions.jsonl").exists())

        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        (Path(self.kb) / "kb.db").unlink(missing_ok=True)  # the items are found in the rows, not in a database built earlier
        code, out, err = self.node(WALK_ROW, ARM, "--say", "follow")
        self.assertEqual(code, 2, out + err)
        self.assertIn("is not stored: no neighbour, no question", err)
        self.assertIn(f"items found by its words: {LAMP}", err)
        self.assertIn(LAMP, err)
        self.assertNotIn("--say '", err)
        self.assertEqual(self.node(LAMP_ROW, SHADE)[0], 0, "an item that is linked is written again as before")

    def test_a_row_that_is_looked_up_by_its_fields_needs_none_of_them(self) -> None:
        made = self.tmp / "events"
        made.mkdir()
        (made / "pack.toml").write_text('name = "events"\nversion = "0.1.0"\ndescription_ko = "records"\n', encoding="utf-8")
        types = '[types.event]\nlabel_ko = "event"\nlooked_up_by_fields = true\nfields = { who = "text?" }\n'
        (made / "types.toml").write_text(types, encoding="utf-8")
        cited = '[kinds.doc]\nadapter = "doc"\nnode_types = ["event"]\nauthority = 2\nlocator_schema = { doc_id = "text", section = "text", paragraph = "int" }\n'
        (made / "evidence.toml").write_text(cited, encoding="utf-8")  # or no section of a document can support such a row
        for given in (("init", "-q"), ("add", "events"), ("-c", "user.name=n", "-c", "user.email=n@example.com",
                                                           "-c", "commit.gpgsign=false", "commit", "-qm", "pack")):
            subprocess.run(("git", *given), cwd=self.tmp, check=True)
        code, out, err = self.run_(pack, "add", str(made), "--apply")
        self.assertEqual(code, 0, out + err)
        event = {"id": "event.one", "type": "event", "label": "a request", "summary": "somebody asked", "attrs_json": {},
                 "origin": "agent", "confidence": "heuristic"}
        code, out, err = self.node(json.dumps(event), SHADE)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("not linked", out + err)
        self.assertNotIn("not linked", self.run_(check)[1])
        code, out, err = self.node(json.dumps(event), SHADE, "--ask", "who paints a shade by itself", "--alone", "a record")
        self.assertEqual(code, 0, out + err)
        self.assertIn("was not asked", err)
        code, out, err = self.node(LAMP_ROW, SHADE)
        self.assertEqual(code, 2, out + err)
        self.assertNotIn("looked_up_by_fields", out + err)
        self.assertNotIn("event.one", err)

    def test_record_started_as_a_process_refuses_too(self) -> None:
        script = Path(record.__file__)
        call = [sys.executable, str(script), "node", "--json", LAMP_ROW, "--evidence", SHADE, "--kb", self.kb]
        done = subprocess.run(call, cwd=script.parents[1], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 2, done.stdout + done.stderr)
        self.assertIn("is not stored", done.stderr)
        self.assertFalse(self.stored(LAMP))
        done = subprocess.run([*call, *LAMP_ASKED], cwd=script.parents[1], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(self.stored(LAMP))

    def test_a_line_of_a_file_without_them_stops_the_whole_file(self) -> None:
        file = self.tmp / "rows.jsonl"
        file.write_text(json.dumps({"table": "node", "row": json.loads(LAMP_ROW), "evidence": [SHADE]}) + "\n", encoding="utf-8")
        code, out, err = self.run_(record, "many", "--file", str(file))
        self.assertEqual(code, 2, out + err)
        for said in ("line 1:", '"say": "', '"ask": "', '"alone": "'):
            self.assertIn(said, err)
        self.assertFalse(self.stored(LAMP))

    def test_an_older_row_that_is_not_linked_is_written_again_and_said_to_be_so(self) -> None:
        with mock.patch.object(record, "_not_linked", lambda *_: ({}, 0)):
            self.assertEqual(self.node(LAMP_ROW, SHADE)[0], 0)
        said = f"{LAMP} is stored but not linked: no neighbour, no everyday words, no question"
        code, out, err = self.node(LAMP_ROW, SHADE)
        self.assertEqual(code, 0, out + err)
        self.assertIn(said, err)
        file = self.tmp / "rows.jsonl"
        lines = [{"table": "node", "row": json.loads(row), "evidence": [place]} for row, place in ((LAMP_ROW, SHADE), (WALK_ROW, ARM))]
        file.write_text("\n".join(map(json.dumps, lines)) + "\n", encoding="utf-8")
        code, out, err = self.run_(record, "many", "--file", str(file))
        self.assertEqual(code, 2, out + err)
        self.assertIn("line 2:", err)
        self.assertNotIn("line 1:", err)
        file.write_text(json.dumps(lines[0]) + "\n", encoding="utf-8")
        code, out, err = self.run_(record, "many", "--file", str(file))
        self.assertEqual(code, 0, out + err)
        self.assertIn(said, err)
        self.assertIn("1 of 1 items written by hand are not linked", self.run_(check)[1])

    def test_what_is_kept_of_a_row_that_is_gone_does_not_link_a_new_one(self) -> None:
        left = {"question": LAMP_QUESTION, "expected": [LAMP], "first": True, "alone": "because it was the first"}
        (Path(self.kb) / "questions.jsonl").write_text(json.dumps(left) + "\n", encoding="utf-8")
        code, out, err = self.node(LAMP_ROW, SHADE, "--say", "shade")
        self.assertEqual(code, 2, out + err)
        self.assertIn("is not stored: no neighbour, no question", err)
        self.assertFalse(self.stored(LAMP))

    def test_a_relation_that_does_not_fit_writes_nothing(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        code, out, err = self.node(WALK_ROW, ARM, "--to", "contains", LAMP, "--say", "arm", "--ask", "shade arm")
        self.assertEqual(code, 1, out + err)
        self.assertIn("the relation contains:", err)
        self.assertFalse(self.stored(WALK))
        self.assertEqual(list(self.kept()), [LAMP], "the question of the refused row is not kept")

    def test_a_relation_and_the_words_go_in_with_the_row(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        decided = json.dumps({"id": "decision.ghost-light", "type": "decision", "label": "Keep the light", "summary": "The light stays on at night.",
                              "attrs_json": {"state": "open", "question": "keep it?", "owner": "maker", "default": "none"},
                              "origin": "agent", "confidence": "heuristic"})
        code, out, err = self.node(decided, SHADE, "--to", "decides", LAMP, "--say", "switch off", "--ask", "what stays on at night")
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.kept()["decision.ghost-light"]["first"], True)
        self.assertNotIn("decision.ghost-light is stored but not linked", err)

    def test_the_lines_of_a_file_take_the_same(self) -> None:
        line = {"table": "node", "row": json.loads(LAMP_ROW), "evidence": [SHADE], "say": "shade", "ask": LAMP_QUESTION,
                "alone": "because it is the first"}
        file = self.tmp / "rows.jsonl"
        file.write_text(json.dumps(line) + "\n", encoding="utf-8")
        code, out, err = self.run_(record, "many", "--file", str(file))
        self.assertEqual(code, 0, out + err)
        self.assertTrue(self.kept()[LAMP]["first"])

    def test_words_of_an_older_row_need_a_choice(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        said = ("--say", "shade; follow", "--alone", "because nothing stands beside it yet", "--ask", "shade arm")
        code, out, err = self.node(WALK_SAID, ARM, *said)
        self.assertEqual(code, 1, out + err)
        for shown in (f"older  {LAMP}: The lamp paints the shade", f"this   {WALK}: Following the walker", "--merge-into"):
            self.assertIn(shown, err)
        self.assertFalse(self.stored(WALK))

        code, out, err = self.node(WALK_SAID, ARM, *said, "--reason", "one is the lamp's work, one the walker's arm")
        self.assertIn(code, (0, 7), out + err)
        self.assertTrue(self.stored(WALK))

    def test_the_same_thing_goes_into_the_older_row(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        code, out, err = self.node(WALK_ROW, ARM, "--merge-into", LAMP, "--say", "follow", "--ask", "who follows the walker")
        self.assertIn(code, (0, 6, 7), out + err)
        self.assertFalse(self.stored(WALK))
        rows = self.rows()
        self.assertEqual(len(rows.find("evidence", row_key=f"node:{LAMP}")), 2)
        self.assertIn("follow", [t["term"] for t in rows.find("term", concept=f"say.{LAMP}")])
        self.assertEqual({q["question"] for q in QuestionsFile(Path(self.kb)).read()}, {LAMP_QUESTION, "who follows the walker"})

    def test_a_question_that_only_repeats_the_name_is_refused(self) -> None:
        code, out, err = self.node(LAMP_ROW, SHADE, "--ask", "the lamp shade")
        self.assertEqual(code, 2, out + err)
        self.assertIn("only repeats the name", err)
        self.assertFalse(self.stored(LAMP))

    def test_the_file_takes_the_later_of_two_lines_and_check_names_a_row_that_is_gone(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        file = Path(self.kb) / "questions.jsonl"
        gone = {"question": "where did it go", "expected": ["rule.gone"], "first": True}
        again = {**self.kept()[LAMP], "first": False}
        with file.open("a", encoding="utf-8") as out:
            out.write(json.dumps(gone) + "\n" + json.dumps(again) + "\n")
        self.assertFalse(self.kept()[LAMP]["first"])
        self.assertIn("rows that are not there (deleted or renamed): rule.gone", self.run_(check)[1])
        self.assertIn("questions.jsonl merge=union", (Path(self.kb) / ".gitattributes").read_text(encoding="utf-8"))

    def test_the_questions_travel_when_a_wiki_is_pulled_by_itself(self):
        repo, kb = self.tmp, Path(self.kb)
        self.assertEqual(auto_pull._check_scope(repo, kb, ["kb/questions.jsonl"]), "")
        self.assertIn("kb/.gitattributes", auto_pull._check_scope(repo, kb, ["kb/.gitattributes"]))

    def test_what_a_program_drew_is_never_asked_for_links(self) -> None:
        self.assertEqual(self.node(LAMP_ROW, SHADE, *LAMP_ASKED)[0], 0)
        ctx = load_kb_context(self.kb, sources="skip")
        drawn = Rows.empty()
        drawn.set_table("node", [{**json.loads(WALK_ROW), "attrs_json": "{}", "origin": "extract"}])
        self.assertEqual(linking(drawn, ctx.pack, []).written, 0)


if __name__ == "__main__":
    unittest.main()
