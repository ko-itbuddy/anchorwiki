"""A clone reconstructs local document passages from the original documents."""

import hashlib
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from kagkit.adapters.codec.document_cache import DocumentCache, local_passages
from kagkit.adapters.codec.light_check import check_merged
from kagkit.adapters.evidence import doc_adapter
from kagkit.adapters.store import sync
from kagkit.adapters.vcs.none_vcs import NoneVersionControl
from kagkit.domain.model import Rows
from scripts import add_source, answer, build, ingest, init, update
from tests.hosted import HOST, hosted_at
from tests.living_codec import rows_here
from tests.rows_contract import chunk, evidence, review, source
from tests.test_fresh_read import git
from tests.test_map_kb import run
from tests.two_computers import WORD, TwoComputers


class RetainedPassagesTest(unittest.TestCase):
    def test_invalid_cache_entries_miss_and_can_be_replaced(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        cache = DocumentCache(folder, "policy")
        piece = {**chunk("parent", None), "locator_json": '{"doc_id":"guide.md"}'}
        args = ("key", "git:blob", "app", "guide.md")
        cache.pieces(*args, [piece])
        self.assertEqual(cache.pieces(*args), [piece])
        path, = folder.iterdir()
        raw = path.read_bytes()
        header, payload = raw.split(b"\n", 1)
        version, identity, digest = json.loads(header)
        corrupt = [
            json.dumps([version + 1, identity, digest]).encode() + b"\n" + payload,
            header + b"\n[]",
            b"broken json",
        ]
        for bad in ({}, [{"text": "missing fields"}], [{**piece, "source": "other"}],
                    [{**piece, "locator_json": '{"doc_id":"other.md"}'}], [{**piece, "text": None}]):
            body = json.dumps(bad).encode()
            corrupt.append(json.dumps([version, identity, hashlib.sha256(body).hexdigest()]).encode() + b"\n" + body)
        for bad_entry in corrupt:
            with self.subTest(data=bad_entry):
                path.write_bytes(bad_entry)
                self.assertIsNone(cache.pieces(*args))
                cache.pieces(*args, [piece])
                self.assertEqual(cache.pieces(*args), [piece])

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
    def test_fresh_build_restores_only_the_pushed_external_original(self) -> None:
        with self.on("one") as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        self.does("one", update)
        with self.on("one") as kb:
            git(kb, "add", "-A")
            git(kb, "commit", "-qm", "derive document passages")
        origin = self.home / "rules.git"
        author = self.home / "one" / "rules"
        git(self.home, "init", "-q", "--bare", "-b", "main", str(origin))
        (author / "new-guide.md").write_text("# New guide\n\nThe pushed version says cinnabar.\n", encoding="utf-8")
        git(author, "add", "new-guide.md")
        git(author, "commit", "-qm", "pushed content")
        git(author, "push", "-q", str(origin), "HEAD:main")
        self.clone("two", "wiki", "rules")
        local = self.home / "two" / "rules"
        git(local, "remote", "add", "origin", f"{HOST}rules.git")
        doc = local / "new-guide.md"
        doc.write_text("# New guide\n\nThe unpushed commit says feldspar.\n", encoding="utf-8")
        git(local, "commit", "-qam", "unpushed content")
        doc.write_text("# New guide\n\nThe working tree says peridot.\n", encoding="utf-8")
        with hosted_at(self.home):
            self.does("two", build)
            with self.on("two") as kb, closing(sqlite3.connect(f"{(kb / 'kb.db').as_uri()}?mode=ro", uri=True)) as conn:
                texts = " ".join(row[0] for row in conn.execute("SELECT text FROM chunk_row WHERE text IS NOT NULL"))
            self.assertIn("cinnabar", texts)
            self.assertNotIn("feldspar", texts)
            self.assertNotIn("peridot", texts)
            self.clone("three", "wiki", "rules")
            git(self.home / "three" / "rules", "remote", "add", "origin", f"{HOST}missing.git")
            with self.on("three") as kb:
                code, out, err = run(build.main, "--kb", str(kb))
            self.assertEqual(code, 0, (out, err))
            self.assertIn("document passages skipped", err)
            self.assertNotIn("Traceback", err)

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
        origin = self.home / "rules.git"
        git(self.home, "init", "-q", "--bare", "-b", "main", str(origin))
        git(rules, "remote", "add", "origin", f"{HOST}rules.git")
        self.enterContext(hosted_at(self.home))
        for idx in range(99):
            (rules / f"rule-{idx}.md").write_text(f"# Rule {idx}\n\nReaders must bring their cards.\n", encoding="utf-8")
        git(rules, "add", "-A")
        git(rules, "commit", "-qm", "more rules")
        git(rules, "push", "-q", str(origin), "HEAD:main")
        with self.on("one") as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        before = self.does("one", ingest)
        self.assertEqual(before.count(": cut in "), 100)
        changed = rules / "rule-4.md"
        changed.write_text("# Rule 4\n\nReaders must bring their cards and return borrowed materials.\n", encoding="utf-8")
        git(rules, "add", "-A")
        git(rules, "commit", "-qm", "single rule")
        git(rules, "push", "-q", str(origin), "HEAD:main")
        reads: list[str] = []
        show = NoneVersionControl.show

        def read(vcs, src, sha, file):
            reads.append(file)
            return show(vcs, src, sha, file)

        with (
            patch.object(NoneVersionControl, "show", read),
            patch.object(doc_adapter, "read_doc_text", wraps=doc_adapter.read_doc_text) as anchor_reads,
            patch.object(sync, "_write_rows", wraps=sync._write_rows) as writes,
        ):
            after = self.does("one", ingest)
        self.assertIn("/rule-4.md: cut in ", after)
        self.assertEqual(after.count(": cut in "), 1)
        self.assertEqual(reads, ["rule-4.md"])
        self.assertTrue(all(call.args[0].name == "rule-4.md" for call in anchor_reads.call_args_list), anchor_reads.call_args_list)
        self.assertEqual(sum(len(call.args[2].rows.get("chunk", {})) for call in writes.call_args_list), 1)
        self.assertEqual(sum(len(call.args[2].gone.get("chunk", ())) for call in writes.call_args_list), 1)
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
