"""The Apple wrapper is skipped only for a verified developer executable."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: F401 - isolated test settings
from gungye_wiki.adapters.system.on_path import real_git
from gungye_wiki.adapters.vcs import git_env

_WRAPPER = "/usr/bin/git"
_DEVELOPER = "/Library/Developer/CommandLineTools/usr/bin/git"
_XCODE = "/Applications/Xcode-beta.app/Contents/Developer/usr/bin/git"


def _trusted_entry(path: Path) -> SimpleNamespace:
    kind = stat.S_IFREG if path.name == "git" else stat.S_IFDIR
    if path == Path("/Applications"):
        return SimpleNamespace(st_mode=kind | 0o775, st_uid=0, st_gid=80)
    return SimpleNamespace(st_mode=kind | 0o755, st_uid=0, st_gid=0)


class MacGitTest(unittest.TestCase):
    def test_git_uses_the_apple_selected_binary_and_caches_selection(self) -> None:
        self.addCleanup(git_env._selected_developer_tool.cache_clear)
        self.enterContext(mock.patch("gungye_wiki.adapters.system.on_path.windows_or_here", return_value=False))
        git_env._selected_developer_tool.cache_clear()
        with (
            mock.patch.object(git_env, "on_path", side_effect=lambda name: _WRAPPER if name == "git" else name),
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry),
            mock.patch("os.access", return_value=True),
            mock.patch.object(git_env.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, _DEVELOPER + "\n", "")) as run,
        ):
            for _ in range(2):
                argv = git_env._command(["status"])
                self.assertEqual(argv[0], _DEVELOPER)
                self.assertIn("core.fsmonitor=false", argv)
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ["/usr/bin/xcrun", "--find", "git"])
        git_env._selected_developer_tool.cache_clear()
        with (
            mock.patch.object(git_env, "on_path", side_effect=lambda name: _WRAPPER if name == "git" else None),
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch.object(git_env.subprocess, "run") as run,
        ):
            self.assertEqual(git_env._command(["status"])[0], _WRAPPER)
            run.assert_not_called()

    def test_other_paths_and_platforms_do_not_consult_the_selector(self) -> None:
        selected = mock.Mock()
        with mock.patch("os.uname", return_value=SimpleNamespace(sysname="Linux"), create=True):
            self.assertEqual(real_git(_WRAPPER, selected), _WRAPPER)
        with mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True):
            self.assertEqual(real_git("/opt/homebrew/bin/git", selected), "/opt/homebrew/bin/git")
        selected.assert_not_called()

    def test_trusted_developer_installations_check_every_ancestor_from_root(self) -> None:
        for found in (_DEVELOPER, _XCODE):
            with (
                self.subTest(found=found),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry) as lstat,
                mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", return_value=None),
                mock.patch("os.access", return_value=True) as access,
            ):
                candidate = Path(found)
                self.assertEqual(real_git(_WRAPPER, lambda _: found), found)
                self.assertEqual(lstat.call_args_list, [mock.call(p) for p in (*reversed(candidate.parents), candidate)])
                access.assert_called_once_with(found, os.X_OK)

    def test_applications_requires_admin_group_and_no_allow_acl(self) -> None:
        deny_only = "!#acl 1\ngroup:ABCDEFAB-CDEF-ABCD-EFAB-CDEF0000000C:everyone:12:deny:delete\n"
        allow_write = "!#acl 1\nuser:ABCDEFAB-CDEF-ABCD-EFAB-0000000001F5:staff:201:allow:add_subdirectory\n"
        for target_path, mode, gid in (
            (Path("/Applications"), stat.S_IFDIR | 0o775, 20),
            (Path("/Applications"), stat.S_IFDIR | 0o777, 80),
            (Path("/Applications/Xcode-beta.app"), stat.S_IFDIR | 0o775, 80),
        ):
            def lstat(path: Path) -> SimpleNamespace:
                return SimpleNamespace(st_mode=mode, st_uid=0, st_gid=gid) if path == target_path else _trusted_entry(path)

            with (
                self.subTest(target=str(target_path), mode=oct(mode), gid=gid),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", autospec=True, side_effect=lstat),
                mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", return_value=None),
                mock.patch("os.access", return_value=True) as access,
            ):
                self.assertEqual(real_git(_WRAPPER, lambda _: _XCODE), _WRAPPER)
                access.assert_not_called()
        with (
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", autospec=True, side_effect=lambda p: (
                SimpleNamespace(st_mode=stat.S_IFDIR | 0o755, st_uid=0, st_gid=0) if p == Path("/Applications") else _trusted_entry(p)
            )),
            mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", return_value=None),
            mock.patch("os.access", return_value=True),
        ):
            self.assertEqual(real_git(_WRAPPER, lambda _: _XCODE), _XCODE)
        with (
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry),
            mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", side_effect=OSError(errno.EACCES, "Permission denied")),
            mock.patch("os.access", return_value=True) as access,
        ):
            self.assertEqual(real_git(_WRAPPER, lambda _: _XCODE), _WRAPPER)
            access.assert_not_called()
        with (
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry),
            mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", return_value=deny_only),
            mock.patch("os.access", return_value=True),
        ):
            self.assertEqual(real_git(_WRAPPER, lambda _: _XCODE), _XCODE)
        with (
            mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
            mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry),
            mock.patch("gungye_wiki.adapters.system.on_path._extended_acl_text", return_value=allow_write),
            mock.patch("os.access", return_value=True) as access,
        ):
            self.assertEqual(real_git(_WRAPPER, lambda _: _XCODE), _WRAPPER)
            access.assert_not_called()

    def test_unsafe_ancestor_falls_back_to_the_wrapper(self) -> None:
        for mode, uid in ((stat.S_IFLNK | 0o755, 0), (stat.S_IFDIR | 0o775, 0), (stat.S_IFDIR | 0o757, 0), (stat.S_IFDIR | 0o755, 501)):
            def lstat(path: Path) -> SimpleNamespace:
                return SimpleNamespace(st_mode=mode, st_uid=uid) if path == Path("/Library/Developer") else _trusted_entry(path)

            with (
                self.subTest(mode=mode, uid=uid),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", autospec=True, side_effect=lstat),
                mock.patch("os.access", return_value=True) as access,
            ):
                self.assertEqual(real_git(_WRAPPER, lambda _: _DEVELOPER), _WRAPPER)
                access.assert_not_called()

    def test_other_installations_and_parent_segments_are_refused_before_checking_files(self) -> None:
        for found in ("/opt/Xcode.app/Contents/Developer/usr/bin/git", "/Library/Developer/CommandLineTools-Alt/usr/bin/git",
                      "/Applications/Xcode.app/Contents/usr/bin/git", "/Applications/Xcode.app/Contents/Developer/../usr/bin/git"):
            with (
                self.subTest(found=found),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", autospec=True, side_effect=_trusted_entry) as lstat,
                mock.patch("os.access", return_value=True),
            ):
                self.assertEqual(real_git(_WRAPPER, lambda _: found), _WRAPPER)
                lstat.assert_not_called()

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
            def lstat(path: Path) -> SimpleNamespace:
                if path.name != "git":
                    return _trusted_entry(path)
                if info is None:
                    raise FileNotFoundError(path)
                return info

            with (
                self.subTest(found=found, info=info, executable=executable),
                mock.patch("os.uname", return_value=SimpleNamespace(sysname="Darwin"), create=True),
                mock.patch("pathlib.Path.lstat", autospec=True, side_effect=lstat),
                mock.patch("os.access", return_value=executable),
            ):
                self.assertEqual(real_git(_WRAPPER, lambda _: found), _WRAPPER)
