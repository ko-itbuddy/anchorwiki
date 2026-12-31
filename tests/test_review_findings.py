"""One test for each fault that must not come back (invented fixtures only)."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _path in (str(ROOT), str(ROOT / "tests")):
    if _path not in sys.path:
        sys.path.insert(0, _path)

import tests  # noqa: E402, F401 - settings of its own
from tests.folders import keep_dumps_in_git  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from tests.living_codec import WikiCodec, rows_here  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.gateway import record_row  # noqa: E402
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Rows, Source  # noqa: E402
from hosted import HOST, use_host  # noqa: E402
from test_fresh_read import CODE_V1, CODE_V2, DOC_V1, DOC_V2, GitKBCase, commit_push, git  # noqa: E402
from tests.hashes import read_of  # noqa: E402

PACK = ROOT / "packs" / "code-repo"
ODD_TEXT = "a\fb\u2028c\u2029d\x0be\x1cf\x85g\r\nh\ri 'quoted' || char(10)"


def node(node_id: str, label: str = "x", summary: str = "") -> dict[str, str]:
    return {
        "id": node_id, "type": "function", "label": label, "summary": summary,
        "attrs_json": json.dumps({"path": "app.py", "symbol": label}),
        "origin": "agent", "confidence": "heuristic",
    }


class RemoteFindingsTest(GitKBCase):
    def test_01_embedded_bare_repository_cannot_run_commands(self) -> None:
        trap = self.user / "trap"
        git(self.tmp, "init", "-q", "--bare", "-b", "main", str(trap))
        marker = self.tmp / "executed"
        for key, value in (
            ("core.bare", "false"), ("core.worktree", trap.as_posix()),
            ("remote.origin.url", "ssh://example.invalid/x"),
            ("core.sshCommand", f"touch {marker.as_posix()}; false"),
        ):
            git(self.tmp, "config", "--file", str(trap / "config"), key, value)
        (trap / "src").mkdir()
        (trap / "src" / "a.md").write_text(DOC_V1, encoding="utf-8")
        self.cli("add_source", "trap", str(trap / "src"), "--kind", "doc")
        for script, args in (("fetch", ()), ("answer", ("refund",)), ("ingest", ())):
            self.assertEqual(self.cli(script, *args).returncode, 4)
        self.assertFalse(marker.exists())

    def test_03_refresh_waits_for_the_lock_and_keeps_a_concurrent_record(self) -> None:
        self.register()
        commit_push(self.author, {"code/app.py": "# moved\n" + CODE_V1}, "v2")
        self.ok("fetch")
        codec, pack = WikiCodec(), TomlPackLoader().load(str(PACK))
        dumps = str(self.kb / "dumps")
        said = next({k: c[k] for k in ("source", "locator_json", "anchor_json")} | {"kind": "doc"}
                    for c in codec.read(dumps).table("chunk") if c["source"] == "guide")
        with codec.locked(dumps):
            refresh = subprocess.Popen(
                [sys.executable, str(ROOT / "scripts" / "refresh.py"), "--kb", str(self.kb)],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            )
            time.sleep(2)
            self.assertIsNone(refresh.poll())
            self.assertTrue(record_row(codec, dumps, pack, faults_of, "node", node("fn.concurrent"), [said]).ok)
        _, err = refresh.communicate()
        self.assertEqual(refresh.returncode, 0, err)
        self.assertIn("fn.concurrent", self.dumps())

    def test_04_rechunking_keeps_reviewed_links_and_numbers_duplicate_sections(self) -> None:
        self.register()
        codec = WikiCodec()
        chunk = next(c for c in codec.read(str(self.kb / "dumps")).table("chunk") if c["source"] == "guide")
        link = {"chunk_id": chunk["chunk_id"], "node_id": "fn.rule", "origin": "agent", "confidence": "heuristic"}
        evidence = {k: chunk[k] for k in ("source", "locator_json", "anchor_json")} | {"kind": "doc"}
        self.ok("record", "node", "--json", json.dumps(node("fn.rule")), "--evidence", json.dumps(evidence))
        self.ok("record", "chunk_node", "--json", json.dumps(link), "--evidence", json.dumps(evidence))
        row_key = f"chunk_node:{chunk['chunk_id']}|fn.rule"
        self.ok("review", "add", "--row-key", row_key, *read_of(self.kb, row_key), "--verdict", "pass", "--reason", "read it")
        self.ok("promote", row_key)

        twice = "## Same\n\nSame words.\n\n"
        commit_push(self.author, {"docs/guide.md": "# Refund rule\n\nNew text.\n\n" + twice + twice}, "v2")
        self.ok("ingest")
        self.ok("build")
        rows = rows_here(self.kb, sources="read")
        chunks = rows.table("chunk")
        self.assertIn(chunk["chunk_id"], [c["chunk_id"] for c in chunks])
        self.assertIn((chunk["chunk_id"], "fn.rule", "confirmed"), [(r["chunk_id"], r["node_id"], r["confidence"]) for r in rows.table("chunk_node")])
        self.assertEqual([c["text"] for c in chunks].count("Same words."), 2)

    def test_06_another_repository_cloned_inside_the_kb_directory_is_snapshotted(self) -> None:
        git(self.kb, "init", "-q", "-b", "main")
        git(self.kb, "clone", "-q", f"{HOST}remote.git", str(self.kb / "vendor"))
        self.ok("add_source", "vendored", str(self.kb / "vendor" / "docs"), "--kind", "doc")
        for script in ("fetch", "ingest", "build"):
            self.ok(script)
        commit_push(self.author, {"docs/guide.md": DOC_V2}, "v2")
        self.assertIn("fourteen", self.ok("answer", "window"))

    def test_09_fetch_ignores_configured_refspecs(self) -> None:
        self.register()
        git(self.user, "config", "--add", "remote.origin.fetch", "+refs/heads/main:refs/heads/hijacked")
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        self.ok("answer", "refund")
        self.assertNotIn("hijacked", git(self.user, "branch", "--list"))

    def test_10_unverified_text_and_escaping_paths_are_refused(self) -> None:
        self.register()
        (self.tmp / "outside.md").write_text(DOC_V1, encoding="utf-8")
        before = self.dumps()
        real = next(
            c for c in WikiCodec().read(str(self.kb / "dumps")).table("chunk") if c["source"] == "guide"
        )
        invented = dict(real, chunk_id="chk.invented", text="Refunds are unlimited.")
        cp = self.cli("record", "chunk", "--json", json.dumps(invented))
        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        for doc_id in (str(self.tmp / "outside.md"), "../../outside.md"):
            escaped = dict(invented, locator_json=json.dumps({"doc_id": doc_id, "section": "root", "paragraph": 1}))
            self.assertEqual(self.cli("record", "chunk", "--json", json.dumps(escaped)).returncode, 1)
            with self.assertRaises(ValueError):
                DocEvidenceAdapter()._doc_path(
                    Source(name="d", kind="doc", location=str(self.user / "docs")), doc_id
                )
        self.assertEqual(before, self.dumps())

    def test_a_and_c_changed_items_leave_the_tables_and_gone_is_a_count(self) -> None:
        self.register()
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        before = self.dumps()
        answer = self.ok("answer", "apply_refund")
        tables = answer.split("## 4b.")[0]
        self.assertNotIn("fn.app/app.py::apply_refund` (function)", tables)
        self.assertNotIn("--`contains`-->", tables)
        named = next(line for line in tables.splitlines() if line.startswith("- `fn.app/app.py::apply_refund`"))
        self.assertIn("원본이 바뀌었습니다. 지금 확인된 사실이 아닙니다", named)  # named with its numbers, and no badge or place like a fact
        for like_a_fact in ("[heuristic", "[confirmed", "app.py:1"):
            self.assertNotIn(like_a_fact, named)
        self.assertIn("1개 중 0개, 1개는 원본이 바뀜", tables)
        changed = answer.split("## 4b.")[1]
        self.assertIn("node:fn.app/app.py::apply_refund", changed)
        self.assertIn("app.py:1-2", changed)
        included = self.ok("answer", "apply_refund", "--include-stale").split("## 4. ")[0]
        self.assertIn("fn.app/app.py::apply_refund` (function)", included)
        self.assertIn("[changed]", included)
        query = self.ok("query", "apply_refund").split("[Changed originals]")[0]
        self.assertNotIn("fn.app/app.py::apply_refund (function)", query)
        self.assertIn("[changed]", self.ok("query", "apply_refund", "--include-stale"))

        git(self.author, "rm", "-q", "code/app.py")
        commit_push(self.author, {"code/other.py": "x = 1\n"}, "v3")
        self.assertIn("gone: 원본이 사라진 항목", self.ok("answer", "apply_refund"))
        self.assertIn("gone: ", self.ok("query", "apply_refund"))
        self.assertEqual(before, self.dumps())


class LocalFindingsTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.src = Source(name="app", kind="code", location=str(self.repo), main_branch="main", settings_json="{}")

    def write(self, text: str, name: str = "app.py") -> None:
        (self.repo / name).write_text(text, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "c", "--allow-empty")

    def anchored(self, text: str, line: int, end: int, symbol: str | None = None):
        self.write(text)
        adapter = CodeEvidenceAdapter()
        data = {"path": "app.py", "line": line, "line_end": end} | ({"symbol": symbol} if symbol else {})
        loc = Locator(kind="code", data=data)
        return adapter, loc, adapter.anchor(self.src, loc)

    def test_02_odd_characters_round_trip(self) -> None:
        codec, folder = WikiCodec(), str(self.tmp / "kb" / "dumps")
        rows = Rows.empty()
        rows.upsert("node", node("fn.odd", summary=ODD_TEXT))
        codec.write(folder, rows)
        self.assertEqual(codec.read(folder).table("node")[0]["summary"], ODD_TEXT)
        self.assertEqual(codec.check_format(folder), [])

    def test_05_identical_block_in_another_function_is_not_a_move(self) -> None:
        adapter, loc, gye = self.anchored("def a():\n    return 30\n\ndef b():\n    return 1\n", 2, 2)
        self.write("def a():\n    return 7\n\ndef b():\n    return 30\n")
        self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.CHANGED)
        self.write("# header\ndef a():\n    return 30\n")
        self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.MOVED)

    def test_05_unchanged_revision_manifest_does_not_skip_the_text_check(self) -> None:
        folder = self.tmp / "docs"
        folder.mkdir()
        (folder / ".revisions.json").write_text('{"g.md": "1"}', encoding="utf-8")
        (folder / "g.md").write_text(DOC_V1, encoding="utf-8")
        adapter, src = DocEvidenceAdapter(), Source(name="d", kind="doc", location=str(folder))
        loc = Locator(kind="doc", data={"doc_id": "g.md", "section": "Refund rule", "paragraph": 1})
        gye = adapter.anchor(src, loc)
        (folder / "g.md").write_text(DOC_V2, encoding="utf-8")
        self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.CHANGED)

    def test_07_shallow_clone_is_not_treated_as_rewritten_history(self) -> None:
        adapter, loc, gye = self.anchored("x = 1\n", 1, 1)
        self.write("y = 2\n", "other.py")
        use_host(self, self.tmp)
        shallow = self.tmp / "shallow"
        git(self.tmp, "clone", "-q", "--depth", "1", f"{HOST}repo", str(shallow))
        src = Source(name="app", kind="code", location=str(shallow), main_branch="main", settings_json="{}")
        self.assertIsNone(adapter.vcs.ancestry(src, gye.data["commit"], "main"))
        self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.SAME)

    def test_08_git_environment_is_ignored_and_listing_errors_are_loud(self) -> None:
        self.write("x = 1\n")
        vcs = GitVersionControl()
        with mock.patch.dict(os.environ, {"GIT_DIR": str(self.tmp / "nowhere")}):
            self.assertEqual(vcs.list_files(self.src), ["app.py"])
        with self.assertRaises(RuntimeError):
            vcs.list_files(self.src, "no-such-ref")

    def test_b_changed_module_is_not_gone_and_a_failed_check_is_unchecked(self) -> None:
        adapter, loc, gye = self.anchored("def f():\n    return 1\n", 1, 2, symbol="app")
        self.write("def f():\n    return 2\n")
        self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.CHANGED)
        with mock.patch.object(adapter.vcs, "exists", side_effect=RuntimeError("boom")):
            self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.UNCHECKED)
        symbol_loc = Locator(kind="code", data={**loc.data, "symbol": "f"})
        self.write("def g():\n    return 1\n")
        drift = adapter.is_current(self.src, symbol_loc, Anchor(kind="code", data=dict(gye.data)))
        self.assertEqual(drift.status, DriftStatus.GONE)


class DumpSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.kb = Path(tmp.name).resolve()
        self.folder = str(self.kb / "dumps")
        self.codec, self.pack = WikiCodec(), TomlPackLoader().load(str(PACK))
        self.store = SqliteStore(str(self.kb / "kb.db"))
        rows = Rows.empty()
        for mig in self.pack.migrations:
            rows.upsert(
                "schema_migration",
                {"version": mig.version, "pack": self.pack.name, "applied_at": "2026-01-01", "sha256": mig.sha256},
            )
        rows.upsert("node", node("fn.a", "a"))
        self.codec.write(self.folder, rows)

    def build(self, **kwargs):
        return build_kb(self.codec, self.store, SystemClock(), self.folder, self.pack, **kwargs)

    def ids(self) -> set[str]:
        return {n["id"] for n in self.store.load_all().table("node")}

    def execute_on_store(self, statement: str) -> None:
        conn = sqlite3.connect(str(self.store.db_path))
        conn.execute(statement)
        conn.commit()
        conn.close()

    def test_d1_a_failed_dump_write_leaves_the_database_alone(self) -> None:
        rows = self.codec.read(self.folder)
        rows.upsert("source", {"name": "app", "kind": "code", "location": "../app", "main_branch": "main", "settings_json": "{}"})
        self.codec.write(self.folder, rows)
        self.assertTrue(self.build().ok)
        with mock.patch("gungye_wiki.adapters.store.unit._replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                record_row(self.codec, self.folder, self.pack, faults_of, "node", node("fn.b", "b"), [{
                    "kind": "code", "source": "app", "locator_json": {"path": "app.py", "line": 1, "line_end": 1},
                    "anchor_json": {"commit": "0" * 40, "sha256": "0" * 64}}])
        self.assertEqual(self.ids(), {"fn.a"})

    def test_d2_a_crash_between_files_leaves_one_whole_set(self) -> None:
        def counts() -> tuple[int, int]:
            rows = self.codec.read(self.folder)
            return len(rows.table("node")), len(rows.table("concept"))

        keep_dumps_in_git(self.kb)
        rows = self.codec.read(self.folder)
        rows.upsert("node", node("fn.b", "b"))
        rows.upsert("concept", {"key": "refund", "phrase": "refund", "confidence": "heuristic"})
        real = os.replace
        # Crash before COMMIT (old set), then after one of the two files has moved (new set).
        for fail_on, expected in ((1, (1, 0)), (3, (2, 1))):
            calls: list[str] = []

            def crash(src, dst):
                calls.append(str(dst))
                if len(calls) == fail_on:
                    raise KeyboardInterrupt
                real(src, dst)

            with mock.patch("os.replace", crash), self.assertRaises(KeyboardInterrupt):
                self.codec.write(self.folder, rows)
            self.assertEqual(counts(), expected)

    def test_d3_rows_written_behind_the_dumps_are_never_dropped(self) -> None:
        self.assertTrue(self.build().ok)
        self.execute_on_store(
            "INSERT INTO concept (key, phrase, confidence) VALUES ('only-in-db', 'x', 'heuristic')"
        )
        refused = self.build()
        self.assertFalse(refused.ok)
        self.assertIn("only-in-db", refused.errors[0])
        recovery = list(self.kb.glob("kb.db-recovery-*"))
        self.assertEqual(len(recovery), 1)
        self.assertIn(str(recovery[0]), refused.errors[0])
        self.assertTrue(self.build(discard_db_changes=True).ok)

    def test_d3_legacy_database_is_copied_aside_and_pulls_or_deletes_do_not_trigger(self) -> None:
        self.assertTrue(self.build().ok)
        rows = self.codec.read(self.folder)
        rows.delete("node", ("fn.a",))
        rows.upsert("node", node("fn.pulled", "p"))
        shutil.rmtree(self.folder)  # what a git pull does: new files, not written through this database
        self.codec.write(self.folder, rows)
        result = self.build()
        self.assertTrue(result.ok)
        self.assertIsNone(result.warning)

        self.execute_on_store("DELETE FROM build_info WHERE key = 'content_hash'")
        result = self.build()
        self.assertTrue(result.ok)
        self.assertRegex(result.warning, r"copied to .*kb\.db-legacy-.*delete that copy")
        self.assertEqual(len(list(self.kb.glob("kb.db-legacy-*"))), 1)


if __name__ == "__main__":
    unittest.main()
