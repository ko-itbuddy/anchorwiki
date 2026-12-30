"""The Apple wrapper is skipped only for a verified developer executable."""

from __future__ import annotations

import stat
import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: F401 - isolated test settings
from kagkit.adapters.system.on_path import real_git
from kagkit.adapters.vcs import git_env

_WRAPPER = "/usr/bin/git"
_DEVELOPER = "/Library/Developer/CommandLineTools/usr/bin/git"


class MacGitTest(unittest.TestCase):
    def test_git_uses_the_apple_selected_binary_and_caches_selection(self) -> None:
        self.addCleanup(git_env._selected_developer_tool.cache_clear)
        git_env._selected_developer_tool.cache_clear()
        with (
            mock.patch.object(git_env, "on_path", return_value=_WRAPPER),
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", return_value=SimpleNamespace(st_mode=stat.S_IFREG | 0o755, st_uid=0)),
            mock.patch("os.access", return_value=True),
            mock.patch.object(git_env.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, _DEVELOPER + "\n", "")) as run,
        ):
            for _ in range(2):
                argv = git_env._command(["status"])
                self.assertEqual(argv[0], _DEVELOPER)
                self.assertIn("core.fsmonitor=false", argv)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["/usr/bin/xcrun", "--find", "git"])

    def test_other_paths_and_platforms_do_not_consult_the_selector(self) -> None:
        selected = mock.Mock()
        with mock.patch("os.uname", return_value=SimpleNamespace(sysname="Linux"), create=True):
            self.assertEqual(real_git(_WRAPPER, selected), _WRAPPER)
        with mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True):
            self.assertEqual(real_git("/opt/homebrew/bin/git", selected), "/opt/homebrew/bin/git")
        selected.assert_not_called()

    def test_unavailable_or_unsafe_binary_falls_back_to_the_wrapper(self) -> None:
        mode = stat.S_IFREG | 0o755
        for found, info, executable in (
            ("", None, False),
            (_DEVELOPER, None, False),
            (_DEVELOPER, SimpleNamespace(st_mode=mode, st_uid=0), False),
            (_DEVELOPER, SimpleNamespace(st_mode=stat.S_IFLNK | 0o755, st_uid=0), True),
            (_DEVELOPER, SimpleNamespace(st_mode=mode, st_uid=501), True),
            (_DEVELOPER, SimpleNamespace(st_mode=mode | 0o022, st_uid=0), True),
        ):
            with (
                self.subTest(found=found, info=info, executable=executable),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", return_value=info, side_effect=FileNotFoundError if info is None else None),
                mock.patch("os.access", return_value=executable),
            ):
                self.assertEqual(real_git(_WRAPPER, lambda _: found), _WRAPPER)
