"""A clone reconstructs local document passages from the original documents."""

import hashlib
import json
import re
import sqlite3
import tempfile
import tomllib
import unittest
from contextlib import closing
from pathlib import Path
from typing import Any
from unittest.mock import patch

from gungye_wiki.adapters.codec.document_cache import DocumentCache, local_passages
from gungye_wiki.adapters.codec.light_check import check_merged
from gungye_wiki.adapters.evidence import doc_adapter
from gungye_wiki.adapters.store import sync
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.adapters.vcs import worktree_snapshot
from gungye_wiki.application import cut_files
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.shell_words import quoted
from scripts import add_source, answer, ask, build, ingest, init, query, update
from tests.hosted import HOST, hosted_at
from tests.living_codec import rows_here
from tests.rows_contract import chunk, evidence, review, source
from tests.test_fresh_read import git
from tests.test_map_kb import run
from tests.two_computers import WORD, TwoComputers


class RetainedPassagesTest(unittest.TestCase):
    def test_team_init_omits_passages_and_plain_init_keeps_them(self) -> None:
        from gungye_wiki.adapters.fs import LocalFS

        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for name, flags, stored in (("team", ("--team",), False), ("plain", (), True)):
            with self.subTest(name=name):
                kb = folder / name
                code, out, err = run(init.main, "--kb", str(kb), "--pack", "policy-docs", *flags)
                self.assertEqual(code, 0, (out, err))
                self.assertIs(LocalFS().read_kb_config(str(kb)).store_doc_passages, stored)
                if not stored:
                    config = tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))
                    self.assertIs(config["dumps"]["store_doc_passages"], False)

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
        bad_pieces: tuple[object, ...] = (
            {}, [{"text": "missing fields"}], [{**piece, "source": "other"}],
            [{**piece, "locator_json": '{"doc_id":"other.md"}'}], [{**piece, "text": None}],
        )
        for bad in bad_pieces:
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
    def _publish_unstored_passages(self) -> None:
        with self.on("one") as kb:
            config = kb / "kb.toml"
            config.write_text(config.read_text(encoding="utf-8") + '\n[dumps]\nstore_doc_passages = false\n', encoding="utf-8")
        self.does("one", update)
        with self.on("one") as kb:
            git(kb, "add", "-A")
            git(kb, "commit", "-qm", "omit derived document passages")

    def test_fresh_clone_answers_and_reuses_passages_without_writing_dumps(self) -> None:
        expected = self.does("one", answer, WORD, "--all-rows")
        self._publish_unstored_passages()
        for command in (answer, ask, query):
            with self.subTest(command=command.__name__):
                computer = command.__name__.split(".")[-1]
                self.clone(computer, "wiki", "rules")
                with self.on(computer) as kb:
                    dumps = kb / "dumps"
                    before = {p.relative_to(dumps): p.read_bytes() for p in dumps.rglob("*") if p.is_file()}
                with patch.object(cut_files, "chunk_markdown_sections", wraps=cut_files.chunk_markdown_sections) as cut:
                    first = self.does(computer, command, WORD, "--sync", "manual")
                    self.assertGreater(cut.call_count, 0)
                    cut.reset_mock()
                    second = self.does(computer, command, WORD, "--sync", "manual")
                    cut.assert_not_called()
                self.assertIn(f"The {WORD} shelf is for seven days only.", first)
                first_facts = [line for line in first.splitlines() if WORD in line]
                self.assertEqual(first_facts, [line for line in second.splitlines() if WORD in line])
                if command is answer:
                    self.assertEqual(first_facts, [line for line in expected.splitlines() if WORD in line])
                with self.on(computer) as kb:
                    self.assertFalse((kb / "kb.db").exists())
                    self.assertEqual(before, {p.relative_to(dumps): p.read_bytes() for p in dumps.rglob("*") if p.is_file()})

    def test_fresh_clone_names_unreachable_documents_and_build_command(self) -> None:
        self._publish_unstored_passages()
        self.clone("two", "wiki")
        with self.on("two") as kb:
            for command in (answer, ask, query):
                with self.subTest(command=command.__name__):
                    code, out, err = run(command.main, WORD, "--kb", str(kb), "--offline")
                    self.assertEqual(code, 1, (out, err))
                    self.assertNotIn("Traceback", err)
                    self.assertIn("'rules'", err)
                    self.assertIn(f"gye build --kb {quoted(str(kb))}", err)

    def test_two_document_sources_answer_from_reachable_one(self) -> None:
        self.home = self.home / "partial"
        wiki = self.home / "one" / "wiki"
        docs, near = wiki.parent / "docs", wiki / "near"
        docs.mkdir(parents=True)
        near.mkdir(parents=True)
        fact = "The zirkonquark shelf closes at noon."
        (near / "hours.md").write_text(f"# Hours\n\n{fact}\n", encoding="utf-8")
        missing = "delivery fee address"
        (docs / "delivery.md").write_text(f"# Delivery\n\nThe {missing} is on the form.\n", encoding="utf-8")
        for repo in (wiki, docs):
            git(repo, "init", "-q", "-b", "main")
            git(repo, "add", "-A")
            git(repo, "commit", "-qm", "add original documents")
        self.does("one", init, "--pack", "policy-docs")
        self.does("one", add_source, "docs", "../../docs", "--kind", "doc")
        self.does("one", add_source, "near", "../near", "--kind", "doc")
        self._publish_unstored_passages()
        docs.rename(docs.with_name("away"))
        self.clone("two", "wiki")

        def check_answer(command, kb: Path, *flags: str) -> None:
            code, out, err = run(command.main, WORD, "--kb", str(kb), "--offline", *flags)
            self.assertEqual(code, 0, (out, err))
            self.assertIn(fact, out)
            self.assertEqual(sum("'docs'" in line for line in (out + err).splitlines()), 1, (out, err))

        with self.on("two") as kb:
            with patch.object(cut_files, "chunk_markdown_sections", wraps=cut_files.chunk_markdown_sections) as cut:
                check_answer(answer, kb)
                self.assertGreater(cut.call_count, 0)
                cut.reset_mock()
                check_answer(answer, kb)
                cut.assert_not_called()
            modes: tuple[tuple[Any, tuple[str, ...]], ...] = ((ask, ()), (query, ()), (query, ("--quick",)), (answer, ("--json",)), (answer, ("--topic",)))
            for command, flags in modes:
                with self.subTest(command=command.__name__, flags=flags):
                    check_answer(command, kb, *flags)
            code, out, err = run(answer.main, WORD, "--kb", str(kb), "--offline", "--in-parts")
            self.assertEqual(code, 0, (out, err))
            self.assertIn("1 part(s)", out)
            self.assertEqual(sum("'docs'" in line for line in (out + err).splitlines()), 1, (out, err))
            reading = re.search(r"--of (\w+)", out)
            assert reading is not None, out
            code, out, err = run(answer.main, WORD, "--kb", str(kb), "--offline", "--in-parts", "--of", reading[1], "--part", "1")
            self.assertEqual(code, 0, (out, err))
            self.assertIn(fact, out)
            code, out, err = run(answer.main, WORD, "--kb", str(kb), "--offline", "--in-parts", "--json")
            self.assertEqual(code, 0, (out, err))
            self.assertEqual(json.loads(out)["reading"]["parts"], 1)
            self.assertEqual(sum("'docs'" in line for line in err.splitlines()), 1, err)
            self.assertNotIn("'docs'", out)
            code, out, err = run(build.main, "--kb", str(kb), "--offline")
            self.assertEqual(code, 0, (out, err))
            self.assertIn("'docs'", err)
            check_answer(answer, kb)
            missing_modes: tuple[tuple[Any, tuple[str, ...]], ...] = (
                (answer, ()), (ask, ()), (query, ()), (query, ("--quick",)),
                (answer, ("--json",)), (answer, ("--topic",)),
                (answer, ("--in-parts",)), (answer, ("--in-parts", "--json")),
                (answer, ("--in-parts", "--as-files")), (answer, ("--in-parts", "--as-files", "--json")),
            )
            for command, flags in missing_modes:
                with self.subTest(command=command.__name__, flags=flags):
                    code, out, err = run(command.main, missing, "--kb", str(kb), "--offline", *flags)
                    self.assertEqual(code, 1, (out, err))
                    self.assertNotIn("Traceback", err)
                    self.assertIn("'docs'", err)
                    self.assertIn(f"gye build --kb {quoted(str(kb))}", err)
                    if "--in-parts" in flags:
                        self.assertEqual(out, "")
                    code, out, err = run(command.main, missing, "--kb", str(kb), "--offline", "--source", "near", *flags)
                    self.assertEqual(code, 0, (out, err))
                    self.assertNotIn("'docs'", out + err)
                    if flags == ("--in-parts",):
                        self.assertIn("0 part(s)", out)
                    if flags == ("--in-parts", "--json"):
                        self.assertEqual(json.loads(out)["reading"]["parts"], 0)
                        self.assertEqual(err, "")

    def test_fresh_clone_restores_an_offline_origin_snapshot(self) -> None:
        self._publish_unstored_passages()
        self.clone("two", "wiki", "rules")
        rules = self.home / "two" / "rules"
        git(rules, "remote", "add", "origin", f"{HOST}missing.git")
        git(rules, "update-ref", "refs/remotes/origin/main", "HEAD")
        git(rules, "symbolic-ref", "refs/remotes/origin/HEAD", "refs/remotes/origin/main")
        guide = rules / "loans.md"
        guide.write_text(guide.read_text(encoding="utf-8").replace("seven days", "two days"), encoding="utf-8")
        git(rules, "commit", "-qam", "local edit")
        with patch.object(worktree_snapshot, "run_git", wraps=worktree_snapshot.run_git) as calls:
            actual = self.does("two", query, WORD, "--offline")
        self.assertIn(f"The {WORD} shelf is for seven days only.", actual)
        self.assertNotIn(f"The {WORD} shelf is for two days only.", actual)
        commands = {call.args[1][0] for call in calls.call_args_list}
        self.assertTrue(commands)
        self.assertTrue(commands.isdisjoint({"ls-remote", "fetch", "pull", "clone"}), commands)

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
