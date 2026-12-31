"""tests/publish_examples.py with an invented program repository and a local bare repository as the public one."""

from __future__ import annotations

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]

import publish_examples as publisher  # noqa: E402
import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.peers import read_identity, write_identity  # noqa: E402
from tests.living_codec import passages_here  # noqa: E402

WHO = {f"GIT_{role}_{what}": value for role in ("AUTHOR", "COMMITTER")
       for what, value in (("NAME", "Ada"), ("EMAIL", "ada@users.noreply.github.com"))}
WIKI = "tea/kb"


def git(folder: Path, *args: str) -> str:
    done = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8", check=True)
    return done.stdout.strip()


def program(*args: str) -> None:
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / args[0]), *args[1:]], capture_output=True, text=True, encoding="utf-8", check=False)
    if done.returncode:
        raise AssertionError(f"{args[0]}: {done.stdout}{done.stderr}")


def write(file: Path, text: str) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text(text, encoding="utf-8", newline="\n")


def commit_all(folder: Path, said: str) -> None:
    git(folder, "add", "-A")
    git(folder, "commit", "-q", "-m", said)


class TestPublishExamples(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, {**WHO, "GUNGYE_WIKI_CONFIG_DIR": str(cls.top / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(cls.top / "cache")}))
        cls.source = cls.top / "source"
        for path, text in (("examples/tea/code/brew.py", "def brew_minutes(leaf):\n    \"\"\"Green tea steeps two minutes.\"\"\"\n    return 2\n"),
                           ("examples/tea/docs/brew.md", "# Brewing\n\n## Time\n\nGreen tea steeps for two minutes.\n"),
                           ("examples/tea/eval.json", "[]\n"), ("examples/tea/eval.blind.json", "[\"unread\"]\n"),
                           ("tests/examples_repo/README.md", "# 예제\n"), ("tests/examples_repo/README.en.md", "# Examples\n"),
                           ("tests/examples_repo/gitignore", "kb.db\nkb.db-*\n.state/\n"), ("tests/examples_repo/gitattributes", "* text=auto eol=lf\n"),
                           ("LICENSE", "a licence\n")):
            write(cls.source / path, text)
        git(cls.source, "init", "-q", "-b", "main")
        commit_all(cls.source, "sources")
        kb = str(cls.source / "examples" / WIKI)
        program("init.py", "--pack", "code-repo", "--kb", kb)
        program("add_source.py", "tea-code", "../code", "--kind", "code", "--kb", kb)
        program("add_source.py", "tea-docs", "../docs", "--kind", "doc", "--kb", kb)
        program("update.py", "--kb", kb)
        write(cls.source / ".gitignore", "kb.db\nkb.db-*\n.state/\n")
        commit_all(cls.source, "the wiki")

        cls.public = cls.top / "public.git"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(cls.public)], check=True)
        cls.clone = cls.top / "clone"
        git(cls.top, "clone", "-q", str(cls.public), str(cls.clone))
        git(cls.clone, "remote", "remove", "origin")  # a folder as origin would need a person's trust
        with contextlib.redirect_stdout(io.StringIO()) as out:
            publisher.publish(cls.clone, cls.source)
        cls.said = out.getvalue()

    def fresh(self) -> Path:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "fresh"
        git(self.top, "clone", "-q", str(self.clone), str(folder))
        git(folder, "remote", "remove", "origin")
        return folder

    def declare(self, folder: Path) -> None:
        """What a person says with `peers.py name --visibility public`; a test has no terminal to say it in."""
        write_identity(folder / WIKI, replace(read_identity(folder / WIKI), visibility="public"))
        commit_all(folder, "declared public")

    def test_the_clone_holds_the_examples_without_the_unread_questions(self) -> None:
        files = git(self.clone, "ls-files").splitlines()
        for path in ("tea/code/brew.py", "tea/docs/brew.md", "tea/eval.json", f"{WIKI}/kb.toml", f"{WIKI}/dumps/evidence.sql",
                     "README.md", "README.en.md", "LICENSE", ".gitignore", ".gitattributes", "published.json"):
            self.assertIn(path, files)
        self.assertFalse([one for one in files if "blind" in one or one.endswith("kb.db")])
        self.assertEqual(git(self.clone, "status", "--porcelain"), "")

    def test_the_wiki_cites_commits_of_its_own_repository(self) -> None:
        files = {one.name: one.read_text(encoding="utf-8") for one in (self.clone / WIKI / "dumps").glob("*.sql")}
        # node_source_index.sql says at which commit the files were read; update leaves it while their content is the same
        for commit in git(self.source, "log", "--format=%H").splitlines():
            self.assertEqual([name for name, text in files.items() if commit in text and name != "node_source_index.sql"], [])
        self.assertTrue([commit for commit in git(self.clone, "log", "--format=%H").splitlines() if commit in files["evidence_anchor.sql"]])

    def test_a_wiki_nobody_declared_public_is_named_with_the_command(self) -> None:
        self.assertIn("publish_examples.py", self.said.partition("not declared public")[2])
        self.assertEqual([one for one in publisher.differences(self.clone, "HEAD", self.source) if "public" not in one], [])
        self.assertIn("public", " ".join(publisher.differences(self.clone, "HEAD", self.source)))

    def test_publishing_again_makes_no_commit(self) -> None:
        folder = self.fresh()
        self.declare(folder)
        before = git(folder, "rev-parse", "HEAD")
        with contextlib.redirect_stdout(io.StringIO()):
            publisher.publish(folder, self.source)
        self.assertEqual(git(folder, "rev-parse", "HEAD"), before)

    def test_an_address_that_is_not_for_the_public_stops_it_before_anything_is_written(self) -> None:
        folder = self.fresh()
        before = git(folder, "rev-parse", "HEAD")
        for role in ("AUTHOR", "COMMITTER"):
            with self.subTest(role), mock.patch.dict(os.environ, {f"GIT_{role}_EMAIL": "ada@home.example"}):
                with self.assertRaises(publisher.Stop) as stopped:
                    publisher.publish(folder, self.source)
                self.assertIn(role.lower(), str(stopped.exception))
                self.assertNotIn("ada@home.example", str(stopped.exception))
                self.assertEqual((git(folder, "status", "--porcelain"), git(folder, "rev-parse", "HEAD")), ("", before))
        self.declare(folder)
        with mock.patch.dict(os.environ, {name: "ada@home.example" for name in WHO if name.endswith("EMAIL")}), contextlib.redirect_stdout(io.StringIO()):
            publisher.publish(folder, self.source, address="ada@home.example")

    def test_a_pushed_and_cloned_copy_is_the_same_until_one_file_changes(self) -> None:
        folder = self.fresh()
        self.declare(folder)
        git(folder, "push", "-q", str(self.public), "HEAD:main")
        copy = folder.parent / "shallow"
        git(folder.parent, "clone", "-q", "--depth", "1", self.public.as_uri(), str(copy))
        self.assertEqual(publisher.differences(copy, "HEAD", self.source), [])
        write(copy / "tea" / "docs" / "brew.md", "# Brewing\n\nThree minutes.\n")
        (copy / WIKI / "dumps" / "node.sql").unlink()  # guard-ok: an invented wiki in a temporary folder
        write(copy / "extra.txt", "not ours\n")
        commit_all(copy, "changed by hand")
        found = publisher.differences(copy, "HEAD", self.source)
        for path in ("tea/docs/brew.md", f"{WIKI}/dumps/node.sql", "extra.txt"):
            self.assertIn(path, " ".join(found))
        self.assertEqual(len(found), 3, found)

    def test_a_changed_original_is_published_and_the_wiki_follows(self) -> None:
        source = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "source"
        git(self.top, "clone", "-q", str(self.source), str(source))
        folder = self.fresh()
        self.declare(folder)
        write(source / "examples" / "tea" / "docs" / "brew.md", "# Brewing\n\n## Time\n\nGreen tea steeps for three minutes.\n")
        commit_all(source, "three")
        self.assertIn("tea/docs/brew.md", " ".join(publisher.differences(folder, "HEAD", source)))
        with contextlib.redirect_stdout(io.StringIO()):
            publisher.publish(folder, source)
        self.assertEqual(publisher.differences(folder, "HEAD", source), [])
        self.assertIn("three minutes", passages_here(folder / WIKI))

    def test_a_changed_wiki_drops_an_old_file_left_by_an_earlier_build(self) -> None:
        source = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "source"
        git(self.top, "clone", "-q", str(self.source), str(source))
        folder = self.fresh()
        self.declare(folder)
        stale = folder / WIKI / "dumps" / "chunk_locator_extra.sql"
        write(stale, "INSERT INTO chunk_locator_extra VALUES ('07RR8KSHXY0DF', 'url', 'https://example.invalid');\n")
        commit_all(folder, "leftover dump from an earlier build")
        write(source / "examples" / "tea" / "docs" / "brew.md", "# Brewing\n\n## Time\n\nGreen tea steeps for four minutes.\n")
        commit_all(source, "four")
        with contextlib.redirect_stdout(io.StringIO()):
            publisher.publish(folder, source)
        self.assertFalse(stale.exists())
        self.assertEqual(publisher.differences(folder, "HEAD", source), [])

    def test_a_folder_that_holds_something_else_is_left_alone(self) -> None:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        write(folder / "mine.txt", "mine\n")
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(publisher.main([str(folder)]), 2)
        self.assertEqual([one.name for one in folder.iterdir()], ["mine.txt"])


if __name__ == "__main__":
    unittest.main()
