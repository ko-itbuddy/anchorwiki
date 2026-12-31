"""Rows merged back from a clone with the old ids, file moves, unparsed files, init."""

from __future__ import annotations

import hashlib
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from old_form import commit, git, old_extract  # noqa: E402
from tests.living_codec import plant_rows  # noqa: E402
from test_id_migration import _KB, _Case, evidence, reviews, sha, snapshot  # noqa: E402

from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.adapters.store.unit import LivingChange  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402

TOOLS = (
    'def purge(kind):\n    """Delete expired carts."""\n    return kind\n\n\n'
    "def sweep(kind):\n    return purge(kind)\n\n\n"
    'def audit(kind):\n    """Audit."""\n    return kind\n'
)


def c2(kb: _KB):
    checks = run_checks(fs=kb.fs, codec=kb.codec, store=None, pack=kb.pack, check_rows=faults_of, kb_dir=str(kb.dir), dump_dir=kb.dumps)
    return next(c for c in checks if c.name == "C2_migrations")


def code_evidence(repo: Path, key: str, seq: int, path: str, line: int, symbol: str) -> dict:
    text = (repo / path).read_text(encoding="utf-8").split("\n")[line - 1]
    return {
        "row_key": key, "seq": seq, "kind": "code", "source": "one",
        "locator_json": {"path": path, "line": line, "line_end": line, "symbol": symbol},
        "anchor_json": {"commit": git(repo, "rev-parse", "HEAD"), "sha256": hashlib.sha256(text.encode()).hexdigest()},
    }


class MergedBackRowsTest(_Case):
    """A teammate whose program writes the old ids adds rows; git merges them into the migrated KB without their nodes."""

    def migrated(self) -> tuple[_KB, Path, object]:
        kb, repo = _KB(self.tmp), self.tmp / "one"
        commit(repo, {"tools.py": TOOLS})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        kb.record("concept", {"key": "carts", "phrase": "carts", "confidence": "heuristic"})
        before = kb.rows()
        self.applied(kb)
        return kb, repo, before

    def merge_in(self, kb: _KB, rows) -> None:
        plant_rows(kb.dumps, rows)

    def test_links_and_reviews_on_absent_old_ids_are_translated(self) -> None:
        kb, repo, _ = self.migrated()
        rows = kb.rows()
        link = {"node_id": "fn.tools.sweep", "concept": "carts", "evidence": "hand: mate", "confidence": "heuristic"}
        rows.upsert("node_concept", link)
        edge = {"src": "fn.tools.audit", "rel": "calls", "dst": "fn.tools.purge", "origin": "agent", "confidence": "heuristic"}
        rows.upsert("edge", edge)
        old_key = "edge:fn.tools.audit|calls|fn.tools.purge"
        item = code_evidence(repo, old_key, 1, "tools.py", 12, "audit")
        rows.upsert("evidence", dict(item, locator_json=json.dumps(item["locator_json"]), anchor_json=json.dumps(item["anchor_json"])))
        review = {
            "row_key": "node:fn.tools.audit", "round": 1, "verdict": "pass", "row_sha256": "0" * 64,
            "reason": "mate", "reviewer_checklist_version": "1", "reviewed_at": "2026-12-02T00:00:00+00:00",
        }
        rows.upsert("review", review)
        self.merge_in(kb, rows)

        failed = c2(kb)
        self.assertFalse(failed.ok)
        self.assertIn("migrate.py --ids", failed.detail)
        preview = kb.migrate(apply=False)
        self.assertTrue(preview.ok and preview.applied, preview.errors)
        self.applied(kb)
        rows = kb.rows()
        self.assertEqual(
            [r["node_id"] for r in rows.table("node_concept")], ["fn.one/tools.py::sweep"]
        )
        new_key = "edge:fn.one/tools.py::audit|calls|fn.one/tools.py::purge"
        self.assertIsNotNone(rows.get("edge", ("fn.one/tools.py::audit", "calls", "fn.one/tools.py::purge")))
        self.assertEqual(evidence(rows, new_key), [(1, "one", "tools.py", 12, 12)])
        self.assertEqual(reviews(rows, "node:fn.one/tools.py::audit"), [(1, "pass", "0" * 64)])
        self.assertEqual(reviews(rows, "node:fn.tools.audit"), [])
        self.assertTrue(c2(kb).ok, c2(kb).detail)

    def test_an_id_no_table_knows_fails_and_names_the_row(self) -> None:
        kb, _, _ = self.migrated()
        rows = kb.rows()
        rows.upsert("node_concept", {"node_id": "fn.tools.ghost", "concept": "carts", "evidence": "x", "confidence": "heuristic"})
        self.merge_in(kb, rows)
        self.assertFalse(c2(kb).ok)
        files = kb.files()
        result = kb.migrate()
        self.assertFalse(result.ok)
        self.assertIn("node_concept:fn.tools.ghost|carts", result.errors[0])
        self.assertEqual(kb.files(), files)

    def test_an_unlisted_reviewed_old_id_prompts_one_rerun(self) -> None:
        kb, _, _ = self.migrated()
        rows = kb.rows()
        review = {
            "row_key": "node:fn.tools.ghost", "round": 1, "verdict": "pass", "row_sha256": "0" * 64,
            "reason": "x", "reviewer_checklist_version": "1", "reviewed_at": "2026-12-02T00:00:00+00:00",
        }
        rows.upsert("review", review)
        self.merge_in(kb, rows)
        self.assertFalse(c2(kb).ok)
        self.applied(kb)
        self.assertEqual(reviews(kb.rows(), "node:fn.tools.ghost"), [(1, "pass", "0" * 64)])
        self.assertTrue(c2(kb).ok, c2(kb).detail)

    def test_a_reviewed_old_node_that_no_table_lists_is_not_accepted(self) -> None:
        kb, repo = _KB(self.tmp), self.tmp / "one"
        commit(repo, {"tools.py": TOOLS})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        for node in kb.rows().table("node"):
            kb.review(f"node:{node['id']}")
        self.assertFalse(c2(kb).ok)


class ResolvePathTest(_Case):
    def test_evidence_follows_the_move_and_the_demotion_is_listed(self) -> None:
        kb, repo = _KB(self.tmp), self.tmp / "one"
        commit(repo, {"jobs/tools.py": 'def run(kind):\n    """Send."""\n    return kind\n\n\ndef helper(x):\n    return run(x)\n'})
        kb.source("one", repo)
        self.assertTrue(kb.extract().ok)
        node, call = "node:fn.one/jobs/tools.py::run", "edge:fn.one/jobs/tools.py::helper|calls|fn.one/jobs/tools.py::run"
        kb.record("evidence", code_evidence(repo, node, 2, "jobs/tools.py", 3, "run"))
        kb.record("evidence", code_evidence(repo, call, 2, "jobs/tools.py", 7, "helper"))
        kb.review(node)
        kb.promote(node)
        (repo / "tasks").mkdir()
        git(repo, "mv", "jobs/tools.py", "tasks/tools.py")
        commit(repo, {})
        self.assertTrue(kb.extract().ok)
        result = kb.migrate(resolve_paths=(("one", "jobs/tools.py", "tasks/tools.py"),))
        self.assertTrue(result.ok, result.errors)
        rows = kb.rows()
        new_node = "node:fn.one/tasks/tools.py::run"
        new_call = "edge:fn.one/tasks/tools.py::helper|calls|fn.one/tasks/tools.py::run"
        self.assertEqual(
            evidence(rows, new_node), [(1, "one", "tasks/tools.py", 1, 3), (2, "one", "jobs/tools.py", 3, 3)]
        )
        self.assertEqual(
            evidence(rows, new_call), [(1, "one", "tasks/tools.py", 7, 7), (2, "one", "jobs/tools.py", 7, 7)]
        )
        self.assertIn(new_node, result.lowered)


class UnparsedFileTest(_Case):
    def test_rows_of_a_file_that_cannot_be_parsed_are_left_untouched(self) -> None:
        kb, repo = _KB(self.tmp), self.tmp / "one"
        broken = "def first(pair):\n    return pair\n\n\ndef both(pair):\n    return first(pair)\n\n\nprint 'old'\n"
        commit(repo, {"generic.py": broken, "plain.py": "def plain(x):\n    return x\n"})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        kb.review("node:fn.generic.both")
        kb.promote("node:fn.generic.both")
        kb.concept("fn.generic.both", "pairs")
        before = {k: v for k, v in snapshot(kb.rows()).items() if "generic" in str(k)}
        result = self.applied(kb)
        after = snapshot(kb.rows())
        self.assertEqual({k: after.get(k) for k in before}, before)
        self.assertEqual((result.deleted, result.lowered), ((), ()))
        self.assertIn("cannot be parsed", result.held["node:fn.generic.both"])
        self.assertEqual(sha(kb.rows(), "node:fn.generic.both"), reviews(kb.rows(), "node:fn.generic.both")[0][2])
        self.assertIsNotNone(kb.rows().get("node", ("fn.one/plain.py::plain",)))
        self.assertTrue(c2(kb).ok, c2(kb).detail)


class WriteFailureTest(_Case):
    def test_a_rejected_write_leaves_the_config_and_counts_nothing(self) -> None:
        kb = self.two_sources()
        config = (kb.dir / "kb.toml").read_bytes()
        files = kb.files()
        with mock.patch.object(LivingChange, "keep", side_effect=ValueError("refusing to write inconsistent dumps")):
            result = kb.migrate()
        self.assertFalse(result.ok)
        self.assertIn("refusing to write", result.errors[0])
        self.assertEqual((kb.files(), (kb.dir / "kb.toml").read_bytes()), (files, config))
        self.assertNotIn("outcomes", json.loads(kb.tables()[0].read_text(encoding="utf-8")))
        self.applied(kb)

    def two_sources(self) -> _KB:
        kb, repo = _KB(self.tmp), self.tmp / "one"
        commit(repo, {"tools.py": TOOLS})
        kb.source("one", repo)
        old_extract(kb.dumps, {"one": repo})
        return kb


class InitTest(_Case):
    def test_init_refuses_an_existing_kb_without_force(self) -> None:
        kb = self.tmp / "kb"

        def init(*extra: str) -> int:
            return in_program.start("init", ["--pack", "packs/code-repo", "--kb", str(kb), *extra], cwd=ROOT).returncode

        self.assertEqual(init(), 0)

        def files() -> dict[str, bytes]:
            return {p.name: p.read_bytes() for p in [kb / "kb.toml", *(kb / "dumps").iterdir()]}

        before = files()
        self.assertEqual(init(), 1)
        self.assertEqual(files(), before)
        self.assertEqual(init("--force"), 0)

        # A newer program gave the KB a table this one does not know: starting over must not half happen.
        (kb / "dumps" / "from_later.sql").write_text("", encoding="utf-8")
        config = (kb / "kb.toml").read_text(encoding="utf-8")
        (kb / "kb.toml").write_text(config.replace(f'"{DEFAULT_FORMAT}"', '"sqldump-9"'), encoding="utf-8")
        before = files()
        self.assertEqual(init("--force"), 1)
        self.assertEqual(files(), before)


if __name__ == "__main__":
    unittest.main()
