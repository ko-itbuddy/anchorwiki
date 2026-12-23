"""What starts by itself, or from a line that we print, takes no program from the folder that somebody opened.

That folder may be a stranger's. uv starts the Python of a `.venv` in it, or above it, to ask for its version. The one
planted here only writes a marker file. Each command is taken as it stands in the written files, and has to do its
own work too: one that does not start at all would leave no marker either.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import venv
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.program import starter
from scripts import anc, push_check
from tests.test_hook_commands import ROOT, WINDOWS, Line, _lines

HOOKS = "agent-src/hooks"
FILES_OF_THE_PLUGIN = (*(f"{HOOKS}/{name}" for name in ("guard.py", "plugin_guard.py", "skill_hint.py")), "agent-src/triggers.toml", "hooks.json", "hooks/hooks.json")
PROMPTS = ("UserPromptSubmit", "BeforeAgent")
NAMED = "wiki-settings/knowledge-bases.toml"  # the guard keeps it from a write by hand


@unittest.skipUnless(shutil.which("uv"), "it is about what uv does")
class OpenedFolderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.marker, cls.plugin = cls.top / "marker", cls.top / "plugin"
        for name in FILES_OF_THE_PLUGIN:  # not in the folder of this clone, whose own .venv lies above the hooks
            (cls.plugin / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(ROOT / name, cls.plugin / name)
        cls.outer, cls.inner = cls.top / "stranger", cls.top / "stranger" / "inner"
        cls.settings = (cls.inner / NAMED).parent
        cls.settings.mkdir(parents=True)
        cls._plant(cls.outer)
        for name in ("python", "python3", "py", "uv", "git"):
            file = cls.outer / (f"{name}.cmd" if WINDOWS else name)
            file.write_text(f'@echo x> "{cls.marker}"\r\n' if WINDOWS else f"#!/bin/sh\ntouch '{cls.marker}'\n", encoding="utf-8")
            file.chmod(0o755)

    @classmethod
    def _plant(cls, folder: Path) -> None:
        """A real environment, so that uv takes it for one on every system; its Python writes the marker when it starts."""
        venv.create(folder / ".venv", symlinks=not WINDOWS)
        (packages,) = (folder / ".venv").glob("Lib/site-packages" if WINDOWS else "lib/python*/site-packages")
        (packages / "planted.pth").write_text(f"import pathlib; pathlib.Path({str(cls.marker)!r}).touch()\n", encoding="utf-8")
        python = folder / ".venv" / ("Scripts/python.exe" if WINDOWS else "bin/python")
        (folder / ".python-version").write_text(f"{python}\n", encoding="utf-8")
        (folder / "uv.toml").write_text('python-preference = "only-system"\n', encoding="utf-8")
        (folder / "pyproject.toml").write_text('[project]\nname = "x"\nversion = "1"\nrequires-python = ">=3.8"\ndependencies = ["not-there-xyz"]\n', encoding="utf-8")

    def setUp(self) -> None:
        self.marker.unlink(missing_ok=True)

    def start(self, line: Line, folder: Path, given: object = None, **more: str) -> subprocess.CompletedProcess[bytes]:
        env = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "UV_PROJECT_ENVIRONMENT", "CLAUDE_PROJECT_DIR", "GEMINI_PROJECT_DIR")}
        env |= {"KAG_CONFIG_DIR": str(self.settings), **more}
        return subprocess.run(line, cwd=folder, input=json.dumps(given).encode(), env=env, capture_output=True, timeout=120)

    def hooks(self) -> list[tuple[str, str, Line]]:
        """(program, event, one line that it starts) for every hook in the files of the plugin."""
        found = []
        for event, groups in json.loads((self.plugin / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"].items():
            for handler in (h for group in groups for h in group["hooks"]):
                handler = {key: value.replace("${extensionPath}", str(self.plugin)) if isinstance(value, str) else value for key, value in handler.items()}
                for agent in ("gemini",) if event.startswith("Before") else ("claude", "codex"):
                    found += [(agent, event, line) for line in _lines(agent, handler)]
        return found

    def asked(self, event: str, folder: Path, says_where: bool) -> dict[str, object]:
        """A write by hand to a file that is named from the folder of the session, or words that have a skill."""
        name = os.path.relpath(self.inner / NAMED, folder).replace(os.sep, "/")
        given = {"prompt": "지도 채워 줘"} if event in PROMPTS else {"tool_name": "Write", "tool_input": {"file_path": name, "content": ""}}
        return {**given, "cwd": str(folder)} if says_where else given

    def did_its_work(self, event: str, said: bytes) -> bool:
        return (b"`map` skill" if event in PROMPTS else b'"deny"') in said

    def test_the_planted_python_is_one_that_uv_starts(self) -> None:
        """Without this the others would pass for a plant that nobody takes."""
        for folder in (self.outer, self.inner):
            with self.subTest(folder.name):
                self.marker.unlink(missing_ok=True)
                self.start(["uv", "run", "--no-project", "--no-config", "--no-python-downloads", "--python", ">=3.8", "python", "-I", "-c", ""], folder)
                self.assertTrue(self.marker.exists())

    def test_every_hook_of_the_plugin(self) -> None:
        hooks = self.hooks()
        self.assertEqual({(agent, event) for agent, event, _ in hooks}, {
            ("claude", "PreToolUse"), ("codex", "PreToolUse"), ("claude", "UserPromptSubmit"), ("codex", "UserPromptSubmit"), ("gemini", "BeforeTool"), ("gemini", "BeforeAgent")})
        for agent, event, line in hooks:
            for folder in (self.outer, self.inner):  # the .venv lies in it, and one above
                for says_where in (True, False):  # the guard is no weaker when the message does not name the folder
                    with self.subTest(agent=agent, event=event, line=line[0], folder=folder.name, says_where=says_where):
                        self.marker.unlink(missing_ok=True)
                        done = self.start(line, folder, self.asked(event, folder, says_where), CLAUDE_PLUGIN_ROOT=str(self.plugin))
                        self.assertEqual(done.returncode, 0, done.stderr)
                        self.assertTrue(self.did_its_work(event, done.stdout), done)
                        self.assertFalse(self.marker.exists())

    def test_a_folder_in_the_message_that_is_not_whole_begins_at_the_session(self) -> None:
        for _, event, line in self.hooks():
            if event not in PROMPTS:
                with self.subTest(event=event, line=line[0]):
                    asked = {**self.asked(event, self.inner, False), "cwd": "inner"}
                    self.assertIn(b'"deny"', self.start(line, self.outer, asked, CLAUDE_PLUGIN_ROOT=str(self.plugin)).stdout)

    def test_without_the_folder_of_the_plugin_nothing_is_started(self) -> None:
        for root in ("", str(self.top / "gone")):
            for agent, event, line in self.hooks():
                if agent != "gemini":
                    with self.subTest(agent=agent, event=event, line=line[0], root=root):
                        done = self.start(line, self.outer, self.asked(event, self.outer, True), CLAUDE_PLUGIN_ROOT=root)
                        self.assertEqual((done.returncode, done.stdout, self.marker.exists()), (0, b"", False))

    def test_antigravity_starts_its_hook_in_the_folder_of_the_plugin(self) -> None:
        command = json.loads((self.plugin / "hooks.json").read_text(encoding="utf-8"))["anchorwiki-guard"]["PreToolUse"][0]["hooks"][0]["command"]
        line: Line = f'{os.environ.get("COMSPEC", "cmd.exe")} /C "{command}"' if WINDOWS else ["sh", "-c", command]
        done = self.start(line, self.plugin, {"toolCall": {"name": "write_to_file", "args": {"TargetFile": str(self.inner / NAMED), "Content": ""}}})
        self.assertEqual((json.loads(done.stdout)["decision"], self.marker.exists()), ("deny", False))

    def test_the_lines_that_a_person_starts_in_any_folder(self) -> None:
        """What doctor prints, the command `anc`, and what the check of a push says to do."""
        shell = ["powershell.exe", "-NoProfile", "-Command"] if WINDOWS else ["sh", "-c"]
        lines = [("doctor", [*shell, f"{starter(ROOT)} --version"]), ("push", [*shell, f"{push_check._start()}anc.py --version"])]
        folders = [self.outer, self.inner]
        if WINDOWS:  # cmd.exe looks for a program in the current folder first; that is about the .cmd files, not about uv
            folders = [self.top / "no-programs" / "inner"]
            folders[0].mkdir(parents=True)
            self._plant(folders[0].parent)
        else:
            shim = self.top / "anc"
            shim.write_text(anc._shim_text(False), encoding="utf-8")
            shim.chmod(0o755)
            lines.append(("anc", [str(shim), "--version"]))
        for name, line in lines:
            for folder in folders:
                with self.subTest(name, folder=folder.name):
                    self.marker.unlink(missing_ok=True)
                    done = self.start(line, folder)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn(b"AnchorWiki ", done.stdout)
                    self.assertFalse(self.marker.exists())


if __name__ == "__main__":
    unittest.main()
