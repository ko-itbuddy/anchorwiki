"""`check.py --as-merged` on what a merge leaves, and the files of `init.py --ci` that run it on a server."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import yaml

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import ci_files
from gungye_wiki.adapters.store import made_anew
from scripts import build, check, delete, init, record, review, update
from tests.test_fresh_read import git
from tests.test_map_kb import run
from tests.two_computers import SHELF, TwoComputers

PLACE = "rules:loans.md:Period"
ARTICLE = {"id": "article.period", "type": "article", "label": "Period", "summary": "How long a loan is.",
           "attrs_json": {"number": "1"}, "origin": "agent", "confidence": "heuristic"}
RELATION = {"src": ARTICLE["id"], "rel": "requires", "dst": SHELF["id"], "origin": "agent", "confidence": "heuristic", "attrs_json": {}}


class Merged(TwoComputers):
    def setUp(self) -> None:
        super().setUp()
        self.wiki = self.home / "one" / "wiki"
        self.files = self.wiki / "kb" / "dumps"

    def commit(self, words: str) -> None:
        git(self.wiki, "add", "-A")
        git(self.wiki, "commit", "-qm", words)

    def says(self, *words: str, code: int, computer: str = "one") -> str:
        with self.on(computer) as kb:
            done, out, err = run(check.main, "--as-merged", *words, "--kb", str(kb))
        self.assertEqual(done, code, "\n".join(line for line in (out + err).splitlines() if not line.startswith("ok ")))
        return out

    def relate(self) -> None:
        self.does("one", record, "node", "--json", json.dumps(ARTICLE), "--evidence", PLACE)
        self.does("one", record, "edge", "--json", json.dumps(RELATION), "--evidence", PLACE)


class PutInOrderTest(Merged):
    """`update.py` after a merge has joined the lines of two branches."""

    def setUp(self) -> None:
        super().setUp()
        self.relate()
        for word in ("yak", "zoo"):
            self.does("one", record, "concept", "--json", json.dumps({"key": word, "phrase": word, "confidence": "heuristic"}))
        self.does("one", update)
        self.commit("two items and two words")

    def review(self, key: str) -> None:
        self.does("one", review, "add", "--row-key", key, "--verdict", "unresolved", "--reason", "seen")

    def join(self, *reviewed: str, items: tuple[str, str] = ("", "")) -> None:
        """Each branch reviews one of these rows, and adds one of `items` where they are given."""
        git(self.wiki, "branch", "theirs")
        for branch, key, like, item in zip(("main", "theirs"), reviewed, (SHELF, ARTICLE), items, strict=True):
            git(self.wiki, "checkout", "-q", branch)
            self.review(key)
            if item:
                self.does("one", record, "node", "--json", json.dumps({**like, "id": item}), "--evidence", PLACE)
            self.does("one", update)
            self.commit(branch)
        git(self.wiki, "checkout", "-q", "main")
        git(self.wiki, "merge", "-q", "--no-edit", "theirs")

    def lines(self) -> dict[str, list[str]]:
        return {file.name: file.read_text(encoding="utf-8").splitlines() for file in sorted(self.files.rglob("*.sql"))}

    def updates(self) -> tuple[int, str]:
        with self.on("one") as kb:
            code, out, err = run(update.main, "--kb", str(kb))
        return code, out + err

    def is_only_put_in_order(self, before: dict[str, list[str]]) -> None:
        after = self.lines()
        self.assertEqual({name: sorted(lines) for name, lines in before.items()}, {name: sorted(lines) for name, lines in after.items()})
        self.assertEqual([name for name in after if before[name] != after[name]], ["review.sql"])

    def test_although_no_source_has_changed(self) -> None:
        self.join("concept:zoo", "concept:yak")  # no source holds a word: a review of it is nothing to read a source again for
        said = self.says(code=1)
        self.assertRegex(said, r"FAIL dumps/review\.sql:\d+: rows not strictly sorted by PK; this puts them in order: .*update.*--kb")
        before = self.lines()
        code, out = self.updates()
        self.assertEqual(code, 0, out)
        self.assertIn("to read again: none", out)
        self.assertIn("after a merge had joined their lines: dumps/review.sql\n", out)
        self.is_only_put_in_order(before)
        self.says(code=0)
        self.assertNotIn("put in order", self.updates()[1])

    def test_although_an_original_is_missing(self) -> None:
        self.join(f"node:{SHELF['id']}", f"node:{ARTICLE['id']}", items=("obligation.zone", "article.first"))
        before = self.lines()
        rules = self.home / "one" / "rules"
        rules.rename(rules.with_name("away"))
        code, out = self.updates()
        self.assertNotEqual(code, 0, out)
        self.assertIn("after a merge had joined their lines: dumps/review.sql\n", out)
        self.is_only_put_in_order(before)
        self.assertIn("ok C23_files_made_anew", self.says("--may-be-unread", "rules", code=0))

    def test_another_fault_is_named_and_nothing_is_put_in_order(self) -> None:
        self.review("concept:yak")
        self.review("concept:zoo")
        place = self.files / "review.sql"
        one, two = place.read_text(encoding="utf-8").splitlines()
        with self.subTest("two lines say different things of one row"):
            other = one.replace("'seen'", "'not seen'")
            place.write_text(f"{two}\n{one}\n{other}\n", encoding="utf-8", newline="\n")
            before = self.lines()
            code, out = self.updates()
            self.assertEqual(code, 1, out)
            self.assertRegex(out, r"review\.sql: lines 2 and 3 are both .* and say different things")
            self.assertEqual(self.lines(), before)
        with self.subTest("a line stands there twice"):
            place.write_text(f"{two}\n{one}\n{one}\n", encoding="utf-8", newline="\n")
            self.assertRegex(self.updates()[1], r"something else is wrong too: dumps/review\.sql:2: this row stands in an earlier line too")
        with self.subTest("a relation leads nowhere"):
            place.write_text(f"{two}\n{one}\n", encoding="utf-8", newline="\n")
            edges = self.files / "edge.sql"
            edges.write_text(edges.read_text(encoding="utf-8").replace(SHELF["id"], "obligation.nowhere"), encoding="utf-8", newline="\n")
            self.assertIn("something else is wrong too: dumps/edge.sql:1: ", self.updates()[1])


class AsMergedTest(Merged):
    def test_a_relation_to_an_item_that_is_not_there_is_named_with_its_line(self) -> None:
        self.relate()
        self.assertIn("ok C23_files_made_anew", self.says(code=0))
        nodes = self.files / "node.sql"
        lines = nodes.read_text(encoding="utf-8").splitlines(keepends=True)
        nodes.write_text("".join(line for line in lines if SHELF["id"] not in line), encoding="utf-8", newline="\n")
        edges = (self.files / "edge.sql").read_text(encoding="utf-8").splitlines()
        number = next(n for n, line in enumerate(edges, start=1) if SHELF["id"] in line)
        for words in (("--as-merged",), ("--gate", "merge")):
            with self.subTest(words=words):
                said = self.does("one", check, *words, code=1)
                self.assertIn(f"FAIL dumps/edge.sql:{number}: ", said)
                self.assertIn("FAIL C23_files_made_anew", said)
                self.assertNotIn("C7_", said)

    def test_two_requests_that_pass_alone_and_do_not_fit_together(self) -> None:
        git(self.wiki, "checkout", "-qb", "takes-out")
        self.does("one", delete, f"node:{SHELF['id']}", "--reason", "no such shelf", "--apply")
        self.does("one", build)
        self.commit("takes it out")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "main")
        git(self.wiki, "checkout", "-qb", "relates")
        self.relate()
        self.commit("relates to it")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "main")
        git(self.wiki, "merge", "-q", "--no-edit", "takes-out")
        self.says(code=0)
        git(self.wiki, "checkout", "-q", "relates")
        git(self.wiki, "merge", "-q", "--no-edit", "main")  # git finds nothing to ask: the lines stand in different places
        self.assertIn("FAIL dumps/", self.says(code=1))

    def test_a_merged_wiki_gives_another_computer_the_rows_of_its_files(self) -> None:
        self.relate()
        self.commit("relates")
        self.says(code=0)
        self.clone("two", "wiki", "rules")
        self.assertIn("ok C23_files_made_anew", self.says(code=0, computer="two"))
        for file in sorted(self.files.rglob("*.sql")):
            there = self.home / "two" / "wiki" / "kb" / "dumps" / file.relative_to(self.files)
            self.assertEqual(there.read_text(encoding="utf-8"), file.read_text(encoding="utf-8"), file.name)

    def test_a_line_that_sqlite_writes_otherwise_is_named(self) -> None:
        sources = self.files / "source.sql"
        text = sources.read_text(encoding="utf-8")
        sources.write_text(text.replace(") VALUES (", ") VALUES  (", 1), encoding="utf-8", newline="\n")
        self.assertIn("dumps/source.sql:1: ", self.says(code=1))

    def test_an_original_that_is_not_here_is_counted_and_never_passed(self) -> None:
        git(self.home, "clone", "-q", str(self.wiki), str(self.home / "three" / "wiki"))
        git(self.home / "three" / "wiki", "remote", "remove", "origin")
        every = r"NOT LOOKED AT: ([1-9]\d*) of \1 piece\(s\) of evidence"
        said = self.says(code=1, computer="three")
        self.assertRegex(said, every)
        self.assertIn("This fails. Give this computer the original", said)
        said = self.says("--may-be-unread", "rules", code=0, computer="three")
        self.assertRegex(said, every)
        self.assertNotIn("This fails", said)
        self.assertRegex(said, r"WARN C7_evidence_current 0 of (\d+), \1 not looked at")
        self.assertIn("names no source", self.says("--may-be-unread", "rules", "--may-be-unread", "ruels", code=1, computer="three"))
        self.assertNotIn("NOT LOOKED AT", self.says("--may-be-unread", "rules", code=0), "an original that is here is looked at")


class DetailFilesTest(Merged):
    """`sqldump-6`: what a row says beside its line stands in files of their own."""

    def setUp(self) -> None:
        super().setUp()
        self.relate()
        self.does("one", record, "node", "--json", json.dumps({**ARTICLE, "id": "article.first", "attrs_json": {"number": "2"}}), "--evidence", PLACE)
        self.does("one", update)

    def lines(self, name: str) -> list[str]:
        return (self.files / name).read_text(encoding="utf-8").splitlines()

    def put(self, name: str, lines: list[str]) -> None:
        (self.files / name).write_text("".join(f"{line}\n" for line in lines), encoding="utf-8", newline="\n")

    def updates(self) -> tuple[int, str]:
        with self.on("one") as kb:
            code, out, err = run(update.main, "--kb", str(kb))
        return code, out + err

    def test_passages_fields_of_a_type_and_a_deletion_pass(self) -> None:
        for name in ("chunk_anchor.sql", "evidence_anchor.sql", "node_article.sql"):
            self.assertTrue(self.lines(name), name)
        self.assertIn("ok C23_files_made_anew", self.says(code=0))
        self.does("one", delete, "node:article.first", "--reason", "recorded twice", "--apply")
        self.does("one", build)
        self.assertTrue(self.lines("deleted_row_field.sql"))
        self.assertIn("ok C23_files_made_anew", self.says(code=0))

    def test_lines_that_a_merge_joined_out_of_order_are_put_back(self) -> None:
        for names in (("node.sql", "node_article.sql"), ("node_article.sql",), ("evidence_anchor.sql",)):
            with self.subTest(names):
                before = {name: self.lines(name) for name in names}
                for name, lines in before.items():
                    self.assertGreater(len(lines), 1, name)
                    self.put(name, lines[::-1])
                self.assertRegex(self.says(code=1), rf"FAIL dumps/{re.escape(names[0])}:\d+: rows not strictly sorted by PK; this puts them in order")
                code, out = self.updates()
                self.assertEqual(code, 0, out)
                self.assertIn(f"after a merge had joined their lines: {', '.join(f'dumps/{name}' for name in names)}\n", out)
                self.assertEqual({name: self.lines(name) for name in names}, before)
                self.says(code=0)

    def test_a_wrong_line_of_a_detail_file_is_named_with_its_line(self) -> None:
        def orphan(line: str) -> str:
            return re.sub(r"VALUES \('[0-9A-Z]{13}'", "VALUES ('0000000000001'", line)

        for name, change, said in (("node_article.sql", orphan, "orphan row for missing node"), ("chunk_anchor.sql", orphan, "orphan row for missing chunk"),
                                   ("evidence_anchor.sql", lambda line: line[:-3], "")):
            with self.subTest(name):
                good = self.lines(name)
                wrong = [*good[:-1], change(good[-1])]
                self.assertNotEqual(wrong, good)
                self.put(name, wrong)
                self.assertRegex(self.says(code=1), rf"FAIL dumps/{re.escape(name)}:{len(good)}: {said}")
                self.assertNotEqual(self.updates()[0], 0)
                self.assertEqual(self.lines(name), wrong, "nothing is dropped")
                self.put(name, good)


class LineOfARefusedRowTest(unittest.TestCase):
    def test_a_file_is_read_once_for_all_its_refused_rows(self) -> None:
        files, numbers = {"term": b"first\nsecond\n"}, {}
        with mock.patch.object(made_anew, "name_of", return_value="term"), mock.patch.object(made_anew, "table_of", return_value="term"), \
                mock.patch.object(made_anew, "row_of_line", side_effect=lambda line, table, dump_format: {"line": line}) as read, \
                mock.patch.object(made_anew, "row_pk_tuple", side_effect=lambda table, row: (row["line"],)):
            said = [made_anew._line_of(files, numbers, "term.sql", key, "sqldump-6") for key in ("second", "first", "none")]
        self.assertEqual(said, ["term.sql:2", "term.sql:1", "term.sql"])
        self.assertEqual(read.call_count, 2)


class CiFilesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        git(self.top, "init", "-q", "-b", "main")
        self.kb = self.top / "team" / "kb"
        self.assertEqual(run(init.main, "--pack", "policy-docs", "--kb", str(self.kb))[0], 0)
        self.sum = hashlib.sha256(b"the archive").hexdigest()

    def write(self, host: str, version: str = "9.8.7") -> list[str]:
        return ci_files.write_ci(host, self.kb, version, lambda url: f"{self.sum}  gungye-wiki-{version}.tar.gz\n".encode())

    def test_init_writes_no_such_file_by_itself(self) -> None:
        self.assertFalse((self.top / ".github").exists() or (self.top / ".gitlab-ci.yml").exists())

    def test_github(self) -> None:
        self.write("github")
        text = yaml.safe_load((self.top / ".github" / "workflows" / "gungye-wiki.yml").read_text(encoding="utf-8"))
        self.assertEqual(text["permissions"], {"contents": "read"})
        self.assertTrue(text["concurrency"]["cancel-in-progress"])
        checkout, step = text["jobs"]["gungye-wiki"]["steps"]
        name, _, commit = checkout["uses"].partition("@")
        self.assertEqual((name, len(commit)), ("actions/checkout", 40))
        self.assertIs(checkout["with"]["persist-credentials"], False)
        self.is_the_command(step["run"])

    def test_gitlab(self) -> None:
        self.write("gitlab")
        job = yaml.safe_load((self.top / ".gitlab" / "gungye-wiki.yml").read_text(encoding="utf-8"))["gungye-wiki"]
        self.assertTrue(job["interruptible"])
        self.assertIn("@sha256:", job["image"])
        self.is_the_command(job["script"][0])
        settings = self.top / ".gitlab-ci.yml"
        self.assertEqual(yaml.safe_load(settings.read_text(encoding="utf-8")), {"include": [{"local": ".gitlab/gungye-wiki.yml"}]})
        settings.write_text("stages: [own]\n", encoding="utf-8")
        said = self.write("gitlab")
        self.assertTrue(any("stays as it is" in line for line in said), said)
        self.assertEqual(settings.read_text(encoding="utf-8"), "stages: [own]\n")

    def is_the_command(self, shell: str) -> None:
        self.assertTrue(shell.startswith("set -eu\n"))
        for never in ("${{", "$CI_", "$GITHUB_", "@SHA256@", "@VERSION@", "@KB@", "@MAIN@"):
            self.assertNotIn(never, shell)
        self.assertIn(f"{self.sum}  $work/gungye-wiki.tar.gz", shell)
        self.assertEqual(shell.count("curl "), shell.count("sha256sum -c -"))
        self.assertTrue(shell.rstrip().endswith('/scripts/check.py" --as-merged --kb "team/kb"'), shell)

    def test_a_new_version_keeps_what_the_owner_added(self) -> None:
        self.write("github")
        file = self.top / ".github" / "workflows" / "gungye-wiki.yml"
        file.write_text(file.read_text(encoding="utf-8").replace('--kb "team/kb"', '--kb "team/kb" --may-be-unread shop'), encoding="utf-8")
        self.write("github", "9.9.0")
        text = file.read_text(encoding="utf-8")
        self.assertIn('--kb "team/kb" --may-be-unread shop\n', text)
        self.assertIn("gungye-wiki-9.9.0.tar.gz", text)
        self.assertNotIn("9.8.7", text)

    def test_what_is_refused_writes_nothing(self) -> None:
        with self.assertRaisesRegex(ValueError, "names no SHA-256"):
            ci_files.write_ci("github", self.kb, "9.8.7", lambda url: b"0" * 64 + b"  another.tar.gz\n")
        odd = self.top / "a $(id)"
        shutil.copytree(self.kb, odd)
        with self.assertRaisesRegex(ValueError, "cannot stand in a file for CI"):
            ci_files.write_ci("github", odd, "9.8.7", lambda url: b"")
        self.assertFalse((self.top / ".github").exists())
        own = self.top / ".github" / "workflows" / "gungye-wiki.yml"
        own.parent.mkdir(parents=True)
        own.write_text("name: mine\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "not from Gungye Wiki"):
            self.write("github")
        self.assertEqual(own.read_text(encoding="utf-8"), "name: mine\n")

    def test_the_option_of_init_works_on_a_wiki_that_is_there(self) -> None:
        with mock.patch.object(init, "write_ci", return_value=["ok init wrote it"]) as asked:
            code, out, _ = run(init.main, "--ci", "github", "--kb", str(self.kb))
        self.assertEqual((code, out), (0, "ok init wrote it\n"))
        self.assertEqual(asked.call_args.args[:2], ("github", self.kb))
        self.assertEqual(run(init.main, "--ci", "github", "--kb", str(self.top / "none"))[0], 1)
        self.assertEqual(run(init.main, "--kb", str(self.kb))[0], 2)


if __name__ == "__main__":
    unittest.main()
