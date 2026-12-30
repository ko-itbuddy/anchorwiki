"""A clone reconstructs local document passages from the original documents."""

import unittest

from kagkit.adapters.codec.document_cache import local_passages
from kagkit.adapters.codec.light_check import check_merged
from kagkit.domain.model import Rows
from scripts import add_source, answer, build, ingest, init, update
from tests.living_codec import rows_here
from tests.rows_contract import chunk, evidence, review, source
from tests.test_fresh_read import git
from tests.two_computers import WORD, TwoComputers


class RetainedPassagesTest(unittest.TestCase):
    def test_reviewed_passages_their_parents_and_code_stay(self) -> None:
        rows = Rows({
            "source": [source("app"), {**source("rules"), "kind": "doc"}],
            "chunk": [chunk("code", None)] + [
                {**chunk(uid, parent), "source": "rules"}
                for uid, parent in (
                    ("parent", None), ("confirmed", "parent"), ("cited", None),
                    ("reviewed", None), ("local", None),
                )
            ],
            "chunk_node": [{"chunk_id": "confirmed", "node_id": "obligation.shelf", "origin": "agent", "confidence": "confirmed"}],
            "evidence": [evidence("chunk:cited")],
            "review": [review("chunk:reviewed")],
        })
        self.assertEqual(local_passages(rows, {"doc": "doc"}), {"local"})


class LocalPassagesTest(TwoComputers):
    def test_build_restores_document_passages_omitted_from_dumps(self) -> None:
        expected = self.does("one", answer, WORD)
        with self.on("one") as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        self.does("one", update)
        with self.on("one") as kb:
            dumps = kb / "dumps"
            self.assertTrue(rows_here(kb).table("chunk"))
            for name in ("chunk", "chunk_anchor", "chunk_locator"):
                path = dumps / f"{name}.sql"
                self.assertFalse(path.is_file() and path.stat().st_size)
            check_merged(kb, "installed")
            git(kb, "add", "-A")
            git(kb, "commit", "-qm", "derive passages from documents")
        self.clone("two", "wiki", "rules")
        self.does("two", build)
        actual = self.does("two", answer, WORD)
        self.assertEqual([line for line in actual.splitlines() if WORD in line],
                         [line for line in expected.splitlines() if WORD in line])

    def test_only_the_edited_document_is_cut(self) -> None:
        rules = self.home / "one" / "rules"
        for idx in range(8):
            (rules / f"rule-{idx}.md").write_text(f"# Rule {idx}\n\nReaders must bring their cards.\n", encoding="utf-8")
        git(rules, "add", "-A")
        git(rules, "commit", "-qm", "more rules")
        with self.on("one") as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        before = self.does("one", update)
        self.assertEqual(before.count(": cut in "), 9)
        changed = rules / "rule-4.md"
        changed.write_text("# Rule 4\n\nReaders must bring their cards and return borrowed materials.\n", encoding="utf-8")
        git(rules, "add", "-A")
        git(rules, "commit", "-qm", "single rule")
        after = self.does("one", update)
        self.assertIn("/rule-4.md: cut in ", after)
        self.assertEqual(after.count(": cut in "), 1)
        with self.on("one") as kb:
            chunks = rows_here(kb).table("chunk")
            self.assertTrue(any("return borrowed materials." in row["text"] for row in chunks))

    def test_document_edits_on_two_branches_leave_passage_files_mergeable(self) -> None:
        computer = "branches"
        wiki = self.home / computer / "wiki"
        docs = wiki / "policies"
        docs.mkdir(parents=True)
        git(wiki, "init", "-qb", "main")
        self.does(computer, init, "--pack", "policy-docs")
        with self.on(computer) as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        for doc in ("borrowing", "cards"):
            (docs / f"{doc}.md").write_text(f"# {doc}\n\nThe reader has an account.\n", encoding="utf-8")
        git(wiki, "add", "-A")
        git(wiki, "commit", "-qm", "base documents")
        self.does(computer, add_source, "policies", "../policies", "--kind", "doc")
        self.does(computer, ingest)
        git(wiki, "add", "-A")
        git(wiki, "commit", "-qm", "base wiki")
        passages = tuple(f"kb/dumps/{name}.sql" for name in ("chunk", "chunk_anchor", "chunk_locator"))
        for branch in ("borrowing", "cards"):
            git(wiki, "checkout", "-qb", branch, "main")
            path = docs / f"{branch}.md"
            path.write_text(path.read_text(encoding="utf-8") + "\nReaders must bring their cards.\n", encoding="utf-8")
            git(wiki, "commit", "-qam", branch)
            self.does(computer, ingest)
            git(wiki, "add", "-A")
            git(wiki, "commit", "--allow-empty", "-qm", branch)
            self.assertEqual(git(wiki, "diff", "--name-only", "main", "HEAD", "--", *passages), "")
        git(wiki, "merge", "--no-commit", "borrowing")
        self.assertEqual(git(wiki, "diff", "--name-only", "main", "--", *passages), "")
