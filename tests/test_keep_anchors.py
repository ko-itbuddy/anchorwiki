"""A source commit rewrites only the evidence of the files it changed."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.application.keep_anchors import keep_stored_anchors  # noqa: E402
from gungye_wiki.application.migrate_uc import set_codec  # noqa: E402
from gungye_wiki.domain.model import Rows, Source  # noqa: E402
from built_once import copy_of  # noqa: E402
from hosted import HOST, use_host  # noqa: E402
from living_codec import said_by_files  # noqa: E402
from test_fresh_read import CODE_V1, GitKBCase, commit_push, git  # noqa: E402

OTHER = "def other():\n    return 1\n"


def lines(kb: Path) -> set[str]:
    return {f"{p.name}:{line}" for p in (kb / "dumps").glob("*.sql") for line in p.read_text(encoding="utf-8").splitlines()}


def cited(kb: Path) -> set[str]:
    """Every citation and passage, with its place and anchor, as the files say them: a row lies in several."""
    rows = said_by_files(str(kb / "dumps")).rows
    return {repr(sorted(row.items())) for table in ("evidence", "chunk") for row in rows.table(table)}


class ExtractAndIngestTest(GitKBCase):
    def again(self) -> set[str]:
        before = lines(self.kb)
        for script in ("fetch", "ingest", "extract"):
            self.ok(script)
        return lines(self.kb) - before

    def setUp(self) -> None:
        super().setUp()
        commit_push(self.author, {"code/other.py": OTHER}, "other")
        self.register()

    def test_an_unrelated_commit_rewrites_no_evidence(self) -> None:
        self.assertEqual(self.again(), set())
        commit_push(self.author, {"code/README": "x\n"}, "unrelated")
        # sqldump-6 updates detail_sha on the node_source_index row in node.sql alongside node_source_index.sql and row_time.sql.
        self.assertEqual({row.split(":")[0] for row in self.again()}, {"node.sql", "node_source_index.sql", "row_time.sql"})  # the index of the source, and since when it is so

    def test_a_table_of_a_newer_version_stops_every_command(self) -> None:
        (self.kb / "dumps" / "later.sql").write_text("", encoding="utf-8")
        for script, *args in (("query", "app"), ("answer", "app"), ("ingest",), ("extract",), ("check",), ("build",)):
            with self.subTest(script):
                cp = self.cli(script, *args)
                self.assertNotEqual(cp.returncode, 0)
                self.assertIn("unknown dump table file: later.sql", cp.stdout + cp.stderr)
                self.assertNotIn("Traceback", cp.stderr)

    def test_a_changed_file_gets_new_anchors_and_the_others_stay(self) -> None:
        tip = commit_push(self.author, {"code/app.py": "# moved\n" + CODE_V1}, "moved")
        before = cited(self.kb)
        self.again()
        changed = cited(self.kb) - before
        self.assertTrue(changed)
        self.assertTrue(all("app.py" in row and tip in row for row in changed), changed)

    def test_a_commit_that_left_the_history_is_not_kept(self) -> None:
        git(self.author, "commit", "-q", "--amend", "-m", "another first line")
        git(self.author, "push", "-qf", "origin", "HEAD:main")
        tip = git(self.author, "rev-parse", "HEAD")
        self.assertIn(tip, "".join(self.again()))


def _three_commits(repo: Path) -> list[str]:
    """A repository in which `f.py` stays the same through three commits; their names, oldest first."""
    git(repo, "init", "-q", "-b", "main")
    commits = []
    for n in range(3):
        (repo / "f.py").write_text("x = 1\n", encoding="utf-8", newline="\n")
        (repo / f"n{n}").write_text("", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-qm", str(n))
        commits.append(git(repo, "rev-parse", "HEAD"))
    return commits


class RuleTest(unittest.TestCase):
    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.commits = list(copy_of(_three_commits, self.repo))
        self.vcs = GitVersionControl()
        self.src = Source("s", "code", str(self.repo), "main")

    def row(self, key: str, commit: str, blob: str = "b", path: str = "f.py") -> dict:
        anchor = {"commit": commit, "blob_sha": blob, "sha256": "t"}
        return {"row_key": key, "seq": 1, "kind": "code", "source": "s",
                "locator_json": json.dumps({"path": path, "line": 1}), "anchor_json": json.dumps(anchor)}

    def kept(self, stored: list[dict], written: list[dict]) -> list[str]:
        rows = keep_stored_anchors(Rows({"evidence": stored}), Rows({"evidence": written}), {"s": self.src}, self.vcs)
        return [json.loads(r["anchor_json"])["commit"] for r in rows.table("evidence")]

    def test_the_rule(self) -> None:
        first, second, tip = self.commits
        gone = "0" * 40
        for name, stored, written, wanted in (
            ("same file", [self.row("node:a", first)], [self.row("node:a", tip)], [first]),
            ("other content", [self.row("node:a", first, "old")], [self.row("node:a", tip)], [tip]),
            ("other file", [self.row("node:a", first, path="g.py")], [self.row("node:a", tip)], [tip]),
            ("a commit that is gone", [self.row("node:a", gone)], [self.row("node:a", tip)], [tip]),
            ("a new fact in a known file", [self.row("node:a", first)], [self.row("node:b", tip)], [first]),
            ("each keeps its own", [self.row("node:a", first), self.row("node:b", second)],
             [self.row("node:a", tip), self.row("node:b", tip)], [first, second]),
            ("its own before the latest", [self.row("node:a", first), self.row("node:b", tip)],
             [self.row("node:a", tip), self.row("node:b", tip)], [first, tip]),
        ):
            with self.subTest(name):
                self.assertEqual(self.kept(stored, written), wanted)

    def test_ancestry_says_the_same_from_one_list(self) -> None:
        git(self.repo, "checkout", "-q", "-b", "side", self.commits[0])
        git(self.repo, "commit", "-q", "--allow-empty", "-m", "side")
        side = git(self.repo, "rev-parse", "HEAD")
        asked = {**dict.fromkeys(self.commits, True), side: False, "0" * 40: False, self.commits[1][:9]: True}
        with command_scope():
            self.assertEqual({c: self.vcs.ancestry(self.src, c) for c in asked}, asked)
            self.assertEqual({c: self.vcs.is_ancestor(self.src, c) for c in asked}, asked)
        settings = Path(self.enterContext(tempfile.TemporaryDirectory()))
        use_host(self, self.repo.parent, settings)
        shallow = settings / "shallow"
        git(self.repo, "clone", "-q", "--depth", "1", "-b", "main", f"{HOST}{self.repo.name}", str(shallow))
        src = Source("s", "code", str(shallow), "main")
        self.assertEqual([self.vcs.ancestry(src, c) for c in self.commits], [None, None, True])


    def test_one_process_answers_for_all_commits(self) -> None:
        with command_scope(), mock.patch("subprocess.run", wraps=subprocess.run) as run:
            for commit in [*self.commits, "0" * 40]:
                self.vcs.ancestry(self.src, commit)
            asked = [" ".join(call.args[0]) for call in run.call_args_list]
        self.assertEqual(sum("rev-list" in a for a in asked), 1, asked)
        self.assertFalse([a for a in asked if "merge-base" in a])

    def test_a_path_that_named_another_file_then_is_not_kept(self) -> None:
        (self.repo / "app").mkdir()
        (self.repo / "app" / "a.py").write_text("same\n", encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "outer only")
        before = git(self.repo, "rev-parse", "HEAD")
        (self.repo / "app" / "app").mkdir()
        (self.repo / "app" / "app" / "a.py").write_text("same\n", encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "the same path in the source")
        now = git(self.repo, "rev-parse", "HEAD")
        self.src = Source("s", "code", str(self.repo / "app"), "main")
        blob = self.vcs.blob_sha(self.src, now, "app/a.py")
        self.assertEqual(self.vcs.blob_sha(self.src, before, "app/a.py"), blob)  # same content, another file
        row = lambda commit: self.row("node:a", commit, blob, "app/a.py")  # noqa: E731
        self.assertEqual(self.kept([row(before)], [row(now)]), [now])
        self.assertEqual(self.kept([self.row("node:a", before, blob, "a.py")], [self.row("node:a", now, blob, "a.py")]), [before])


def _first_files(repo: Path) -> str:
    """A repository with one commit of three files; its name."""
    git(repo, "init", "-q", "-b", "main")
    (repo / "app").mkdir()
    for name, text in {"a.py": "a\n", "b.py": "b\n", "app/c d.py": "c\n"}.items():
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "first")
    return git(repo, "rev-parse", "HEAD")


class LastChangeTest(unittest.TestCase):
    """The commit that last changed a file must hold the content the file has now."""

    def setUp(self) -> None:
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve() / "repo"
        self.vcs, self.src = GitVersionControl(), Source("s", "code", str(self.repo), "main")
        self.first = copy_of(_first_files, self.repo)

    def commit(self, message: str, **files: str) -> str:
        for name, text in files.items():
            (self.repo / name).parent.mkdir(exist_ok=True)
            (self.repo / name).write_text(text, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", message)
        return git(self.repo, "rev-parse", "HEAD")

    def last(self, *paths: str, src: Source | None = None) -> dict[str, str]:
        src = src or self.src
        tip = self.vcs.head(src)
        blobs = {p: self.vcs.blob_sha(src, tip, p) for p in paths}
        found = self.vcs.last_changes(src, tip, blobs)
        for path, commit in found.items():
            self.assertEqual(self.vcs.blob_sha(src, commit, path), blobs[path])
        return found

    def test_each_file_has_its_own_commit(self) -> None:
        second = self.commit("second", **{"a.py": "a2\n", "가.py": "k\n"})
        self.commit("third", other="x")
        self.assertEqual(self.last("a.py", "b.py", "app/c d.py", "가.py"),
                         {"a.py": second, "b.py": self.first, "app/c d.py": self.first, "가.py": second})
        self.assertEqual(self.last("c d.py", src=Source("s", "code", str(self.repo / "app"), "main")), {"c d.py": self.first})

    def test_merges_name_the_commit_that_holds_the_content(self) -> None:
        git(self.repo, "checkout", "-q", "-b", "side")
        self.commit("side", **{"a.py": "side\n", "b.py": "side\n"})
        git(self.repo, "checkout", "-q", "main")
        main = self.commit("main", **{"a.py": "main\n"})
        with self.assertRaises(subprocess.CalledProcessError) as stopped:
            git(self.repo, "merge", "-q", "side")
        self.assertEqual(stopped.exception.returncode, 1)  # a conflict, and not a merge that never began
        self.assertTrue((self.repo / ".git" / "MERGE_HEAD").is_file())
        merged = self.commit("solved", **{"a.py": "both\n"})
        self.assertEqual(self.last("a.py", "b.py"), {"a.py": merged, "b.py": merged})
        git(self.repo, "checkout", "-q", "-b", "other", main)
        self.commit("other", **{"a.py": "other\n"})
        git(self.repo, "checkout", "-q", "main")
        git(self.repo, "merge", "-q", "-s", "ours", "-m", "ours", "other")
        self.assertEqual(self.last("a.py"), {"a.py": merged})

    def test_settings_of_the_user_do_not_change_it(self) -> None:
        git(self.repo, "mv", "a.py", "moved.py")
        moved = self.commit("moved")
        settings = use_host(self, self.repo.parent, Path(self.enterContext(tempfile.TemporaryDirectory())))
        for name, value in (("log.follow", "true"), ("log.diffMerges", "off"), ("diff.renames", "copies"), ("log.showSignature", "true")):
            git(self.repo, "config", "--file", str(settings), name, value)
        self.assertEqual(self.last("moved.py"), {"moved.py": moved})

    def test_files_of_many_commits_are_read_by_two_processes(self) -> None:
        link = self.repo / "link"
        link.symlink_to("a.py")
        commits = [self.commit(str(n), **{"a.py": f"a{n}\r\nsecond\n"}) for n in range(5)]
        files = {c: ["a.py", "app/c d.py", "link", "not-there", "app"] for c in [*commits, "0" * 40]}

        def seen() -> list:
            told = []
            for commit, paths in files.items():
                for path in paths:
                    for ask in (self.vcs.exists, self.vcs.show, self.vcs.blob_sha):
                        try:
                            told.append(ask(self.src, commit, path))
                        except (RuntimeError, FileNotFoundError) as exc:
                            told.append(type(exc))
            return told

        plain = seen()
        with command_scope():
            with mock.patch("subprocess.run", wraps=subprocess.run) as run:
                self.vcs.prefetch_all(self.src, files)
            asked = [call.args[0] for call in run.call_args_list]
            self.assertEqual(sum("cat-file" in a for a in asked), 2, asked)
            self.assertLessEqual(len(asked), 6)  # two of them look at the settings of the repository
            self.assertEqual(seen(), plain)

    def test_a_shallow_clone_tells_nothing(self) -> None:
        self.commit("second", **{"b.py": "b2\n"})
        use_host(self, self.repo.parent, Path(self.enterContext(tempfile.TemporaryDirectory())))
        shallow = self.repo.parent / "shallow"
        git(self.repo, "clone", "-q", "--depth", "1", f"{HOST}{self.repo.name}", str(shallow))
        self.assertEqual(self.last("a.py", src=Source("s", "code", str(shallow), "main")), {})

    def test_two_people_write_the_same_line(self) -> None:
        changed = self.commit("change", **{"a.py": "a2\n"})
        lines = []
        for name in ("one", "two"):  # each reads the source at another commit
            tip = self.commit(name, **{name: "x"})
            blob = self.vcs.blob_sha(self.src, tip, "a.py")
            row = RuleTest.row(self, "node:a", tip, blob, "a.py")  # type: ignore[arg-type]
            rows = keep_stored_anchors(Rows.empty(), Rows({"evidence": [row]}), {"s": self.src}, self.vcs)
            lines.append(rows.table("evidence")[0]["anchor_json"])
        self.assertEqual(lines[0], lines[1])
        self.assertEqual(json.loads(lines[0])["commit"], changed)


class FormatTest(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def test_the_codec_is_never_lowered(self) -> None:
        for before, after in (("sqldump", "sqldump-2"), ("sqldump-2", "sqldump-2"), ("sqldump-3", "sqldump-3"), ("sqldump-4", "sqldump-4")):
            with self.subTest(before):
                (self.dir / "kb.toml").write_text(f'pack = "p"\ncodec = "{before}"\n', encoding="utf-8")
                set_codec(LocalFS(ROOT), str(self.dir))
                self.assertIn(f'codec = "{after}"', (self.dir / "kb.toml").read_text(encoding="utf-8"))

    def test_an_unknown_table_stops_every_read_and_write(self) -> None:
        dumps, codec = self.dir / "dumps", WikiCodec()
        codec.write(str(dumps), Rows.empty())
        (dumps / "later.sql").write_text("", encoding="utf-8")
        for name, use in (
            ("read", lambda: codec.read(str(dumps))), ("load", lambda: codec.load(str(dumps))),
            ("one table", lambda: codec.look(str(dumps), "source").__enter__()), ("write", lambda: codec.write(str(dumps), Rows.empty())),
        ):
            with self.subTest(name), self.assertRaisesRegex(ValueError, "unknown dump table file: later.sql"):
                use()


if __name__ == "__main__":
    unittest.main()
