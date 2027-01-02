"""Git sources with an origin are always read at their latest remote state."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
import in_program  # noqa: E402
from built_once import copy_of  # noqa: E402
from folders import remove_tree  # noqa: E402
from hosted import HOST, hosted_at, use_host  # noqa: E402

from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.vcs import worktree_snapshot  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, Anchor, DriftStatus, Locator, Source  # noqa: E402
from gungye_wiki.domain.row_time import with_merge_attributes  # noqa: E402

CODE_V1 = "def apply_refund(amount):\n    return amount\n"
CODE_V2 = "def apply_refund(amount):\n    return amount - 1\n"
DOC_V1 = "# Refund rule\n\nThe refund window is thirty days.\n"
DOC_V2 = "# Refund rule\n\nThe refund window is fourteen days.\n"


def git(cwd: Path, *args: str) -> str:
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    cp = subprocess.run(["git", *identity, *args], cwd=str(cwd), capture_output=True, text=True, check=True)
    return cp.stdout.strip()


def commit_push(repo: Path, files: dict[str, str], msg: str) -> str:
    for rel, text in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", msg)
    git(repo, "push", "-q", "origin", "HEAD:main")
    return git(repo, "rev-parse", "HEAD")


def _first_commit(tmp: Path) -> None:
    """The bare remote, the author's clone that pushed the first commit, and the user's clone of it."""
    with hosted_at(tmp):
        git(tmp, "init", "-q", "--bare", "-b", "main", str(tmp / "remote.git"))
        author = tmp / "author"
        git(tmp, "clone", "-q", f"{HOST}remote.git", str(author))
        git(author, "checkout", "-qB", "main")
        commit_push(author, {"code/app.py": CODE_V1, "docs/guide.md": DOC_V1}, "v1")
        git(tmp, "clone", "-q", f"{HOST}remote.git", str(tmp / "user"))


class GitKBCase(unittest.TestCase):
    """A bare remote, an author clone, a user clone and a KB outside both."""

    start = staticmethod(_first_commit)  # what the folder of a test begins with
    own_process = False  # True where a test is about processes: every command is then one of its own

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.global_config = use_host(self, self.tmp)
        self.scratch = self.tmp / "scratch"
        self.scratch.mkdir()
        self.remote, self.author, self.user = (self.tmp / name for name in ("remote.git", "author", "user"))
        copy_of(self.start, self.tmp)
        self.kb = self.tmp / "kb"
        self.kb.mkdir()
        self._write_kb_toml(ROOT / "packs" / "code-repo")

    def _write_kb_toml(self, pack: Path) -> None:
        (self.kb / "kb.toml").write_text(
            f'pack = "{pack.as_posix()}"\nstore = "sqlite"\ncodec = "{DEFAULT_FORMAT}"\ncache = "null"\n',
            encoding="utf-8",
        )
        (self.kb / "dumps").mkdir(exist_ok=True)
        (self.kb / "dumps" / ".gitattributes").write_text(with_merge_attributes(""), encoding="utf-8")

    def cli(self, script: str, *args: str) -> subprocess.CompletedProcess[str]:
        env = dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(self.scratch))
        return in_program.start(script, [*args, "--kb", str(self.kb)], env, own_process=self.own_process)

    def ok(self, script: str, *args: str) -> str:
        cp = self.cli(script, *args)
        self.assertEqual(cp.returncode, 0, f"{script}: {cp.stdout}{cp.stderr}")
        return cp.stdout

    def register(self) -> None:
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        self.ok("add_source", "guide", str(self.user / "docs"), "--kind", "doc")
        for script in ("fetch", "ingest", "extract", "build"):
            self.ok(script)

    def dumps(self) -> str:
        return "".join(p.read_text(encoding="utf-8") for p in sorted((self.kb / "dumps").rglob("*")) if p.is_file())

    def checkout_state(self) -> tuple[str, ...]:
        return tuple(
            git(self.user, *args)
            for args in (("rev-parse", "HEAD"), ("rev-parse", "main"), ("branch", "--show-current"), ("status", "--porcelain"))
        )

    def assert_no_leftovers(self) -> None:
        self.assertEqual(list(self.scratch.glob("kag-snapshot-*")), [])
        self.assertEqual(len(git(self.user, "worktree", "list").splitlines()), 1)


class NothingKeptTest(GitKBCase):
    """`cache = "null"`: each command reads the texts of passages for itself, also the one that builds the store."""

    def said_by_build(self) -> str:
        """What `build` wrote to stderr, without the stacks that tests/__init__.py prints of a slow run: they quote this file."""
        return "\n".join(line for line in self.cli("build").stderr.splitlines() if not line.startswith(" "))

    def assert_store_is_whole(self) -> None:
        line = next(line for line in self.ok("check").splitlines() if "C4_" in line)
        self.assertTrue(line.startswith("ok"), line)
        self.assertNotIn("no text on this computer", self.cli("check").stderr)

    def test_the_store_that_is_built_has_the_texts(self) -> None:
        self.register()
        self.assertNotIn("no text on this computer", self.said_by_build())
        self.assert_store_is_whole()

    def test_the_one_after_a_deletion_has_them_too(self) -> None:
        self.register()
        self.ok("delete", "node:fn.app/app.py::apply_refund", "--reason", "not ours", "--apply")
        self.assert_store_is_whole()

    def test_without_the_originals_it_is_built_and_says_what_is_missing(self) -> None:
        self.register()
        remove_tree(self.user)
        self.assertNotIn("no text on this computer", self.said_by_build())  # the texts that this computer has are kept
        elsewhere = self.tmp / "elsewhere"  # as a computer that has the settings and the SQL files only
        shutil.copytree(self.kb / "dumps", elsewhere / "dumps")
        shutil.copy(self.kb / "kb.toml", elsewhere)
        self.kb = elsewhere
        built = self.cli("build")
        self.assertEqual(built.returncode, 0, built.stderr)
        self.assertIn("no text on this computer", built.stderr)


class FreshReadTest(GitKBCase):
    def test_remote_commit_is_detected_for_code_and_documents(self) -> None:
        self.register()
        before = self.checkout_state()
        commit_push(self.author, {"code/app.py": CODE_V2, "docs/guide.md": DOC_V2}, "v2")

        answer = self.ok("answer", "window")
        self.assertIn("fourteen", answer)
        self.assertNotIn("thirty", answer)
        self.assertIn("## 4b.", self.ok("answer", "apply_refund"))
        self.assertEqual(before, self.checkout_state())
        self.assertNotIn("kag-snapshot-", self.dumps())
        self.assert_no_leftovers()

    def test_no_branch_and_its_explicit_name_share_one_snapshot(self) -> None:
        self.ok("add_source", "app", str(self.user / "code"), "--kind", "code", "--branch", "main")
        self.ok("add_source", "app_default", str(self.user / "docs"), "--kind", "code")
        for script in ("fetch", "ingest", "extract", "build"):
            self.ok(script)
        self.assertIn("apply_refund", self.ok("answer", "apply_refund"))
        self.assert_no_leftovers()

    def test_changed_original_shows_new_value_and_is_not_verified(self) -> None:
        commit_push(self.author, {"code/app.py": "def apply_refund(amount):\n    return 30\n"}, "thirty")
        git(self.user, "pull", "-q")
        self.register()
        commit_push(self.author, {"code/app.py": "def apply_refund(amount):\n    return 7\n"}, "seven")

        answer = self.ok("answer", "apply_refund")
        self.assertIn("the original has changed", answer.split("## 1.")[0])
        verified = answer.split("## 4. ")[1].split("## 4b.")[0]
        self.assertNotIn("return 30", verified)
        changed = answer.split("## 4b.")[1]
        self.assertIn("return 30", changed)
        self.assertIn("return 7", changed)
        self.assertNotIn("드리프트 **0건**", answer)

        query = self.ok("query", "apply_refund")
        self.assertIn("NOTICE: the original has changed", query)
        self.assertNotIn("return 30", query.split("[Changed originals]")[0])
        self.assertIn("return 7", query.split("[Changed originals]")[1])

    def test_kb_repository_source_is_read_offline_and_behind_kb_warns(self) -> None:
        # KB and source in one repository: working tree is read, only the KB upstream is checked.
        self.kb = self.user / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        self._write_kb_toml(ROOT / "packs" / "code-repo")
        self.register()
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        cp = self.cli("answer", "apply_refund")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("1 commit(s) behind", cp.stderr)
        self.assertIn("1 commit(s) behind", cp.stdout.split("## 5.")[1])
        self.assertNotIn("return amount - 1", cp.stdout)
        (self.user / "code" / "app.py").write_text("def apply_refund(amount):\n    return 7\n", encoding="utf-8")
        git(self.user, "commit", "-qam", "local only")  # code sources read the local branch
        self.assertIn("return 7", self.ok("answer", "apply_refund"))

        git(self.user, "remote", "set-url", "origin", f"{HOST}gone.git")
        for script, args in (("fetch", ()), ("answer", ("apply_refund",))):
            cp = self.cli(script, *args)
            self.assertEqual(cp.returncode, 0, cp.stderr)
            self.assertIn("could not be checked", cp.stderr)
        self.assertEqual(list(self.scratch.glob("kag-snapshot-*")), [])

    def test_read_never_writes_record_is_gated_and_query_rejects_manual(self) -> None:
        self.register()
        sha = git(self.user, "rev-parse", "HEAD")
        commit_push(self.author, {"code/app.py": CODE_V2}, "v2")
        stale = {
            "kind": "code", "source": "app",
            "locator_json": json.dumps({"path": "app.py", "line": 1, "line_end": 2}),
            "anchor_json": json.dumps({"commit": sha, "sha256": "0" * 64}),
        }
        row = {
            "id": "fn.app.other", "type": "function", "label": "other", "summary": "", "attrs_json": "{}",
            "origin": "agent", "confidence": "heuristic",
        }
        cp = self.cli("record", "node", "--json", json.dumps(row), "--evidence", json.dumps(stale))
        self.assertEqual(cp.returncode, 1, cp.stdout)
        self.assertIn("changed at the source", cp.stderr)
        commit_push(self.author, {"code/app.py": "# header\n" + CODE_V1}, "v3 moved")
        before = self.dumps()
        self.ok("query", "apply_refund")
        self.assertEqual(before, self.dumps())  # read commands never write
        self.ok("sync", "once")
        self.assertNotEqual(before, self.dumps())  # the explicit write re-anchors to the remote state
        self.assertEqual(self.cli("query", "apply_refund", "--sync", "manual").returncode, 2)

    def test_manual_answer_reads_the_fetched_ref_when_origin_is_gone(self) -> None:
        self.register()
        guide = self.user / "docs" / "guide.md"
        guide.write_text(DOC_V2, encoding="utf-8")
        git(self.user, "commit", "-qam", "not pushed")
        guide.write_text(DOC_V1.replace("thirty days", "seven days"), encoding="utf-8")
        git(self.user, "remote", "set-url", "origin", f"{HOST}gone.git")
        with mock.patch.dict(os.environ, {in_program.OWN_PROCESS: "0"}), \
                mock.patch.object(worktree_snapshot, "run_git", wraps=worktree_snapshot.run_git) as run:  # counted here
            cp = self.cli("answer", "refund window", "--sync", "manual")
        self.assertEqual(cp.returncode, 0, cp.stdout + cp.stderr)
        self.assertIn("thirty days", cp.stdout)
        self.assertNotIn("fourteen days", cp.stdout)
        self.assertNotIn("seven days", cp.stdout)
        commands = {call.args[1][0] for call in run.call_args_list}
        self.assertTrue(commands)
        self.assertTrue(commands.isdisjoint({"ls-remote", "fetch", "pull", "clone"}), commands)
        self.assert_no_leftovers()

    def test_unreachable_remote_exits_4_without_touching_the_kb(self) -> None:
        self.register()
        before = self.dumps()
        git(self.user, "remote", "set-url", "origin", f"{HOST}gone.git")
        for script, args in (
            ("answer", ("refund",)), ("query", ("refund",)), ("check", ()), ("ingest", ()),
            ("extract", ()), ("refresh", ()), ("fetch", ()), ("review", ("next",)),
            ("promote", ("node:none",)), ("sync", ("once",)),
        ):
            cp = self.cli(script, *args)
            self.assertEqual(cp.returncode, 4, f"{script}: {cp.stdout}{cp.stderr}")
            self.assertIn("source 'app'", cp.stderr)
        self.assertEqual(before, self.dumps())
        self.assert_no_leftovers()

    def test_path_missing_on_origin_fails_and_leaves_no_worktree(self) -> None:
        self.register()
        git(self.author, "rm", "-rq", "docs")
        commit_push(self.author, {}, "drop docs")
        cp = self.cli("answer", "refund")
        self.assertEqual(cp.returncode, 4, cp.stderr)
        self.assertIn("'guide'", cp.stderr)
        self.assert_no_leftovers()

    def test_unpushed_changes_warn_and_are_not_read(self) -> None:
        self.register()
        (self.user / "docs" / "guide.md").write_text(DOC_V2, encoding="utf-8")
        cp = self.cli("answer", "window")
        self.assertEqual(cp.returncode, 0, cp.stderr)
        self.assertIn("안 된 파일 1개는 빠졌습니다: guide.md", cp.stderr)
        self.assertIn("thirty", cp.stdout)
        self.assertNotIn("fourteen", cp.stdout)

    def test_a_commit_that_is_not_pushed_is_said_as_that(self) -> None:
        self.register()
        (self.user / "docs" / "guide.md").write_text(DOC_V2, encoding="utf-8")
        git(self.user, "commit", "-qam", "not pushed")
        cp = self.cli("answer", "window")
        self.assertIn("커밋했지만 push 안 한 파일 1개는 빠졌습니다: guide.md", cp.stderr)
        self.assertNotIn("커밋 안 된 파일", cp.stderr)

    def test_the_same_lines_in_a_force_pushed_commit(self) -> None:
        """The answer reads them where they stand now; the stored commit is not servable until the next update."""
        self.register()
        git(self.author, "commit", "-q", "--amend", "-m", "rewritten")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        cp = self.cli("check")
        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertIn("not servable", cp.stdout)
        fact = json.loads(self.ok("answer", "apply_refund", "--format", "json"))["facts"][0]
        self.assertIn(f"git:{git(self.author, 'rev-parse', 'HEAD')[:12]} ", fact["evidence"][0]["version"])
        commit_push(self.author, {"code/app.py": CODE_V2}, "another text")
        git(self.author, "commit", "-q", "--amend", "-m", "rewritten again")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        self.assertIn("is not in the history", self.ok("answer", "apply_refund", "--format", "json"))


class CodeAdapterDriftTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        git(self.repo, "init", "-q", "-b", "main")
        self.src = Source(name="app", kind="code", location=str(self.repo), main_branch="main", settings_json="{}")

    def write(self, text: str) -> None:
        (self.repo / "app.py").write_text(text, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "c")

    def test_duplicate_blocks_are_reported_as_changed(self) -> None:
        block = "def f():\n    return 1\n"
        self.write(block)
        adapter = CodeEvidenceAdapter()
        loc = Locator(kind="code", data={"path": "app.py", "line": 1, "line_end": 2})
        gye = adapter.anchor(self.src, loc)
        self.write("# moved\n" + block)
        self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.MOVED)
        self.write("# moved\n" + block + block)
        self.assertEqual(adapter.is_current(self.src, loc, gye).status, DriftStatus.CHANGED)

    def test_markdown_locator_does_not_crash(self) -> None:
        self.write("x = 1\n")
        loc = Locator(kind="code", data={"doc_id": "a.md", "section": "root", "paragraph": 1})
        drift = CodeEvidenceAdapter().is_current(self.src, loc, Anchor(kind="code", data={}))
        self.assertEqual(drift.status, DriftStatus.CHANGED)
        self.assertIn("path", drift.detail)


class CodeMarkdownIngestTest(GitKBCase):
    def test_ingest_refuses_markdown_chunks_in_a_code_source(self) -> None:
        pack = self.tmp / "pack"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        rules = (pack / "extract.toml").read_text(encoding="utf-8")
        rules = rules.replace('globs = ["*.py"]\nstrategy = "code_symbols"', 'globs = ["*.md"]\nstrategy = "markdown_sections"', 1)
        (pack / "extract.toml").write_text(rules, encoding="utf-8")
        self._write_kb_toml(pack)
        self.ok("add_source", "notes", str(self.user / "docs"), "--kind", "code", "--branch", "main")
        cp = self.cli("ingest")
        self.assertEqual(cp.returncode, 1, cp.stdout)
        self.assertIn("'doc' source", cp.stderr)


if __name__ == "__main__":
    unittest.main()
