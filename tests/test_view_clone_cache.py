"""A source that is absent in a clone still permits a checked view to be saved."""

import os
import shutil
from unittest import mock

from gungye_wiki.adapters.vcs.worktree_snapshot import GitWorktreeSnapshotter
from gungye_wiki.application import view_uc
from tests.in_program import OWN_PROCESS
from tests.test_fresh_read import GitKBCase, git


class ViewCloneCacheTest(GitKBCase):
    def test_second_question_restores_view_until_source_reappears(self) -> None:
        self.register()
        cfg = self.kb / "kb.toml"
        cfg.write_text(cfg.read_text(encoding="utf-8").replace('cache = "null"', 'cache = "sqlite-cache"'), encoding="utf-8")
        # the second question is watched from here: no command may start a process of its own
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache"), OWN_PROCESS: "0"}))
        away = self.tmp / "away"
        self.user.rename(away)
        arguments = ("answer", "apply_refund", "--offline")

        first = self.cli(*arguments)
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        self.assertIn("원본을 확인하지 못했습니다", first.stdout)
        with mock.patch.object(view_uc, "build_view", wraps=view_uc.build_view) as inspect:
            second = self.cli(*arguments)
            self.assertEqual(second.returncode, 0, second.stdout + second.stderr)
            self.assertIn("원본을 확인하지 못했습니다", second.stdout)
            self.assertEqual(inspect.call_count, 0)
            away.rename(self.user)
            third = self.cli(*arguments)
            self.assertEqual(third.returncode, 0, third.stdout + third.stderr)
            self.assertNotIn("원본을 확인하지 못했습니다", third.stdout)
            inspect.assert_called_once()

    def test_build_offline_restores_missing_text_without_ls_remote(self) -> None:
        self.register()
        elsewhere = self.tmp / "elsewhere"
        shutil.copytree(self.kb / "dumps", elsewhere / "dumps")
        shutil.copy(self.kb / "kb.toml", elsewhere)
        self.kb = elsewhere
        git(self.user, "remote", "set-url", "origin", str(self.tmp / "no-remote.git"))
        git_call = GitWorktreeSnapshotter._git

        def local_git(snapshotter, repo, *args, **kwargs):
            self.assertNotIn("ls-remote", args)
            return git_call(snapshotter, repo, *args, **kwargs)

        with mock.patch.object(GitWorktreeSnapshotter, "_git", local_git):
            result = self.cli("build", "--offline")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("ok build", result.stdout)
