"""A folder link is told from a folder on every system: a symlink, and a junction of Windows."""

from __future__ import annotations

import io
import os
import shutil
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own
from folders import remove_tree  # noqa: E402
from hosted import HOST  # noqa: E402
from test_fresh_read import commit_push, git  # noqa: E402
from test_untrusted_folders import Case  # noqa: E402

from gungye_wiki.adapters import seen_kbs  # noqa: E402
from gungye_wiki.adapters.system.any_link import all_below, is_link  # noqa: E402
from gungye_wiki.adapters.cache import passing_folder  # noqa: E402
from gungye_wiki.adapters.cache.image_cache import DesignImageCache  # noqa: E402
from gungye_wiki.adapters.ddl.files import load_sql_files  # noqa: E402
from gungye_wiki.adapters.lsp import installer  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import LocalSourceTree  # noqa: E402
from gungye_wiki.adapters.state_lock import state_lock  # noqa: E402
from gungye_wiki.adapters.vcs.inside import kb_link_question, refuse_link_out  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.source_files import content_state  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402


def lead(at: Path, to: Path) -> None:
    """A link to a folder, of the kind that every user of this system can make."""
    if sys.platform == "win32":
        import _winapi

        _winapi.CreateJunction(str(to), str(at))
    else:
        at.symlink_to(to, target_is_directory=True)


def content(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


class TestGitFolder(Case):
    def setUp(self) -> None:
        super().setUp()
        self.mine = self.tmp / "mine"
        git(self.tmp, "clone", "-q", f"{HOST}remote.git", str(self.mine))
        commit_push(self.mine, {"code/more.py": "x = 1\n"}, "mine")
        git(self.mine, "update-ref", "refs/remotes/origin/main", "HEAD~1")

    def test_one_that_leads_elsewhere_is_named(self) -> None:
        real, kept = self.user / ".git", self.tmp / "kept"
        real.rename(kept)
        for name in ("", "refs", "refs/remotes", "objects", "hooks", "worktrees", "logs"):
            at, to = real / name, self.mine / ".git" / name
            to.mkdir(exist_ok=True)
            before = content(self.mine / ".git")
            with self.subTest(name):
                if name:
                    shutil.copytree(kept, real)
                    if at.exists():
                        remove_tree(at)
                lead(at, to)
                try:
                    self.assertIn(f"{f'.git/{name}' if name else '.git'} leads to {to}"[:119], self.use())  # a long address is cut
                    self.assertEqual(content(self.mine / ".git"), before)
                finally:
                    at.unlink()
                    if name:
                        remove_tree(real)

    def test_what_lies_behind_it_is_not_looked_at(self) -> None:
        from gungye_wiki.adapters.vcs import git_env

        (self.mine / ".git" / "refs" / "deep").mkdir()
        lead(self.user / ".git" / "extra", self.mine / ".git" / "refs")
        looked, real = [], os.scandir

        def scandir(folder: Path) -> object:
            looked.append(Path(folder))
            return real(folder)

        with mock.patch.object(git_env.os, "scandir", scandir):
            found = git_env._links_out((self.user / ".git").resolve())
        self.assertEqual(found, [(self.user / ".git" / "extra", self.mine / ".git" / "refs")])
        self.assertIn(self.user / ".git" / "refs", looked)
        self.assertNotIn(self.user / ".git" / "extra", looked)

    def test_a_project_folder_that_was_moved_goes_on_working(self) -> None:
        """The link stands above the source, as with a profile or a project folder on another disk."""
        moved = self.tmp / "another-disk"
        moved.mkdir()
        git(self.tmp, "clone", "-q", f"{HOST}remote.git", str(moved / "project"))
        lead(self.tmp / "projects", moved)
        for folder in (self.tmp / "projects" / "project" / "code", self.tmp / "projects" / "project"):
            self.assertEqual(self.use(folder), "")
        lead(self.tmp / "project", moved / "project")
        self.assertEqual(self.use(self.tmp / "project" / "code"), "")


class TestFolders(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.tmp / "settings"), GUNGYE_WIKI_CACHE_DIR=str(self.tmp / "cache")))
        self.own = self.tmp / "own"
        (self.own / "deep").mkdir(parents=True)
        for name in ("a.md", "a.sql", "deep/b.sql", "deep/B.java"):
            (self.own / name).write_text("-- mine\n", encoding="utf-8")
        self.before = content(self.own)
        self.folder = self.tmp / "folder"
        (self.folder / "plain").mkdir(parents=True)
        (self.folder / "plain" / "c.sql").write_text("-- c\n", encoding="utf-8")
        lead(self.folder / "way", self.own)

    def test_what_is_a_link(self) -> None:
        self.assertTrue(is_link(self.folder / "way"))
        for path in (self.folder, self.folder / "plain" / "c.sql", self.folder / "way" / "a.md", self.folder / "none", self.folder / "plain" / "c.sql" / "x"):
            self.assertFalse(is_link(path), path)
        with os.scandir(self.folder) as entries:
            self.assertEqual({e.name: is_link(e) for e in entries}, {"plain": False, "way": True})
        self.assertEqual([p.relative_to(self.folder).as_posix() for p in all_below(self.folder)], ["plain/c.sql", "plain", "way"])

    def test_a_link_to_nothing(self) -> None:
        shutil.rmtree(self.own)
        self.assertTrue(is_link(self.folder / "way"))

    def test_sources_are_read_without_it(self) -> None:
        said = io.StringIO()
        with redirect_stderr(said):
            listed = NoneVersionControl().list_files(Source("s", "doc", str(self.folder), None))
        self.assertEqual(listed, ["plain/c.sql"])
        self.assertIn("1 link(s)", said.getvalue())
        self.assertIsNone(content_state(self.folder))
        files, gaps = load_sql_files("s", str(self.folder))
        self.assertEqual((list(files), [(g.reason, g.place.file) for g in gaps]), (["plain/c.sql"], [("symlink", "way")]))
        loaded = LocalSourceTree().load("s", str(self.folder), ())
        self.assertIn(("way/", "symlink"), [(u.file, u.reason) for u in loaded.unread])
        self.assertFalse([u for u in loaded.unread if u.file.startswith("way/") and u.file != "way/"])

    def test_a_source_that_leads_into_itself_is_read_once(self) -> None:
        lead(self.folder / "plain" / "again", self.folder)
        with redirect_stderr(io.StringIO()):
            self.assertEqual(NoneVersionControl().list_files(Source("s", "doc", str(self.folder), None)), ["plain/c.sql"])

    def test_a_knowledge_base(self) -> None:
        kb = self.tmp / "kb"
        kb.mkdir()
        (kb / "kb.toml").write_text('pack = "x"\n', encoding="utf-8")
        for name in ("dumps", "snapshots", ".state"):
            with self.subTest(name):
                lead(kb / name, self.own)
                self.assertIsNotNone(kb_link_question(kb, name))
                with self.assertRaisesRegex(ValueError, "is a link"):
                    refuse_link_out(kb, kb / name)
                (kb / name).unlink()
        (kb / ".state").mkdir()
        lead(kb / ".state" / "dumps-journal", self.own)
        with self.assertRaisesRegex(ValueError, "is a link or holds one"), state_lock(kb):
            pass
        self.assertEqual(content(self.own), self.before)

    def test_knowledge_bases_beside_it(self) -> None:
        with mock.patch.object(seen_kbs, "_who", lambda folder: "somebody"):
            lead(self.folder / "kb", self.own)
            self.assertEqual(seen_kbs._kbs_in(self.folder), [self.folder])
            self.assertEqual(list(seen_kbs._folders_in(self.folder)), [self.folder / "plain"])

    def test_a_cache_is_emptied_and_what_it_leads_to_stays(self) -> None:
        cache = DesignImageCache(self.tmp / "images")
        cache.root.parent.mkdir()
        self.folder.rename(cache.root)
        self.assertEqual(cache.purge(), 2)
        self.assertFalse(cache.root.exists())
        self.assertEqual(content(self.own), self.before)
        self.folder.mkdir()
        (self.folder / "x").write_text("x", encoding="utf-8")
        lead(cache.root, self.folder)
        self.assertEqual(cache.purge(), 1)
        self.assertTrue(is_link(cache.root), "the user put the cache there")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_a_folder_with_it_is_removed_and_what_it_leads_to_stays(self) -> None:
        shutil.rmtree(self.folder)
        self.assertFalse(self.folder.exists())
        self.assertEqual(content(self.own), self.before)

    def test_a_wiki_is_neither_moved_nor_divided_into_one(self) -> None:
        from scripts import move_wiki, split

        old = self.tmp / "old"
        (old / "dumps").mkdir(parents=True)
        (old / "kb.toml").write_text("", encoding="utf-8")
        there, link = self.tmp / "there", self.tmp / "a-link"
        there.mkdir()
        lead(link, there)
        for refuses in (lambda: move_wiki._check_folders(old, str(link)), lambda: split._folder_for(str(link), old)):
            with self.assertRaisesRegex(ValueError, "is a link; name the folder itself"):
                refuses()
        lead(old / "beside", there)
        with self.assertRaisesRegex(ValueError, "beside is a link; move it out"):
            move_wiki._refuse_what_a_copy_changes(old)

    def test_a_passing_folder_is_none(self) -> None:
        with mock.patch.object(passing_folder.tempfile, "gettempdir", lambda: str(self.tmp)):
            for name, make in ((f"{passing_folder.PREFIXES[0]}abcdefgh", Path.mkdir), (f"{passing_folder.PREFIXES[0]}hgfedcba", lambda at: lead(at, self.own))):
                make(self.tmp / name)
                self.assertEqual(passing_folder._is_ours(self.tmp / name), not is_link(self.tmp / name), name)

    def test_the_files_of_a_language_server(self) -> None:
        self.assertEqual(sorted(p.relative_to(self.folder).as_posix() for p in installer._entries(self.folder)), ["plain/c.sql", "way"])


if __name__ == "__main__":
    unittest.main()
