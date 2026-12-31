"""The text of a file that is closed by its name leaves its source on no way: not by a command, and not by a row that somebody else wrote."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.ddl.files import load_sql_files
from gungye_wiki.adapters.route_map.commit_tree import CommitSourceTree
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.adapters.vcs.source_files import read_text
from gungye_wiki.domain import key_files
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.not_seen import INSTEAD, ClosedByName
from scripts import add_source, answer, build, check, ddl, extract, fetch, ingest, init, map as map_script, query, record, refresh, review, sync, update
from tests.living_codec import passages_here, rows_here
from tests.test_peers import run
from tests.links_here import LINKS, NO_LINKS

HIDDEN = "heron"  # no key by its look; only the name of the file says that nobody may read it
CONF, NOTE, DATA, TABLES = "conf/shed.key", "id_rsa.md", "credentials.json", "secret_tables.sql"
CLOSED = (CONF, NOTE, DATA, "conf/secret.yaml", TABLES)
CODE = "CredentialService.java"  # a word in the name of program code closes nothing
SCRIPT = "credential_service.py"  # the pack cuts and draws Python, not Java
VALUE = "Violet7731Canary"
JAVA = f"""class CredentialService {{
    String password = "{VALUE}";
    int feathers(int day) {{
        return day + 3;
    }}
}}
"""
OPEN = "conf/.env.example"
SAID = "a file of this name is not opened"


def git(folder: Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=folder, check=True, capture_output=True, text=True).stdout.strip()


def fill(folder: Path) -> None:
    (folder / "conf").mkdir(parents=True)
    (folder / CONF).write_text(f"bird {HIDDEN}\nfood fish\n", encoding="utf-8")
    (folder / NOTE).write_text(f"# Birds\n\nThe {HIDDEN} stands in the pond.\n", encoding="utf-8")
    (folder / DATA).write_text(f'{{"bird": "{HIDDEN}"}}\n', encoding="utf-8")
    (folder / "conf" / "secret.yaml").write_text(f"bird: {HIDDEN}\n", encoding="utf-8")
    (folder / CODE).write_text(JAVA, encoding="utf-8")
    (folder / SCRIPT).write_text("def quill(day):\n    return day + 4\n", encoding="utf-8")
    (folder / TABLES).write_text(f"CREATE TABLE {HIDDEN} (id INT PRIMARY KEY);\n", encoding="utf-8")
    (folder / OPEN).write_text("BIRD=\n", encoding="utf-8")
    (folder / "lamp.py").write_text("def lamp(day):\n    return day > 3\n", encoding="utf-8")
    (folder / "pond.rb").write_text("def pond\nend\n", encoding="utf-8")
    (folder / "lamp.md").write_text("# Lamp\n\nThe lamp is blue.\n", encoding="utf-8")


class TestEveryReader(unittest.TestCase):
    """Whatever reads a source goes through one of these."""

    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "code"
        fill(self.folder)
        git(self.folder, "init", "-q", "-b", "main")
        git(self.folder, "add", "-A")
        git(self.folder, "commit", "-q", "-m", "x")
        self.src = Source("code", "code", str(self.folder))

    def test_git_gives_no_text(self) -> None:
        vcs = GitVersionControl()
        head = vcs.head(self.src)
        for name in CLOSED:
            with self.subTest(name):
                with self.assertRaises(ClosedByName):
                    vcs.show(self.src, head, name)
                self.assertEqual(vcs.versions(self.src, name), [])
                self.assertEqual(vcs.commits_of(self.src, name), [])
                with self.assertRaises(ClosedByName):
                    list(vcs.dated_versions(self.src, head, name))
        self.assertEqual(list(vcs.read_files(self.src, head, [*CLOSED, OPEN])), [OPEN])
        self.assertEqual(vcs.show(self.src, head, OPEN), "BIRD=\n")
        self.assertEqual(vcs.show(self.src, head, CODE), JAVA)

    def test_a_folder_gives_no_text(self) -> None:
        vcs = NoneVersionControl()
        for name in CLOSED:
            with self.subTest(name):
                with self.assertRaises(ClosedByName):
                    vcs.show(self.src, "", name)
                with self.assertRaises(ClosedByName):
                    read_text(self.folder / name)
        self.assertEqual(vcs.show(self.src, "", OPEN), "BIRD=\n")
        self.assertEqual(vcs.show(self.src, "", CODE), JAVA)

    @unittest.skipUnless(LINKS, NO_LINKS)
    def test_a_link_to_it_gives_no_text(self) -> None:
        (self.folder / "plain.txt").symlink_to(CONF)
        with self.assertRaises(ClosedByName):
            read_text(self.folder / "plain.txt")

    def test_the_net_names_the_file_and_opens_it_not(self) -> None:
        vcs = GitVersionControl()
        found = CommitSourceTree(vcs, {"code": (self.src, vcs.head(self.src))}).naming("code", [HIDDEN, "lamp"])
        self.assertLessEqual({CONF, CODE, TABLES}, set(found))
        self.assertEqual({found[name] for name in (*CLOSED, CODE) if name in found}, {""})
        self.assertNotIn(HIDDEN, "".join(found.values()))
        self.assertIn("day > 3", found["lamp.py"])

    def test_the_map_and_the_tables_leave_it_out(self) -> None:
        class Code:
            @staticmethod
            def language(path: str) -> str:
                return "code" if path.endswith((".py", ".java")) else ""

        vcs = GitVersionControl()
        for tree in (LocalSourceTree(), CommitSourceTree(vcs, {"code": (self.src, vcs.head(self.src))})):
            loaded = tree.load("code", str(self.folder), (Code(),))  # type: ignore[arg-type]
            self.assertEqual(list(loaded.files), ["lamp.py"])
            self.assertIn((CODE, "sensitive_name"), [(one.file, one.reason) for one in loaded.unread])
        files, gaps = load_sql_files("code", str(self.folder))
        self.assertEqual((files, [g.reason for g in gaps]), ({}, ["sensitive-name"]))


class TestCommands(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(cls.tmp / "c"), GUNGYE_WIKI_CACHE_DIR=str(cls.tmp / "k")))
        cls.kb = cls.tmp / "kb"
        for name in ("code", "docs"):
            fill(cls.tmp / name)
        git(cls.tmp / "code", "init", "-q", "-b", "main")
        git(cls.tmp / "code", "add", "-A")
        git(cls.tmp / "code", "commit", "-q", "-m", "x")
        cls.ok(init, "--pack", "packs/code-repo", "--name", "try", "--visibility", "private")
        cls.ok(add_source, "code", "../code", "--kind", "code")
        cls.ok(add_source, "docs", "../docs", "--kind", "doc")
        cls.ok(fetch)
        cls.first = cls.ok(ingest)
        cls.stored = passages_here(cls.kb)
        cls.ok(extract, "--source", "code")
        cls.drawn = {str(row["id"]) for row in rows_here(cls.kb).table("node")}
        # As a program without the list wrote it: such rows come with git from somebody else.
        with mock.patch.multiple(key_files, PATTERNS=(), OF_FOLDERS=()):
            cls.ok(record, "node", "--json", cls.row("Pond"), "--evidence", f"code:{CONF}:1-2")
        cls.ok(build)

    @staticmethod
    def row(label: str) -> str:
        return json.dumps({"id": f"fn.code/pond.rb::{label.lower()}", "type": "function", "label": label, "summary": f"{label} of the garden", "confidence": "heuristic", "origin": "agent", "attrs_json": {"path": "pond.rb", "symbol": "pond"}})

    @classmethod
    def do(cls, command, *args: str) -> tuple[int, str]:  # noqa: ANN001
        return run(command, *args, "--kb", str(cls.kb))

    @classmethod
    def ok(cls, command, *args: str) -> str:  # noqa: ANN001
        code, said = cls.do(command, *args)
        assert code == 0, (command.__name__, args, said)
        return said

    def test_reading_skips_it_and_says_so_once(self) -> None:
        self.assertNotIn(HIDDEN, self.first)
        self.assertEqual(self.first.count("source 'docs': "), 1, self.first)
        self.assertNotIn(CODE, self.first)
        self.assertNotIn(SCRIPT, self.first)

    def test_code_with_such_a_word_in_its_name_is_ingested_and_extracted(self) -> None:
        self.assertIn("def quill(day)", self.stored)
        self.assertIn(f"fn.code/{SCRIPT}::quill", self.drawn)
        self.assertIn(NOTE, self.first)

    def test_evidence_on_it_is_refused_with_the_way_out(self) -> None:
        whole = {"kind": "code", "source": "code", "locator_json": {"path": CONF, "line": 1, "line_end": 1},
                 "anchor_json": {"commit": "0" * 40, "blob_sha": "0" * 40, "sha256": "0" * 64}}
        for place in (f"code:{CONF}:1-2", f"code:{DATA}:1", "code:conf/secret.yaml:1", json.dumps(whole)):
            with self.subTest(place):
                code, said = self.do(record, "node", "--json", self.row("Reed"), "--evidence", place)
                self.assertNotEqual(code, 0, said)
                self.assertIn(SAID, said)
                self.assertIn(INSTEAD, said)
                self.assertNotIn(HIDDEN, said)
                self.assertNotIn("Traceback", said)
        self.assertEqual(self.do(record, "node", "--json", self.row("Sample"), "--evidence", f"code:{OPEN}:1")[0], 0)

    def test_code_with_such_a_word_in_its_name_is_read_with_its_values_masked(self) -> None:
        self.ok(record, "node", "--json", self.row("Feather"), "--evidence", f"code:{CODE}:2-4")
        self.ok(build)
        for command, *args in ((query, "Feather"), (query, "Feather", "--json"), (answer, "Feather")):
            with self.subTest(f"{command.__name__} {' '.join(args)}"):
                said = self.ok(command, *args)
                self.assertNotIn(VALUE, said)
                self.assertIn("feathers", said)
        _, said = self.do(answer, "--place", f"code:{CODE}:3")
        self.assertIn(SAID, said)
        self.assertNotIn("feathers", said)

    def test_no_command_shows_a_line_of_it(self) -> None:
        for command, *args in (
            (query, "Pond"), (query, "Pond", "--json"), (query, "Pond", "--include-stale"), (query, "Pond", "--include-stale", "--json"), (query, HIDDEN[:-1]),
            (query, "--quick", "Pond"), (answer, "Pond"), (answer, "Pond", "--include-stale"), (answer, "Pond", "--format", "json", "--include-stale"),
            (answer, "--place", f"code:{CONF}:1"), (check,), (fetch,), (refresh,), (extract,), (map_script,), (ddl,), (sync, "once"), (update,), (review, "changed"),
            (record, "show", "--row", "node:fn.code/pond.rb::pond"), (build,), (query, "Pond", "--include-stale"),
        ):
            with self.subTest(f"{command.__name__} {' '.join(args)}"):
                _, said = self.do(command, *args)
                self.assertNotIn(HIDDEN, said)
                self.assertNotIn("food fish", said)
                self.assertNotIn("Traceback", said)
        for file in (f for place in (self.kb, self.tmp / "k") for f in place.rglob("*") if f.is_file()):
            self.assertNotIn(HIDDEN.encode(), file.read_bytes(), file)

    def test_the_row_stays_and_the_answer_says_why_it_has_no_lines(self) -> None:
        for command in (query, answer):
            _, said = self.do(command, "Pond", "--include-stale")
            self.assertIn("Pond", said)
            self.assertIn(SAID, said)

    def test_passages_that_were_read_from_it_before_are_not_shown(self) -> None:
        with mock.patch.multiple(key_files, PATTERNS=(), OF_FOLDERS=()):
            self.ok(ingest)
            self.ok(build)
        for command, *args in ((query, "birds"), (query, "birds", "--include-stale"), (query, "birds", "--global"), (answer, "birds", "--include-stale")):
            with self.subTest(f"{command.__name__} {' '.join(args)}"):
                self.assertNotIn(HIDDEN, self.do(command, *args)[1])
        self.ok(ingest)
        self.ok(build)

    def test_check_names_the_row_and_calls_it_neither_changed_nor_gone(self) -> None:
        _, said = self.do(check)
        line = next(line for line in said.splitlines() if "node:fn.code/pond.rb::pond#1" in line)
        self.assertIn(INSTEAD, line)
        self.assertNotIn("FAIL", line)
        _, said = self.do(refresh)
        self.assertNotIn("changed=1", said)
        self.assertNotIn("gone=1", said)


if __name__ == "__main__":
    unittest.main()
