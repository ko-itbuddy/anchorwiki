"""Every kind of question that query.py, answer.py and eval.py take reads by index. A new option has to be put into one of the lists here."""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.domain.grouping import Group  # noqa: E402
from gungye_wiki.domain.logical_form import VALID_OPERATORS  # noqa: E402
from scripts import answer, build, fetch, query  # noqa: E402
from scripts import eval as eval_cli  # noqa: E402
from tests.hosted import accept_places  # noqa: E402
from tests.test_groups_store import A, B, C, D, GroupCase  # noqa: E402
from tests.test_fresh_read import GitKBCase, commit_push  # noqa: E402
from tests.test_query_alignment import _shop_kb_copy  # noqa: E402
from tests.test_lookups_use_an_index import Watch  # noqa: E402

LIBRARY, SHOP = ROOT / "examples" / "town-library", ROOT / "examples" / "shop"
PLAN_STEPS = [
    {"op": "Seed", "args": {"text": "이용규칙"}, "out": "s"},
    {"op": "Seed", "args": {"text": "연체료"}, "out": "t"},
    {"op": "Expand", "args": {"var": "s", "dir": "both", "depth": 2}, "out": "g"},
    {"op": "Path", "args": {"a": "s", "b": "t", "max": 4}, "out": "p"},
    {"op": "Chunks", "args": {"var": "s"}, "out": "c"},
    {"op": "Filter", "args": {"var": "s", "field": "type", "op": "==", "value": "regulation"}, "out": "f"},
    {"op": "Sort", "args": {"var": "s", "field": "id"}, "out": "o"},
    {"op": "Count", "args": {"var": "s", "by": "type"}, "out": "n"},
    {"op": "Source", "args": {"var": "s", "context": 5}, "out": "q"},
    {"op": "Drift", "args": {"var": "s"}, "out": "d"},
    {"op": "Output", "args": {"vars": ["s", "g", "p", "c", "f", "o", "n", "q", "d"]}, "out": "out"},
]
PLAN = {"question": "이용규칙", "steps": PLAN_STEPS}
WORDS = "이용규칙"
# Option -> what is asked with it. The question stands in front unless the first word is "".
ASKED: dict[str, tuple[str, ...]] = {
    "question": (), "--no-align": ("--no-align",), "--include-stale": ("--include-stale",), "--include-refuted": ("--include-refuted",),
    "--topic": ("--topic",), "--select": ("--topic", "--select", "1"),
    "--type": ("--type", "regulation"), "--category": ("--category", "doc"), "--exclude-category": ("--exclude-category", "code"),
    "--source": ("--source", "lib-rules"), "--exclude-source": ("--exclude-source", "other"), "--confidence": ("--confidence", "confirmed"),
    "--reviewed": ("--reviewed", "refuted"),
    "--where": ("--where", "effective_from >= 2025-01-01"), "--include-unknown": ("--where", "effective_from >= 2025-01-01", "--include-unknown"),
    "--created-since": ("--created-since", "2020-01-01"), "--created-until": ("--created-until", "2099-01-01"),
    "--updated-since": ("--updated-since", "2020-01-01"), "--updated-until": ("--updated-until", "2099-01-01"),
    "--deleted": ("", "--deleted"), "--deleted-since": ("", "--deleted-since", "2020-01-01"), "--deleted-until": ("", "--deleted-until", "2099-01-01"),
    "--tz": ("--updated-since", "2020-01-01", "--tz", "+09:00"),
    "--sort": ("--type", "regulation", "--sort", "updated"), "--desc": ("--type", "regulation", "--sort", "updated", "--desc"),
    "--asc": ("--type", "regulation", "--sort", "updated", "--asc"), "--limit": ("--type", "regulation", "--limit", "1"),
    "--after": ("--type", "regulation", "--limit", "1", "--after", "reg.이용규칙"),
}
ONLY = {query: {"--quick": ("--quick",), "--json": ("", "--type", "regulation", "--json"), "--relations": ("--json", "--relations")},
        answer: {"--format": ("--format", "json"), "--json": ("--json",), "--all-rows": ("--all-rows",), "--relations": ("--format", "json", "--relations")}}
# These need a pack with decisions and calculated groups.
# answer.py searches as query.py does (`query_view`), so a few kinds show what it reads besides.
OF_ANSWER = {"question", "--include-stale", "--where", "--sort", "--format", "--json", "--all-rows", "--relations", "--plan", "--topic", "--select"}
GROUPED = {"--state": ("--state", "valid"), "--in-force": ("--in-force",), "--group": ("--group", "reading"), "--group-of": ("--group-of", A), "--global": ("--global",),
           "--global-words": ("--global", "--global-words", "read"), "--global-sql": ("--global", "--global-sql", "FILE")}
# Options that ask nothing of the store, or are asked elsewhere in this file or in test_lookups_use_an_index.py.
ELSEWHERE = {"--help", "--kb", "--sync", "--offline", "--debug", "--plan", "--validate-file", "--against", "--max-bytes", "--all-warnings", "--place", "--as-files",
             "--in-parts", "--every-passage", "--part", "--of", "--read", "--every-kb"}
# Who asks > method of the store: the tables read whole.
READ_WHOLE = {
    # The wide search joins every row of the wiki in memory. It is the one search without an index.
    "wide_uc.py search_wide > load_all": {"node", "edge", "chunk", "evidence", "concept", "concept_rel", "term", "node_concept", "chunk_node", "review", "former_name"},
    # A question by the state of decisions is about all of them, and the table holds what is found of decisions and nothing else.
    "findings.py every > findings": {"finding_decision"},
}
# It measures the answers for the state of all rows, and tries them without the words that the wiki gave itself. Its questions read by index.
OF_EVAL = {
    f"{who} > rows_in": {"node", "edge", "chunk", "evidence", "concept", "concept_rel", "term", "node_concept", "chunk_node", "review", "former_name"}
    for who in ("eval.py main",)
}


def setUpModule() -> None:
    cache = unittest.enterModuleContext(tempfile.TemporaryDirectory())
    unittest.enterModuleContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=cache))


def options_of(command) -> set[str]:
    found: set[str] = set()

    class Stop(Exception):
        pass

    def parse(parser, *_args, **_more):
        found.update((a.option_strings or [a.dest])[0] for a in parser._actions)
        raise Stop

    with mock.patch.object(argparse.ArgumentParser, "parse_args", parse), redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
        try:
            command.main([])
        except (Stop, SystemExit):
            pass
    return {"--help" if o == "-h" else o for o in found}


class Case(unittest.TestCase):
    kb: Path

    def new(self, watch: Watch, known: dict[str, set[str]]) -> None:
        listed = {(table, who) for who, tables in known.items() for table in tables}
        new = {k: sql for k, sql in watch.found.items() if k not in listed}
        self.assertFalse(new, "read whole:\n" + "\n".join(f"  {t} by {who}\n    {sql[:160]}" for (t, who), sql in sorted(new.items())))
        self.assertFalse(listed - watch.found.keys(), "no longer read whole: take them out of the list")

    def run_command(self, command, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = command.main([*args, "--kb", str(self.kb)])
        return code, out.getvalue()


class StemmedQuestion(GitKBCase):
    def test_each_question_command_reports_the_passage_and_stem_match(self) -> None:
        commit_push(self.author, {"docs/guide.md": "# 복구\n\n백업을 확인하세요.\n"}, "add recovery guide")
        self.ok("add_source", "guide", str(self.user / "docs"), "--kind", "doc", "--titles-only")
        for command in ("fetch", "ingest", "extract", "build"):
            self.ok(command)
        for command in ("answer", "ask", "query"):
            with self.subTest(command=command):
                result = json.loads(self.ok(command, "복구했다", "--json", "--offline"))
                self.assertTrue(any("복구" in str(fact) for fact in result["facts"]), result["facts"])
                self.assertIn("복구했다 → 복구로 찾음", result["about"])
                self.assertIn("복구했다 → 복구로 찾음", self.ok(command, "복구했다", "--offline"))


class EveryOption(Case):
    def setUp(self) -> None:
        home = Path(self.enterContext(tempfile.TemporaryDirectory())) / "town-library"
        shutil.copytree(LIBRARY, home, ignore=shutil.ignore_patterns("kb.db*", ".state", "eval.blind.json"))
        self.kb = home / "kb"
        accept_places(self, self.kb, home)
        for command in (fetch, build):
            code, said = self.run_command(command)
            self.assertEqual(code, 0, said)
        self.assertEqual(self.run_command(query, WORDS)[0], 0)  # makes the view from all rows; every later question is looked at here

    def test_every_option_is_in_a_list(self) -> None:
        for command in (query, answer):
            self.assertEqual(options_of(command) - ELSEWHERE - ASKED.keys() - GROUPED.keys() - ONLY[command].keys(), set(), command.__name__)
        self.assertEqual({step["op"] for step in PLAN_STEPS}, VALID_OPERATORS)

    def test_each_reads_by_index(self) -> None:
        plan = self.kb.parent / "plan.json"
        plan.write_text(json.dumps(PLAN), encoding="utf-8")
        watch, making, bad = Watch(), Watch(), []  # a view with refuted rows is asked for rarely and made each time
        for command in (query, answer):
            for name, more in {**ASKED, **ONLY[command], "--plan": ("", "--plan", str(plan))}.items():
                if command is answer and name not in OF_ANSWER:
                    continue
                asked = more[1:] if more[:1] == ("",) else (WORDS, *more)
                looks = making if "refuted" in " ".join(asked) else watch
                before = looks.statements
                with looks.on():
                    code, said = self.run_command(command, *asked)
                if code or (looks.statements == before and not name.startswith("--deleted")):
                    bad.append((command.__name__, name, code, looks.statements - before, said[:300]))
        self.assertEqual(bad, [])
        self.new(watch, {})
        self.assertEqual({who.split(" > ")[1] for _, who in making.found}, {"rows_in", "times_in", "notes"})


class Groups(GroupCase, Case):
    def test_each_reads_by_index(self) -> None:
        self.group(lambda nodes, edges, seed=0: ("by-file", "1", [Group("reading", "reading", (A, D)), Group("rest", "rest", (B, C))]))
        self.assertEqual(self.cli(build)[0], 0)
        self.assertEqual(self.cli(query, "read")[0], 0)  # makes the view
        file = Path(self.kb) / "select.sql"
        file.write_text(f"SELECT id FROM node WHERE id = '{A}'", encoding="utf-8")
        watch = Watch()
        for command in (query, answer):
            for name, more in GROUPED.items():
                if name.startswith("--global") and command is answer:
                    continue
                with self.subTest(name, command=command.__name__), watch.on():
                    asked = [str(file) if m == "FILE" else m for m in more]
                    code, said = self.cli(command, *([] if name == "--group-of" else ["read"]), *asked)
                    self.assertEqual(code, 0, said)
        self.new(watch, READ_WHOLE)


class Scored(Case):
    def test_a_set_of_questions_reads_by_index(self) -> None:
        self.kb = _shop_kb_copy(self)[0]
        accept_places(self, self.kb, SHOP / "code", SHOP / "docs")
        self.run_command(eval_cli, "--eval", str(SHOP / "eval.dev.json"))  # fills the database of a wiki that is new here, and makes the view
        watch = Watch()
        with watch.on():
            code, said = self.run_command(eval_cli, "--eval", str(SHOP / "eval.dev.json"))
        self.assertIn(code, (0, 1), said)
        self.assertGreater(watch.statements, 0, said)
        self.new(watch, OF_EVAL)


if __name__ == "__main__":
    unittest.main()
