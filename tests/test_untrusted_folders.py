"""A KB or a source folder from someone else must not start programs, move files or show files of the user.

All folders are invented and made in a temporary place; "a program ran" is an empty marker file.
"""

from __future__ import annotations

import io
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402

from kagkit.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from kagkit.adapters.evidence.web_adapter import WebEvidenceAdapter  # noqa: E402
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.adapters.vcs import git_facts  # noqa: E402
from kagkit.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from kagkit.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from kagkit.adapters.vcs.source_files import files_under  # noqa: E402
from kagkit.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter  # noqa: E402
from kagkit.domain.model import Anchor, Locator, Rows, Source, SourceUnreachableError  # noqa: E402

POSIX = unittest.skipUnless(os.name == "posix", "the markers are written by a POSIX shell")


class Case(GitKBCase):
    """`self.user` is the folder that came from someone else."""

    def setUp(self) -> None:
        super().setUp()
        self.marks = self.tmp / "marks"
        self.marks.mkdir()
        self.settings = self.tmp / "settings"
        self.settings.mkdir()
        self.global_config = self.tmp / "global-gitconfig"
        self.global_config.write_text("[core]\n\tautocrlf = false\n", encoding="utf-8")
        env = {"KAG_CONFIG_DIR": str(self.settings), "GIT_CONFIG_GLOBAL": str(self.global_config), "GIT_CONFIG_NOSYSTEM": "1"}
        patched = mock.patch.dict(os.environ, env)
        patched.start()
        self.addCleanup(patched.stop)

    def mark(self, name: str, then: str = "") -> str:
        return f"touch '{self.marks / name}'; {then or 'true'}"

    def ran(self) -> list[str]:
        return sorted(p.name for p in self.marks.iterdir())

    def use(self) -> str:
        """All that a command does with a source: snapshot, fetch, list, read. Returns the refusal."""
        source = Source("app", "code", str(self.user / "code"), "main")
        snapshotter = GitWorktreeSnapshotter(lambda message: None)
        said = []
        try:
            for step in (
                lambda: snapshotter.snapshot("app", source.location, "main", kb_dir="", require_path=True),
                lambda: self.read_all(source),
            ):
                try:
                    step()
                except (SourceUnreachableError, RuntimeError) as exc:
                    said.append(str(exc))
        finally:
            snapshotter.close()
        return " | ".join(said)

    @staticmethod
    def read_all(source: Source) -> None:
        vcs = GitVersionControl()
        ok, info = vcs.fetch(source)
        if not ok:
            raise RuntimeError(info)
        sha = vcs.head(source)
        vcs.list_files(source, sha)
        vcs.show(source, sha, "app.py")
        vcs.read_files(source, sha, ["app.py"])
        vcs.versions(source, "app.py")
        vcs.commits_of(source, "app.py")
        vcs.paths_ever(source)


@POSIX
class TestSettingsOfTheFolder(Case):
    def test_a_setting_that_names_a_program_stops_git_and_is_named(self) -> None:
        commit_push(self.author, {".gitattributes": "*.py filter=x diff=x\n"}, "attributes")
        git(self.user, "pull", "-q")
        run = self.mark("RAN")
        for key, value in {
            "core.sshCommand": run,
            "core.gitProxy": run,
            "core.askPass": run,
            "core.alternateRefsCommand": run,
            "credential.helper": f"!{run}",
            "credential.https://git.example.invalid.helper": "/opt/x",
            "diff.external": run,
            "diff.x.textconv": run,
            "diff.x.command": run,
            "filter.x.smudge": self.mark("RAN", "cat"),
            "filter.x.clean": self.mark("RAN", "cat"),
            "filter.x.process": run,
            "filter.lfs.smudge": self.mark("RAN", "cat"),
            "gc.recentObjectsHook": run,
            "gpg.program": run,
            "gpg.ssh.defaultKeyCommand": run,
            "hook.x.command": run,
            "http.saveCookies": "true",
            "http.https://git.example.invalid.cookieFile": "/opt/x",
            "includeIf.gitdir:/tmp/**.path": "/opt/x",
            "lfs.customtransfer.x.path": "/opt/x",
            "protocol.ext.allow": "always",
            "remote.origin.uploadpack": self.mark("RAN", "git-upload-pack"),
            "remote.origin.receivepack": run,
            "remote.origin.vcs": "x",
            "remote.other.url": f"ext::sh -c {run}",
            "url.ext::sh .insteadOf": "https://",
        }.items():
            with self.subTest(key):
                git(self.user, "config", key, value)
                try:
                    said = self.use()
                    self.assertEqual(self.ran(), [])
                    self.assertIn(key.lower(), said.lower())
                    self.assertIn(str(self.settings / "trusted-folders.txt"), said)
                    self.assertNotIn("touch", said)  # the key, never the value
                finally:
                    git(self.user, "config", "--unset", key)
                    for left in self.marks.iterdir():
                        left.unlink()
        self.assertEqual(self.use(), "")

    def test_what_our_commands_do_not_need_is_off_without_a_refusal(self) -> None:
        run = self.mark("RAN", "false")
        hooks = self.user / "own-hooks"
        for folder in (hooks, self.user / ".git" / "hooks"):
            folder.mkdir(exist_ok=True)
            for name in ("post-checkout", "reference-transaction", "post-index-change", "pre-auto-gc"):
                (folder / name).write_text(f"#!/bin/sh\n{self.mark('RAN')}\n", encoding="utf-8")
                (folder / name).chmod(0o755)
        for key, value in {
            "core.fsmonitor": run, "core.pager": run, "core.editor": run, "pager.log": run, "pager.show": run,
            "alias.fetch": f"!{run}", "alias.show": f"!{run}", "merge.ours.driver": "true", "core.hooksPath": str(hooks),
            "submodule.x.update": f"!{run}", "log.showSignature": "true", "gc.auto": "1",
        }.items():
            git(self.user, "config", key, value)
        commit_push(self.author, {"code/more.py": "x = 1\n"}, "something to fetch")
        for left in self.marks.iterdir():
            left.unlink()  # our own set-up ran git with these settings
        self.assertEqual(self.use(), "")
        self.assertEqual(self.ran(), [])

    def test_a_hidden_setting_is_found(self) -> None:
        (self.user / "more.cfg").write_text(f"[core]\n\tsshCommand = {self.mark('RAN')}\n", encoding="utf-8")
        git(self.user, "config", "include.path", "../more.cfg")
        self.assertIn("core.sshcommand", self.use())
        git(self.user, "config", "--unset", "include.path")
        git(self.user, "config", "extensions.worktreeConfig", "true")
        git(self.user, "config", "--worktree", "core.sshCommand", self.mark("RAN"))
        self.assertIn("core.sshcommand", self.use())

    def test_git_inside_a_submodule_is_not_started(self) -> None:
        part = self.tmp / "part"
        git(self.tmp, "init", "-q", "-b", "main", str(part))
        (part / "a.py").write_text("a = 1\n", encoding="utf-8")
        git(part, "add", ".")
        git(part, "commit", "-qm", "part")
        allow = ("-c", "protocol.file.allow=always")
        git(self.author, *allow, "submodule", "--quiet", "add", str(part), "code/part")
        git(self.author, "config", "-f", ".gitmodules", "submodule.code/part.fetchRecurseSubmodules", "true")
        git(self.author, "config", "-f", ".gitmodules", "submodule.code/part.ignore", "none")
        git(self.author, "add", "-A")
        git(self.author, "commit", "-qm", "with a part")
        git(self.author, "push", "-q", "origin", "HEAD:main")
        git(self.user, "pull", "-q")
        git(self.user, *allow, "submodule", "--quiet", "update", "--init")
        inner = self.user / "code" / "part"
        git(inner, "config", "remote.origin.uploadpack", self.mark("RAN", "git-upload-pack"))
        git(inner, "config", "core.fsmonitor", self.mark("RAN", "false"))
        (part / "a.py").write_text("a = 2\n", encoding="utf-8")
        git(part, "commit", "-qam", "newer")
        git(self.author / "code" / "part", *allow, "pull", "-q", "origin", "main")
        git(self.author, "commit", "-qam", "newer part")
        git(self.author, "push", "-q", "origin", "HEAD:main")
        with mock.patch.dict(os.environ, {"GIT_ALLOW_PROTOCOL": "file"}):
            self.assertEqual(self.use(), "")
        self.assertEqual(self.ran(), [])

    def test_a_folder_the_user_listed_is_used(self) -> None:
        git(self.user, "config", "remote.origin.uploadpack", self.mark("RAN", "git-upload-pack"))
        listed = self.settings / "trusted-folders.txt"
        for content in ("", f"# {self.user}\n", f"{self.tmp}\n", f"{self.user}/code\n", "user\n"):
            listed.write_text(content, encoding="utf-8")
            self.assertIn("remote.origin.uploadpack", self.use(), content)
        listed.write_text(f"# mine\n{self.user}\n", encoding="utf-8")
        listed.chmod(0o666)
        self.assertIn("remote.origin.uploadpack", self.use(), "others may have written this list")
        self.assertEqual(self.ran(), [])
        listed.chmod(0o600)
        self.assertEqual(self.use(), "")
        self.assertEqual(self.ran(), ["RAN"])

    def test_the_settings_of_the_user_go_on_working(self) -> None:
        commit_push(self.author, {".gitattributes": "*.py filter=mine\n"}, "attributes")
        git(self.tmp, "config", "--file", str(self.global_config), "filter.mine.smudge", self.mark("MINE", "cat"))
        git(self.tmp, "config", "--file", str(self.global_config), "credential.helper", f"!{self.mark('X')}")
        git(self.tmp, "config", "--file", str(self.global_config), "core.sshCommand", "ssh -v")
        git(self.tmp, "config", "--file", str(self.global_config), "url.https://a.invalid/.insteadOf", "a:")
        self.assertEqual(self.use(), "")
        self.assertEqual(self.ran(), ["MINE"])

    def test_usual_settings_of_a_repository_are_no_reason_to_stop(self) -> None:
        for key, value in {
            "filter.lfs.smudge": "git-lfs smudge -- %f", "filter.lfs.clean": "git-lfs clean -- %f",
            "filter.lfs.process": "git-lfs filter-process", "filter.lfs.required": "true", "credential.helper": "store",
            "url.https://git.example.invalid/.insteadOf": "git@git.example.invalid:", "user.name": "t",
            "branch.main.rebase": "true", "core.fsmonitor": "true", "lfs.repositoryformatversion": "0",
        }.items():
            git(self.user, "config", key, value)
        self.assertEqual(self.use(), "")

    def test_a_command_says_it_and_ends_with_4(self) -> None:
        self.register()
        git(self.user, "config", "core.sshCommand", self.mark("RAN"))
        done = self.cli("answer", "refund")
        self.assertEqual(done.returncode, 4, done.stderr)
        self.assertIn("core.sshcommand", done.stderr)
        self.assertNotIn("Traceback", done.stderr)
        self.assertEqual(self.ran(), [])

    def test_the_repository_of_the_kb_is_not_passed_over(self) -> None:
        home = self.tmp / "their-kb"
        git(self.tmp, "init", "-q", "-b", "main", str(home))
        git(home, "config", "core.sshCommand", self.mark("RAN"))
        with self.assertRaisesRegex(SourceUnreachableError, "core.sshcommand"):
            GitWorktreeSnapshotter(lambda message: None).check_kb_repo(str(home))

    def test_the_settings_are_read_once_a_command(self) -> None:
        source = Source("app", "code", str(self.user), "main")
        started = []
        real = subprocess.run
        with git_facts.command_scope(), mock.patch(
            "subprocess.run", lambda argv, *a, **k: started.append(argv) or real(argv, *a, **k)
        ):
            vcs = GitVersionControl()
            for name in ("code/app.py", "docs/guide.md"):
                vcs.show(source, "HEAD", name)
        self.assertEqual(sum("--show-scope" in argv for argv in started), 1)


def _source(name: str = "s1") -> dict[str, object]:
    return {"name": name, "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"}


class Folder(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb = self.tmp / "kb"
        self.dumps = self.kb / "dumps"
        self.kb.mkdir()
        self.codec = SqlDumpCodec()
        rows = Rows.empty()
        rows.upsert("source", _source())
        self.codec.write(str(self.dumps), rows)
        self.before = self.content()

    def content(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in self.dumps.iterdir()}

    def link(self, at: Path, to: Path) -> None:
        try:
            at.symlink_to(to, target_is_directory=to.is_dir())
        except OSError as exc:
            self.skipTest(f"no links here: {exc}")


class TestJournal(Folder):
    def journal(self, committed: str, files: dict[str, str]) -> Path:
        folder = self.kb / ".state" / "dumps-journal"
        folder.mkdir(parents=True)
        for name, text in files.items():
            (folder / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / name).write_text(text, encoding="utf-8")
        (folder / "COMMIT").write_text(committed, encoding="utf-8")
        return folder

    def refused(self) -> str:
        with self.assertRaises(ValueError) as raised:
            self.codec.read(str(self.dumps))
        self.assertEqual(self.content(), self.before)
        self.assertTrue((self.kb / ".state" / "dumps-journal").exists(), "left there to be looked at")
        return str(raised.exception)

    def test_only_dump_files_are_moved(self) -> None:
        outside = self.tmp / "outside.txt"
        for committed, files in {
            "../../planted.txt": {"../../planted.txt": "x"},
            str(outside): {"node.sql": ""},
            "node.sql other.sql": {"node.sql": "", "other.sql": ""},
            "node.sql": {"node.sql": "", "run.sh": ""},
            "../kb.toml": {"node.sql": ""},
        }.items():
            with self.subTest(committed):
                folder = self.journal(committed, files)
                self.assertIn("nothing was moved", self.refused())
                self.assertFalse(outside.exists() or (self.tmp / "planted.txt").exists())
                for path in sorted(folder.rglob("*"), reverse=True):
                    path.unlink()
                folder.rmdir()

    def test_no_links(self) -> None:
        own = self.tmp / "own.txt"
        own.write_text("mine", encoding="utf-8")
        folder = self.journal("node.sql", {})
        self.link(folder / "node.sql", own)
        self.refused()

    def test_a_state_folder_that_is_a_link(self) -> None:
        elsewhere = self.tmp / "elsewhere"
        (self.kb / ".state").rename(elsewhere)
        self.link(self.kb / ".state", elsewhere)
        with self.assertRaisesRegex(ValueError, "link"):
            self.codec.read(str(self.dumps))

    def test_a_write_that_was_committed_is_still_finished(self) -> None:
        text = self.before["source.sql"].decode().replace("'s1'", "'s2'")
        self.journal("source.sql\nnode.sql", {"source.sql": text})  # node.sql had been moved already
        self.assertEqual([s["name"] for s in self.codec.read(str(self.dumps)).table("source")], ["s2"])
        self.assertFalse((self.kb / ".state" / "dumps-journal").exists())


class TestDumpsAreData(Folder):
    def test_a_dump_that_is_a_link_is_refused(self) -> None:
        own = self.tmp / "own.txt"
        own.write_text("my own words", encoding="utf-8")
        (self.dumps / "node.sql").unlink()
        self.link(self.dumps / "node.sql", own)
        for read in (
            lambda: self.codec.read(str(self.dumps)),
            lambda: self.codec.read_table(str(self.dumps), "node"),
            lambda: self.codec.fingerprint(str(self.dumps)),
        ):
            with self.assertRaisesRegex(ValueError, "link") as raised:
                read()
            self.assertNotIn("my own", str(raised.exception))

    def test_an_error_does_not_repeat_the_line(self) -> None:
        good = self.before["source.sql"].decode().strip()
        for line in ("my own words", good.replace("NULL", "words"), good.replace("NULL", "NULL words"),
                     good.replace("NULL", "char(10) || words"), good.replace('INTO "source"', 'INTO "words"')):
            (self.dumps / "source.sql").write_text(line + "\n", encoding="utf-8")
            with self.subTest(line), self.assertRaises(ValueError) as raised:
                self.codec.read(str(self.dumps))
            self.assertRegex(str(raised.exception), r"source\.sql:1")
            self.assertNotIn("words", str(raised.exception))

    def test_sql_in_a_dump_is_never_executed(self) -> None:
        good = self.before["source.sql"].decode().strip()
        target = self.tmp / "made.db"
        with mock.patch.object(sqlite3, "connect", side_effect=AssertionError("a database was opened")):
            for line in (f"ATTACH DATABASE '{target}' AS x;", f"{good} DROP TABLE node;", good.replace("NULL", "(SELECT 1)"),
                         good.replace("NULL", "load_extension('x')")):
                (self.dumps / "source.sql").write_text(line + "\n", encoding="utf-8")
                with self.subTest(line), self.assertRaises(ValueError):
                    self.codec.read(str(self.dumps))
        self.assertFalse(target.exists())


class TestLinksOutOfAFolder(Folder):
    def setUp(self) -> None:
        super().setUp()
        self.own = self.tmp / "own"
        self.own.mkdir()
        (self.own / "note.md").write_text("my own words", encoding="utf-8")
        self.docs = self.tmp / "docs"
        self.docs.mkdir()
        (self.docs / "real.md").write_text("# Real\n", encoding="utf-8")
        self.link(self.docs / "one.md", self.own / "note.md")
        self.link(self.docs / "all", self.own)
        self.link(self.docs / "same.md", self.docs / "real.md")

    def test_only_what_lies_in_the_folder_is_listed(self) -> None:
        wanted = ["real.md", "same.md"]
        self.assertEqual([p.name for p in files_under(self.docs, "*.md")], wanted)
        self.assertEqual([Path(p).name for p in LocalFS(ROOT).list_files(str(self.docs), "*.md")], wanted)
        self.assertEqual(NoneVersionControl().list_files(Source("d", "doc", str(self.docs), None)), wanted)

    def test_a_web_snapshot_that_is_a_link(self) -> None:
        web = WebEvidenceAdapter(str(self.docs))
        source = Source("w", "web", "https://example.invalid", None)
        there = web._snapshot_path(source, Locator("web", {}), Anchor("web", {"snapshot": "one.md"}))
        self.assertNotEqual(there.name, "one.md")

    def test_a_kb_whose_folders_lead_out_is_refused(self) -> None:
        (self.kb / "kb.toml").write_text('pack = "packs/code-repo"\n', encoding="utf-8")
        self.link(self.kb / "snapshots", self.own)
        with self.assertRaisesRegex(ValueError, "leads out"):
            LocalFS(ROOT).read_kb_config(str(self.kb))

    def test_nothing_is_written_through_a_link(self) -> None:
        stamp = self.kb / ".state" / "fetch-stamp.json"
        self.link(Path(f"{stamp}.tmp"), self.own / "note.md")
        with self.assertRaisesRegex(ValueError, "link"):
            LocalFS(ROOT).write_json(str(stamp), {})
        self.assertEqual((self.own / "note.md").read_text(encoding="utf-8"), "my own words")


class TestStateFolder(Case):
    def run_main(self, name: str, *args: str) -> tuple[int, str]:
        from importlib import import_module

        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(out):
            code = import_module(f"scripts.{name}").main(list(args))
        return code, out.getvalue()

    def test_a_new_kb_ignores_it(self) -> None:
        home = self.tmp / "team"
        git(self.tmp, "init", "-q", "-b", "main", str(home))
        kb = home / "kb"
        kb.mkdir()
        (kb / ".gitignore").write_text("mine.txt", encoding="utf-8")
        self.assertEqual(self.run_main("init", "--pack", "packs/code-repo", "--kb", str(kb))[0], 0)
        self.assertEqual((kb / ".gitignore").read_text(encoding="utf-8"), "mine.txt\n.state/\n")
        SqlDumpCodec().read(str(kb / "dumps"))
        self.assertTrue((kb / ".state").is_dir())
        git(home, "add", "-A")
        self.assertNotIn(".state", git(home, "ls-files"))

    def test_check_warns_when_git_keeps_it(self) -> None:
        home = self.tmp / "team"
        git(self.tmp, "init", "-q", "-b", "main", str(home))
        kb = home / "kb"
        self.run_main("init", "--pack", "packs/code-repo", "--kb", str(kb))
        SqlDumpCodec().read(str(kb / "dumps"))
        self.assertNotIn("one machine only", self.run_main("check", "--kb", str(kb))[1])
        git(home, "add", "-f", "kb/.state")
        self.assertIn("one machine only", self.run_main("check", "--kb", str(kb))[1])


class TestEvidenceNobodyReads(Case):
    def test_it_is_unchecked_and_never_current(self) -> None:
        self.register()
        pack = self.tmp / "own-pack"
        shutil.copytree(ROOT / "packs" / "code-repo", pack)
        kinds = pack / "evidence.toml"
        kinds.write_text(kinds.read_text(encoding="utf-8").replace('adapter = "code"', 'adapter = "elsewhere"'), encoding="utf-8")
        before = self.cli("answer", "--format", "json", "apply_refund")
        self.assertIn("fn.app/app.py::apply_refund", before.stdout)
        self._write_kb_toml(pack)
        after = self.cli("query", "apply_refund")
        self.assertEqual(after.returncode, 0, after.stderr)
        self.assertIn("could not check", after.stdout)
        self.assertIn("[s1] 0 node(s)", after.stdout)

    def test_a_claim_with_it_is_not_taken(self) -> None:
        from kagkit.adapters.pack_toml import TomlPackLoader
        from kagkit.application.evidence_gate_uc import stale_evidence

        rows = Rows.empty()
        rows.upsert("source", _source())
        SqlDumpCodec().write(str(self.kb / "dumps"), rows)
        said = stale_evidence(
            LocalFS(ROOT), SqlDumpCodec(), TomlPackLoader().load(str(ROOT / "packs" / "code-repo")), {},
            [{"source": "s1", "kind": "doc", "locator_json": "{}", "anchor_json": "{}"}],
            kb_dir=str(self.kb), dump_dir=str(self.kb / "dumps"),
        )
        self.assertEqual(len(said), 1)
        self.assertIn("cannot be checked", said[0])


if __name__ == "__main__":
    unittest.main()
