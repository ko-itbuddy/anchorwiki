"""A key that a knowledge base holds, from an older version or from somebody else, is in no output of `answer.py` and `query.py`."""

from __future__ import annotations

import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.application import wide_uc, words_first_uc
from gungye_wiki.domain import redaction
from gungye_wiki.domain.themes import Place, Theme
from scripts import add_source, answer, build, delete, fetch, ingest, init, peers, query, record, review, words
from tests.test_peers import run

INVENTED = "gh" + "p_" + "a1B2" * 9  # invented
SOURCE = f"minutes {INVENTED}"
LOOSE = "0a1b2c3d" * 4  # invented; beside `token=` only the rows' strict masking knows it, not the last one of the output
Q = "who opens the lamp"
NAME = "decision.lamp_hours"
PLAN = {"question": Q, "steps": [
    {"op": "Seed", "args": {"text": Q}, "out": "a"}, {"op": "Expand", "args": {"var": "a", "dir": "both", "depth": 1}, "out": "b"},
    {"op": "Chunks", "args": {"var": "b"}, "out": "c"}, {"op": "Source", "args": {"var": "a", "context": 5}, "out": "d"},
    {"op": "Output", "args": {"vars": ["a", "b", "c", "d"]}, "out": "out"}]}
# Every way to ask. A new option has to be added here, so that somebody looks at what it prints.
BOTH = [
    (Q, "--offline"), (Q, "--topic"), (Q, "--topic", "--select", "1"),
    (Q,), (Q, "--no-align"), (Q, "--sync", "always"), (Q, "--include-stale"), (Q, "--include-refuted"), ("--plan", "PLAN"), (NAME,), (f"what replaces {NAME}",),
    (Q, "--type", "decision"), (Q, "--category", "decision"), (Q, "--exclude-category", "code"), (Q, "--source", SOURCE), (Q, "--exclude-source", "other"), (Q, "--confidence", "heuristic"), (Q, "--reviewed", "no"), (Q, "--state", "valid"), (Q, "--in-force"),
    ("--where", "decided_by = owner"), ("--created-since", "7d", "--created-until", "today", "--tz", "+09:00"), ("--updated-since", "7d", "--updated-until", "today"),
    (Q, "--updated-since", "7d", "--include-unknown"), ("--type", "decision", "--sort", "created", "--asc", "--limit", "1"), ("--type", "decision", "--sort", "updated", "--desc"),
    ("--type", "decision", "--limit", "1", "--after", NAME), ("--deleted",), ("--deleted-since", "7d", "--deleted-until", "today"),
]
# The wide search: groups need a grouper, so it is tried with a SELECT only, which reaches the ids, places and words it shows
ONLY_QUERY = [(Q, "--global", "--global-words", "lamp", "--global-sql", "SELECT"), (Q, "--quick"), (Q, "--quick", "--global", "--global-sql", "SELECT"),
              (Q, "--json"), (Q, "--json", "--relations"), ("--plan", "PLAN", "--json"), (Q, "--include-stale", "--json"), (Q, "--source", SOURCE, "--json"), ("--type", "decision", "--json"), ("--deleted", "--json")]
ONLY_ANSWER = [(Q, "--json"), (Q, "--json", "--relations"), (Q, "--json", "--in-parts"), (Q, "--relations", "--format", "json"), (Q, "--all-rows"), (Q, "--all-warnings"), (Q, "--in-parts"), (Q, "--in-parts", "--every-passage"), (Q, "--in-parts", "--every-passage", "--source", SOURCE)]
WORD_EXPORTS = (
    ("--export",), ("--export", "--format", "tsv"), ("--export", "--format", "json"),
    ("--export", "--status", "pending"), ("--export", "--json"),
    ("--export", "--format", "json", "--status", "pending", "--json"),
)
LEFT_OUT = {
    "--every-kb": "has a test of its own here",
    "--help": "prints no row", "--debug": "prints nothing; tests/test_debug_log.py looks into the log", "--kb": "added to every call", "--format": "every call runs in both forms", "--validate-file": "reads a file of the user", "--against": "the same",
    "--group": "needs groups, which a grouper makes", "--group-of": "the same", "--part": "tried with the parts", "--as-files": "the same", "--max-bytes": "prints less of the same, and its file is masked; tests/test_short_answer.py", "--place": "leaves out what holds a key; tests/test_places.py", "--of": "the same", "--read": "the same",
}


class KeysStayHiddenTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.kb = str(top / "kb")
        (top / "minutes").mkdir()
        (top / "minutes" / "a.md").write_text(f"# House\n\n## Lamp\n\nThe lamp opens with {INVENTED} at night.\n\n## Door\n\nThe door of the lamp is green.\n", encoding="utf-8")
        later = top / "minutes" / "b.md"
        later.write_text(f"# Shed\n\n## Lamp\n\nThe lamp of the shed is red, {INVENTED}.\n", encoding="utf-8")
        cls.plan = top / "plan.json"
        cls.plan.write_text(json.dumps(PLAN), encoding="utf-8")
        cls.select = top / "select.sql"
        cls.select.write_text("SELECT id FROM node", encoding="utf-8")
        valid = json.dumps({"state": "valid", "decided_on": "2026-01-05", "decided_by": "owner"})

        def decide(name: str, label: str, place: str = "a.md:House > Lamp") -> None:
            row = {"id": f"decision.{name}", "type": "decision", "label": label, "summary": f"The lamp opens with {INVENTED}.", "attrs_json": valid, "origin": "agent", "confidence": "heuristic"}
            cls.ok(record, "node", "--json", json.dumps(row), "--evidence", f"{SOURCE}:{place}")

        with mock.patch.object(redaction, "_TOKEN", re.compile(r"(?!)")):  # as a version did that knew no such keys
            cls.ok(init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private")
            cls.ok(add_source, SOURCE, "../minutes", "--kind", "minutes")
            for script in (fetch, ingest):
                cls.ok(script)
            for name in ("lamp_hours", "lamp_old", "lamp_wrong", "lamp_gone"):
                decide(name, f"{name} {INVENTED}")
            cls.ok(words, "--row", NAME, "--add", INVENTED)
            decide("lamp_shed", f"lamp_shed {INVENTED}", "b.md:Shed > Lamp")
            decide(f"lamp_{INVENTED}", "lamp in a name")  # a key in an id, which the wide search shows as its place and row
            edge = {"src": NAME, "rel": "replaces", "dst": "decision.lamp_old", "origin": "agent", "confidence": "heuristic"}
            cls.ok(record, "edge", "--json", json.dumps(edge), "--evidence", f"{SOURCE}:a.md:House > Lamp")
            cls.ok(build)
            cls.ok(review, "add", "--row-key", "node:decision.lamp_wrong", "--verdict", "refuted", "--reason", "no")
            cls.ok(delete, "node:decision.lamp_gone", "--reason", "no", "--apply")
            cls.ok(build)
        later.write_text(f"# Shed\n\n## Lamp\n\nThe lamp of the shed is blue, {INVENTED}.\n", encoding="utf-8")

    @classmethod
    def ok(cls, script, *args: str) -> str:
        code, *said = run(script, *args, "--kb", cls.kb)
        assert code == 0, (script.__name__, args, said)
        return "".join(map(str, said))

    def look(self, script, *args: str, holds_text: bool = True) -> str:
        args = tuple(str(self.plan) if a == "PLAN" else str(self.select) if a == "SELECT" else a for a in args)
        code, *said = run(script, *args, "--kb", self.kb)
        said = "".join(map(str, said))
        self.assertIn(code, (0, 1), (args, said))
        self.assertNotIn(INVENTED, said, (script.__name__, args))
        if holds_text:  # without a mask the key was never there, and nothing was tried
            self.assertIn(redaction.MASK, said, (script.__name__, args))
        return said

    def test_every_way_to_ask(self) -> None:
        for script, ways in ((answer, [*BOTH, *ONLY_ANSWER]), (query, [*BOTH, *ONLY_QUERY])):
            for way in ways:
                for form in ((), ("--format", "json")) if script is answer else ((),):
                    with self.subTest(script=script.__name__, way=way, form=form):
                        self.look(script, *way, *form, holds_text="--in-parts" not in way)  # that one only counts

    def test_words_exports_mask_saved_terms(self) -> None:
        for way in WORD_EXPORTS:
            with self.subTest(way=way):
                self.assertNotIn(INVENTED.lower(), self.look(words, *way))

    def test_the_wide_search_masks_its_rows_before_it_prints(self) -> None:
        # What it prints is masked once more, so this looks at what it hands on, with a value only the rows' strict masking knows.
        key = f"token={LOOSE}"
        i = f"rule.x {key}"
        found = wide_uc.Wide(
            places=(Place(f"{i} {key}", (i,), True, True),), total=1, themes=(Theme(f"g {key}", 1.0, (key,), (i,)),),
            heads={f"g {key}": {"label": key, "size": 1, "current": True}}, rows={i: {"id": i, "confidence": "heuristic"}},
            at={i: f"docs:{key}.md"}, status={i: "changed"}, selected=1, notes=(key,))
        self.assertIn(LOOSE, wide_uc.wide_text(found))  # so the next line tries something
        self.assertNotIn(LOOSE, wide_uc.wide_text(wide_uc._hidden(found)))

    def test_the_quick_search_masks_its_rows_before_it_prints(self) -> None:
        key = f"token={LOOSE}"
        i = f"rule.x {key}"
        store = mock.Mock()
        place = [{"source": SOURCE, "locator_json": json.dumps({"path": f"docs {key}"})}]
        store.evidence_of.side_effect = lambda keys: {row: place for row in keys}
        quick = words_first_uc.Quick(places=((f"file {key}", (i,)),), rows={i: {"id": i, "confidence": "heuristic"}}, status={}, added=(key,), match=key)
        said = words_first_uc.quick_text(store, quick, 5, note=f"why: {key}")
        self.assertIn("[note] why: ", said)
        self.assertIn(redaction.MASK, said)
        self.assertNotIn(LOOSE, said)

    def test_a_changed_original_is_named_without_the_key(self) -> None:
        for script in (answer, query):
            self.assertIn("lamp_shed", self.look(script, "lamp_shed", "--include-stale"))
            self.look(script, "lamp_shed")

    def test_every_part_and_what_a_reader_chose(self) -> None:
        begun = json.loads(self.look(answer, Q, "--in-parts", "--format", "json", holds_text=False))["reading"]
        part = self.look(answer, Q, "--in-parts", "--of", begun["id"], "--part", "1")
        self.assertIn(f"The lamp opens with {redaction.MASK}", part)
        marks = re.findall(r"(?m)^\[(\w+)\] ", part)
        self.assertEqual(len(marks), begun["passages"])
        self.assertGreater(begun["of_facts"], 1)
        for form in ((), ("--format", "json")):
            self.look(answer, Q, "--in-parts", "--as-files", *form, holds_text=False)
            (written,) = Path(self.kb, ".state", "reading").rglob("part-*.txt")
            self.assertEqual(written.read_text(encoding="utf-8").strip(), part.strip())  # masked like what is printed
            said = self.look(answer, Q, "--in-parts", "--of", begun["id"], "--read", "1: " + " ".join(f"{m}+" for m in marks), *form)
            self.assertIn(NAME, said)
            self.assertIn(f"The lamp opens with {redaction.MASK}", said)

    def test_asking_every_kb(self) -> None:
        self.ok_alone(peers, "add", self.kb)
        for form in ((), ("--format", "json")):
            said = self.ok_alone(answer, Q, "--every-kb", *form)
            self.assertNotIn(INVENTED, said, form)
            self.assertIn(redaction.MASK, said, form)

    @staticmethod
    def ok_alone(script, *args: str) -> str:
        code, *said = run(script, *args)
        assert code == 0, (script.__name__, args, said)
        return "".join(map(str, said))

    def test_every_option_is_tried_here(self) -> None:
        for script, ways in ((answer, [*BOTH, *ONLY_ANSWER]), (query, [*BOTH, *ONLY_QUERY])):
            there = set(re.findall(r"(?m)^  (?:-\w, )?(--[a-z-]+)", run(script, "--help")[1]))
            self.assertGreater(len(there), 20)
            self.assertEqual(there - {word for way in ways for word in way} - set(LEFT_OUT), set(), script.__name__)


if __name__ == "__main__":
    unittest.main()
