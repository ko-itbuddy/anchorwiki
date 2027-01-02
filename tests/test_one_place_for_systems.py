"""Only `gungye_wiki/adapters/system/` asks which system this is, and its rules answer for Windows, macOS and Linux on one computer."""

from __future__ import annotations

import ast
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.installation import _locked, command_runs, no_command_runs
from gungye_wiki.adapters.program import starter
from gungye_wiki.adapters.system.kind import has_mac_keychain
from gungye_wiki.adapters.system.may_open import can_enter
from gungye_wiki.adapters.system.names_here import forbids_names
from gungye_wiki.adapters.system.on_path import entries, is_full, program_file, python_of
from gungye_wiki.adapters.system.processes import own_group

ROOT = Path(__file__).resolve().parents[1]
PLACE = "gungye_wiki/adapters/system/"
# The hooks are copied out as single files that run without the package: each asks for itself, at its top.
HOOKS = (
    "agent-src/hooks/bounds.py",
    "agent-src/hooks/guard.py",
    "agent-src/hooks/plugin_guard.py",
    "agent-src/hooks/session_start.py",
)
_ASKED = {("os", "name"), ("sys", "platform"), ("sys", "getwindowsversion"), ("platform", "system"), ("platform", "uname")}


def asks(tree: ast.AST) -> Iterator[ast.AST]:
    """Every place in this source that asks which system it runs on. The flags of `os.open`, `O_...`, are no question:
    they are added where a system has them."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and (node.value.id, node.attr) in _ASKED:
            yield node
        elif isinstance(node, ast.ImportFrom) and any((node.module, one.name) in _ASKED for one in node.names):
            yield node
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and len(node.args) > 1:
            module, name = node.args[0], node.args[1]
            if isinstance(module, ast.Name) and module.id in ("os", "signal") and (
                    node.func.id == "hasattr"
                    or node.func.id == "getattr" and isinstance(name, ast.Constant) and not str(name.value).startswith("O_")):
                yield node


def parsed(where: str) -> ast.Module:
    return ast.parse((ROOT / where).read_text(encoding="utf-8"))


class OnlyOnePlaceAsksTest(unittest.TestCase):
    def test_every_way_of_asking_is_found(self) -> None:
        source = ("import os, sys, platform, signal\nfrom sys import platform as here\n"
                  "os.name\nsys.platform\nplatform.system()\nhasattr(os, 'getuid')\nhasattr(signal, 'setitimer')\n"
                  "getattr(os, 'getuid', None)\n"
                  "getattr(os, 'O_BINARY', 0)\nplatform.python_version()\nos.path.sep\n")
        self.assertEqual(sorted(node.lineno for node in asks(ast.parse(source))), [2, 3, 4, 5, 6, 7, 8])

    def test_no_other_file_asks(self) -> None:
        found = [f"{where}:{node.lineno}" for top in ("gungye_wiki", "scripts", "agent-src") for path in sorted((ROOT / top).rglob("*.py"))
                 if not (where := path.relative_to(ROOT).as_posix()).startswith(PLACE) and where not in HOOKS
                 for node in asks(parsed(where))]
        self.assertEqual(found, [], f"ask in {PLACE}, by the name of what is needed")

    def test_a_hook_asks_only_at_its_top(self) -> None:
        for where in HOOKS:
            tree = parsed(where)
            top = {node.lineno for line in tree.body if isinstance(line, ast.Assign) for node in asks(line)}
            with self.subTest(where):
                self.assertTrue(top, "it asks nothing any more: take it out of HOOKS")
                self.assertEqual([node.lineno for node in asks(tree) if node.lineno not in top], [])


class LockOfTheInstallationTest(unittest.TestCase):
    def test_commands_run_side_by_side_and_an_update_waits_for_all_of_them(self) -> None:
        """The same on every system: a lock that only one can hold would let each command wait for the one before."""
        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder)
            with command_runs(home):
                with _locked(home / "commands.lock", shared=True, wait=0) as second:
                    self.assertTrue(second)
                with no_command_runs(home, 0) as alone:
                    self.assertFalse(alone)
            with no_command_runs(home, 0) as alone:
                self.assertTrue(alone)


class RulesForEverySystemTest(unittest.TestCase):
    """`windows=False` is the answer of macOS and of Linux."""

    def test_windows_is_not_believed_about_entering_a_folder(self) -> None:
        self.assertFalse(can_enter(ROOT, windows=True))
        self.assertTrue(can_enter(ROOT, windows=False))

    def test_the_full_folders_of_a_path(self) -> None:
        for windows, path, full in (
            (True, r'C:\tools;"C:\Program Files\x";\\server\share\bin;.;;\tools;C:tools',
             [r"C:\tools", r"C:\Program Files\x", r"\\server\share\bin"]),
            (False, '/usr/bin:.::bin:/opt/x:C', ["/usr/bin", "/opt/x"]),
        ):
            with self.subTest(windows=windows):
                self.assertEqual([folder for folder in entries(path, windows) if is_full(folder, windows)], full)

    def test_programs_and_how_gye_is_started(self) -> None:
        for windows, root, git, python, line in (
            (True, PureWindowsPath(r"C:\gungye-wiki"), "git.exe", "Scripts/python.exe", "powershell -NoProfile -ExecutionPolicy Bypass -File C:/gungye-wiki/scripts/gye.ps1"),
            (False, PurePosixPath("/opt/gungye-wiki"), "git", "bin/python", "sh /opt/gungye-wiki/scripts/gye"),
        ):
            with self.subTest(windows=windows):
                self.assertEqual(program_file("git", windows), git)
                self.assertEqual(python_of(root, windows), root / python)  # type: ignore[arg-type]
                self.assertEqual(starter(root, windows), line)

    def test_what_only_windows_is_given(self) -> None:
        self.assertEqual(list(own_group(True)), ["creationflags"])
        self.assertEqual(own_group(False), {"start_new_session": True})
        self.assertEqual([forbids_names(True), forbids_names(False)], [True, False])

    def test_only_macos_has_its_keychain(self) -> None:
        for system, has in (("win32", False), ("darwin", True), ("linux", False)):
            with self.subTest(system), mock.patch.object(sys, "platform", system):
                self.assertEqual(has_mac_keychain(), has)


if __name__ == "__main__":
    unittest.main()
