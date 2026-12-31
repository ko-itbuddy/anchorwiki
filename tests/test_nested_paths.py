"""A source folder `code` with `code/app.py` and `code/code/app.py`: a path never names the wrong one."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tests  # noqa: E402, F401 - settings of its own
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402

from tests.living_codec import rows_here
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter
from gungye_wiki.adapters.vcs import git_facts
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source
from scripts import build, extract, fetch, ingest

OUTER = '"""Outer module."""\n\n\ndef outer_fee(a):\n    return a\n'
INNER = '"""Inner module."""\n\n\ndef inner_fee(b):\n    return b * 2\n'
NODE = "node:fn.app/{}::{}"


@contextlib.contextmanager
def old_version():
    """The old rule: a path that starts with the folder's name is read from the root."""

    def path_at(self: GitVersionControl, src: Source, sha: str, rel_path: str) -> str:
        own, from_root = self._readings(self._repo_and_prefix(src)[1], rel_path)
        return from_root or own

    no = {"has_nested": lambda *a: False, "is_misread": lambda *a: False}
    with mock.patch.multiple(GitVersionControl, _path_at=path_at, **no):
        yield


class NestedCase(GitKBCase):
    def setUp(self) -> None:
        super().setUp()
        self.both(OUTER, INNER)
        git(self.user, "pull", "-q")

    def both(self, outer: str, inner: str) -> str:
        return commit_push(self.author, {"code/app.py": outer, "code/code/app.py": inner}, "both")

    def rows(self):
        return rows_here(self.kb)

    def run_here(self, command, *args: str) -> str:
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = command.main([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, out.getvalue() + err.getvalue())
        return out.getvalue()

    def register_with_the_old_version(self) -> None:
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        with old_version():
            for command in (fetch, ingest, extract, build):
                self.run_here(command)

    def functions(self) -> set[str]:
        return {n["id"] for n in self.rows().table("node") if n["type"] == "function"}

    def check_line(self, name: str) -> str:
        return next(line for line in self.cli("check").stdout.splitlines() if name in line)


class NewKbTest(NestedCase):
    def test_each_file_keeps_its_own_text(self) -> None:
        self.register()
        self.assertEqual(self.functions(), {"fn.app/app.py::outer_fee", "fn.app/code/app.py::inner_fee"})
        summaries = {n["id"]: n["summary"] for n in self.rows().table("node") if n["type"] == "module"}
        self.assertEqual(summaries, {"mod.app/app.py": "Module app.py /** Outer module. */", "mod.app/code/app.py": "Module code/app.py /** Inner module. */"})
        chunks: dict[str, str] = {}
        for c in rows_here(self.kb, sources="read").table("chunk"):
            if c["source"] == "app":
                path = json.loads(c["locator_json"])["path"]
                chunks[path] = chunks.get(path, "") + c["text"]
        self.assertIn("outer_fee", chunks["app.py"])
        self.assertIn("inner_fee", chunks["code/app.py"])
        found = self.ok("query", "inner_fee")
        self.assertIn("code/app.py:4@", found)
        self.assertIn("return b * 2", found)
        self.assertTrue(self.check_line("C7_").startswith("ok"))
        self.assertTrue(self.check_line("C15_").startswith("ok"))

    def test_a_change_of_one_file_is_seen_for_that_file_only(self) -> None:
        self.register()
        for outer, inner, changed, kept in (
            (OUTER.replace("return a", "return a + 1"), INNER, "outer_fee", "inner_fee"),
            (OUTER, INNER.replace("* 2", "* 3"), "inner_fee", "outer_fee"),
        ):
            with self.subTest(changed=changed):
                self.both(outer, inner)
                self.assertIn("## 4b.", self.ok("answer", changed))
                self.assertNotIn("## 4b.", self.ok("answer", kept))
                self.assertIn("warnings=", self.check_line("C7_"))

    def test_the_inner_file_is_deleted_later(self) -> None:
        self.register()
        (self.author / "code/code/app.py").unlink()
        commit_push(self.author, {}, "inner file deleted")
        self.assertNotIn("return a", self.ok("query", "inner_fee"))
        self.assertIn("warnings=", self.check_line("C7_"))


class OldKbTest(NestedCase):
    def test_check_fails_until_the_wrong_rows_are_drawn_again(self) -> None:
        self.register_with_the_old_version()
        self.assertIn("fn.app/code/app.py::outer_fee", self.functions())  # the published defect
        self.assertTrue(self.check_line("C7_").startswith("FAIL"))
        self.assertIn("text of another file", self.check_line("C7_"))
        self.assertTrue(self.check_line("C15_").startswith("FAIL"))
        self.assertNotIn("code/app.py:4@", self.ok("query", "outer_fee"))

        self.ok("ingest")
        self.assertIn("dropped", self.ok("extract"))
        self.ok("build")
        self.assertEqual(self.functions(), {"fn.app/app.py::outer_fee", "fn.app/code/app.py::inner_fee"})
        self.assertTrue(self.check_line("C7_").startswith("ok"), self.check_line("C7_"))
        self.assertTrue(self.check_line("C15_").startswith("ok"), self.check_line("C15_"))
        self.assertTrue(self.check_line("C4_").startswith("ok"), self.check_line("C4_"))
        again = self.dumps()
        self.ok("extract")
        self.assertEqual(again, self.dumps())

    def test_a_row_that_a_person_relies_on_is_not_deleted(self) -> None:
        self.register_with_the_old_version()
        node = "fn.app/code/app.py::outer_fee"
        concept = {"key": "fee", "phrase": "fee", "confidence": "heuristic"}
        self.ok("record", "concept", "--json", json.dumps(concept))
        link = {"node_id": node, "concept": "fee", "evidence": "a person said so", "confidence": "heuristic"}
        self.ok("record", "node_concept", "--json", json.dumps(link))
        self.ok("ingest")
        self.ok("extract")
        self.assertIn(node, self.functions())
        self.assertTrue(self.check_line("C7_").startswith("FAIL"))
        self.assertIn(node, self.check_line("C7_"))

        # The two ways out that the check names: refute it, or record it from the file it is really in.
        before = {p: p.read_bytes() for p in (self.kb / "dumps").iterdir()}
        self.ok("review", "add", "--row-key", f"node:{node}", "--verdict", "refuted", "--reason", "no such function")
        self.assertNotIn(node, self.check_line("C7_"))
        for path, content in before.items():
            path.write_bytes(content)
        self.assertIn(node, self.check_line("C7_"))
        row = next(n for n in self.rows().table("node") if n["id"] == node)
        locator = Locator("code", {"path": "app.py", "line": 4, "line_end": 5})
        anchor = CodeEvidenceAdapter(GitVersionControl()).anchor(Source("app", "code", str(self.user / "code"), "main"), locator)
        evidence = {"kind": "code", "source": "app", "locator_json": locator.to_json(), "anchor_json": anchor.to_json()}
        self.ok("record", "node", "--json", json.dumps({**row, "origin": "agent"}), "--evidence", json.dumps(evidence), "--instead-of", "1")
        self.assertNotIn(node, self.check_line("C7_"))

    def test_extracting_without_reading_the_text_again_still_fails(self) -> None:
        self.register_with_the_old_version()
        self.ok("extract")
        self.assertIn("chunk:", self.check_line("C7_"))
        self.assertTrue(self.check_line("C7_").startswith("FAIL"))


class PathRuleTest(NestedCase):
    """The rule itself, and citations whose path was written from the root of the repository."""

    def setUp(self) -> None:
        super().setUp()
        self.vcs = GitVersionControl()
        self.src = Source("app", "code", str(self.author / "code"), "main")
        self.adapter = CodeEvidenceAdapter(self.vcs)

    def cite(self, path: str) -> tuple[Locator, Anchor]:
        locator = Locator("code", {"path": path, "line": 4, "line_end": 5})
        return locator, self.adapter.anchor(self.src, locator)

    def status(self, cited: tuple[Locator, Anchor]) -> DriftStatus:
        alone = self.adapter.is_current(self.src, *cited).status
        with git_facts.command_scope():
            tip = self.vcs.head(self.src)
            for sha in (str(cited[1].data["commit"]), tip):
                self.vcs.prefetch(self.src, sha, [str(cited[0].data["path"])])
            self.assertEqual(self.adapter.is_current(self.src, *cited).status, alone)
        return alone

    def without_inner(self) -> None:
        (self.author / "code/code/app.py").unlink()
        commit_push(self.author, {}, "only the outer file")

    def test_every_way_to_read_agrees(self) -> None:
        sha = self.vcs.head(self.src)
        for path, text, full in (("app.py", OUTER, "code/app.py"), ("code/app.py", INNER, "code/code/app.py")):
            self.assertEqual(self.vcs.resolve(self.src, sha, path), full)
            self.assertEqual(self.vcs.show(self.src, sha, path), text)
            self.assertEqual(self.vcs.read_files(self.src, sha, [path]), {path: text.encode()})
            blob = git(self.author, "rev-parse", f"{sha}:{full}")
            self.assertEqual(self.vcs.blob_sha(self.src, sha, path), blob)
            self.assertEqual(self.vcs.blob_at(self.src, sha, path), blob)
            self.assertIn(text, self.vcs.versions(self.src, path))
        self.assertIn("code/app.py", self.vcs.list_files(self.src, sha))
        self.assertEqual(self.vcs.commits_of(self.src, "code/app.py"), [sha])

    def test_a_path_from_the_root_keeps_working_without_an_inner_file(self) -> None:
        self.without_inner()
        cited = self.cite("code/app.py")
        self.assertEqual(self.adapter.read(self.src, *cited), "def outer_fee(a):\n    return a")
        self.assertEqual(self.status(cited), DriftStatus.SAME)
        commit_push(self.author, {"code/app.py": "import os\n" + OUTER}, "a line above")
        self.assertEqual(self.status(cited), DriftStatus.MOVED)

    def test_an_inner_file_added_later_takes_the_path(self) -> None:
        self.without_inner()
        cited = self.cite("code/app.py")
        for inner in (INNER, OUTER):  # also when both files have the same text
            commit_push(self.author, {"code/code/app.py": inner}, "inner file added")
            self.assertEqual(self.status(cited), DriftStatus.CHANGED)

    def test_an_inner_file_deleted_later_is_gone(self) -> None:
        cited = self.cite("code/app.py")
        commit_push(self.author, {"code/app.py": INNER}, "the outer file gets the same text")
        self.assertEqual(self.status(cited), DriftStatus.SAME)
        self.without_inner()
        self.assertEqual(self.status(cited), DriftStatus.GONE)

    def test_an_unknown_commit_is_not_called_the_same(self) -> None:
        locator, anchor = self.cite("code/app.py")
        lost = Anchor("code", {**anchor.data, "commit": "0" * 40, "blob_sha": "0" * 40})
        self.assertNotEqual(self.status((locator, lost)), DriftStatus.SAME)


del GitKBCase, NestedCase  # they hold no tests of their own

if __name__ == "__main__":
    unittest.main()
