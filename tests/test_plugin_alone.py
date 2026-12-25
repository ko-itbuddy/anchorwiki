"""The plugin alone, without a clone, in each of the four AI tools: a wiki is made and asked with the commands of the
skills, the guard judges the event of that tool, and a plugin that is removed and installed again leaves the wiki as it was.

None of the tools is started: what they send to a hook stands in their documentation, and where they put a plugin is
the folder that each of them names after an installation. All folders, files and questions here are invented.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "agent-src" / "hooks")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import plugin_guard  # noqa: E402
import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters import parser_packages  # noqa: E402
from scripts import _python  # noqa: E402

# Where each tool puts the plugin, below the home folder.
PLACES = {
    "claude": ".claude/plugins/cache/anchorwiki-marketplace/anchorwiki/1.0.0",
    "codex": ".codex/plugins/cache/anchorwiki-marketplace/anchorwiki/1.0.0",
    "agy": ".gemini/config/plugins/anchorwiki",
    "gemini": ".gemini/extensions/anchorwiki",
}
SHIPPED = ("skills", "scripts", "kagkit", "packs", "agent-src", "kag.yaml", "pyproject.toml", "uv.lock", "lsp-servers.toml")
# (skill, its command as written there, what stands for each name in it)
MAKE = (
    ("add-source", "anc init --pack <pack> --name <name> --visibility private --kb <dir>"),
    ("add-source", "anc peers add <dir>"),
    ("add-source", "anc add_source '<name>' '<location>' --kind <kind> [--branch main] --kb <dir>"),
    ("add-source", "anc update --kb <dir>"),
)
ASK = ("ask", "anc answer --kb <dir> --max-bytes 3800 '<question>'")


def event(tool: str, kind: str, what: str, cwd: str) -> dict[str, Any]:
    """What `tool` hands to its hook before it edits, writes or reads the file `what`, or runs the command `what`."""
    old_new = {"old_string": "a", "new_string": "b"}
    if tool == "agy":
        name, args = {
            "edit": ("edit_file", {"Path": what, "Target": "a", "Replacement": "b"}),
            "write": ("write_file", {"Path": what, "Content": "x", "Overwrite": True}),
            "read": ("read_file", {"Path": what}),
            "shell": ("run_command", {"CommandLine": what, "WaitMsBeforeAsync": 5000}),
        }[kind]
        return {"toolCall": {"id": "t", "name": name, "args": args}, "stepIdx": 19, "hookEventName": "PreToolUse", "cwd": cwd, "conversationId": "c", "workspacePaths": [cwd]}
    shared: dict[str, Any] = {"session_id": "s", "transcript_path": "", "cwd": cwd, "hook_event_name": "PreToolUse", "tool_use_id": "t"}
    if tool == "gemini":
        shared = {"session_id": "s", "transcript_path": "", "cwd": cwd, "hook_event_name": "BeforeTool", "timestamp": "2026-12-25T00:00:00Z"}
        name, args = {
            "edit": ("replace", {"file_path": what, "instruction": "i", **old_new}),
            "write": ("write_file", {"file_path": what, "content": "x"}),
            "read": ("read_file", {"file_path": what}),
            "shell": ("run_shell_command", {"command": what}),
        }[kind]
    elif tool == "codex":  # files are changed by a patch and read in the shell
        name, args = {
            "edit": ("apply_patch", {"command": f"*** Begin Patch\n*** Update File: {what}\n@@\n-a\n+b\n*** End Patch"}),
            "write": ("apply_patch", {"command": f"*** Begin Patch\n*** Add File: {what}\n+x\n*** End Patch"}),
            "read": ("Bash", {"command": f"cat '{what}'"}),
            "shell": ("Bash", {"command": what}),
        }[kind]
    else:
        name, args = {
            "edit": ("Edit", {"file_path": what, **old_new}),
            "write": ("Write", {"file_path": what, "content": "x"}),
            "read": ("Read", {"file_path": what}),
            "shell": ("Bash", {"command": what}),
        }[kind]
    return {**shared, "tool_name": name, "tool_input": args}


def cases(kb: Path, sql: Path, elsewhere: Path, plugin: Path) -> list[tuple[str, str, Path, bool]]:
    """(kind of call, file or command, working folder, whether it is refused)"""
    project, document, anc = kb.parent, kb.parent / "returns.md", f'sh "{plugin.as_posix()}/skills/ask/../../scripts/anc"'
    files, store = sql.as_posix(), (kb / "kb.db").as_posix()
    return [
        ("edit", files, elsewhere, True),
        ("write", (sql.parent / "new.sql").as_posix(), elsewhere, True),
        ("edit", sql.relative_to(project).as_posix(), project, True),
        ("edit", Path(os.path.relpath(sql, elsewhere)).as_posix(), elsewhere, True),
        ("edit", sql.name, sql.parent, True),
        ("shell", f"rm '{files}'", elsewhere, True),
        ("shell", f"cd '{project.as_posix()}' && echo x >> '{sql.relative_to(project).as_posix()}'", elsewhere, True),
        ("shell", f"rm '{sql.name}'", sql.parent, True),
        ("shell", f"echo x > '{store}'", elsewhere, True),
        ("shell", f"{anc} trust --kb '{kb.as_posix()}'", elsewhere, True),
        ("read", files, elsewhere, False),
        ("read", document.as_posix(), elsewhere, False),
        ("edit", document.as_posix(), elsewhere, False),
        ("shell", "ls -la", elsewhere, False),
        ("shell", f"{anc} init --pack code-repo --name shop --visibility private --kb '{kb.as_posix()}'", elsewhere, False),
        ("shell", f"{anc} peers add '{kb.as_posix()}'", elsewhere, False),
        ("shell", f"{anc} add_source 'shop' '..' --kind code --branch main --kb '{kb.as_posix()}'", elsewhere, False),
        ("shell", f"{anc} update --kb '{kb.as_posix()}'", sql.parent, False),
        ("shell", f"{anc} answer --kb '{kb.as_posix()}' --max-bytes 3800 'how many days?'", elsewhere, False),
        ("shell", f"{anc} install parsers --yes", elsewhere, False),
    ]


def refused(tool: str, said: str) -> bool:
    """Reads the answer as `tool` does. Anything that is neither its yes nor its no is an error."""
    if tool in ("agy", "gemini"):
        return {"allow": False, "deny": True}[json.loads(said)["decision"]]
    return bool(said) and {"deny": True}[json.loads(said)["hookSpecificOutput"]["permissionDecision"]]


class _Home(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True))).resolve() / "a home"
        self.elsewhere, self.project = self.top / "empty folder", self.top / "shop code"
        for folder in (self.elsewhere, self.project, self.top / "settings", self.top / "cache"):
            folder.mkdir(parents=True)
        (self.project / "returns.md").write_text("# Returns\n\nA parcel may be sent back within 14 days.\n", encoding="utf-8", newline="\n")
        self.kb = self.project / "kb"


class EventsTest(_Home):
    def test_each_event_is_judged_alike_in_every_folder(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.top / "settings"), "HOME": str(self.top), "USERPROFILE": str(self.top)}))
        sql = self.kb / "dumps" / "node" / "0a.sql"
        sql.parent.mkdir(parents=True)
        for file, text in ((sql, "x\n"), (self.kb / "kb.db", "x\n"), (self.kb / "kb.toml", 'pack = "packs/code-repo"\ncodec = "sqldump-5"\n')):
            file.write_text(text, encoding="utf-8")
        for tool, place in PLACES.items():
            plugin = self.top / place
            for folder in ("skills/ask", "scripts", "kagkit"):
                (plugin / folder).mkdir(parents=True)
            (plugin / "kagkit" / "__init__.py").touch()  # by this the guard knows its own program
            for kind, what, cwd, no in cases(self.kb, sql, self.elsewhere, plugin):
                # Antigravity starts its hook in the folder of the plugin, so only the event says where the session is.
                started_in = plugin if tool == "agy" else cwd
                with self.subTest(tool=tool, kind=kind, what=what, cwd=cwd.name):
                    why = plugin_guard.decide(json.dumps(event(tool, kind, what, str(cwd))), str(started_in))
                    self.assertEqual(refused(tool, plugin_guard.answer(tool, why)), no, why)


class FirstUseTest(unittest.TestCase):
    """A computer with the plugin and without the packages: the message has to name a command that ends this."""

    def test_the_skills_tell_these_commands(self) -> None:
        for skill, written in (*MAKE, ASK):
            self.assertIn(written, (ROOT / "skills" / skill / "SKILL.md").read_text(encoding="utf-8"))

    def said(self, kind: str) -> str:
        with tempfile.TemporaryDirectory() as cache, mock.patch.dict(os.environ, {"KAG_CACHE_DIR": cache}), \
                mock.patch.object(_python, "find_spec", return_value=None), mock.patch.object(parser_packages, "kind_of", return_value=kind):
            return _python.packages_missing()

    def test_a_plugin_names_its_own_program(self) -> None:
        said = self.said("plugin")
        self.assertIn(f"{parser_packages.starter(ROOT)} install parsers --yes", said)
        self.assertIn("ask the user first", said)
        self.assertNotIn("uv run", said, "the skills make `anc NAME` of it, which ends with this message again")

    def test_a_clone_starts_it_with_uv(self) -> None:
        self.assertIn("uv run scripts/", self.said("clone"))


class InstalledTest(_Home):
    """The files as they are shipped, at the place of each tool. Takes about ten seconds a tool."""

    def install(self, tool: str) -> Path:
        plugin = self.top / PLACES[tool]
        for name in SHIPPED:
            source = ROOT / name
            if source.is_dir():
                shutil.copytree(source, plugin / name, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                plugin.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, plugin / name)
        return plugin

    def environment(self, tool: str, plugin: Path) -> dict[str, str]:
        kept = {name: value for name, value in os.environ.items() if not name.startswith(("KAG_", "GIT_", "CLAUDE_"))}
        env = {**kept, "HOME": str(self.top), "USERPROFILE": str(self.top), "KAG_CONFIG_DIR": str(self.top / f"settings {tool}"), "KAG_CACHE_DIR": str(self.top / f"cache {tool}"), "PYTHONUTF8": "1"}
        if os.name != "nt":  # the Python of the tests has the packages; it stands for the ones that `install parsers` fetches
            start = f'#!/bin/sh\nexec {shlex.quote(sys.executable)} "$@"\n'
            with mock.patch.dict(os.environ, env):
                packages = parser_packages.environment(plugin)
            assert packages is not None, "a plugin is no clone"
            for file in (self.top / "bin" / "python3", packages / "bin" / "python"):
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_text(start, encoding="utf-8")
                file.chmod(0o755)
            (packages / "complete").write_text("", encoding="utf-8")
            env["PATH"] = os.pathsep.join((str(self.top / "bin"), str(Path(shutil.which("git") or "git").parent), "/usr/bin", "/bin"))
        return env

    def follow(self, plugin: Path, env: dict[str, str], skill: str, written: str, **given: str) -> str:
        """Runs one command of a skill in an empty folder, in the form that the skill gives it."""
        folder = plugin / "skills" / skill
        words = [word.strip("[]") for word in shlex.split(written)]
        words = [given[word[1:-1]] if word.startswith("<") else word for word in words]
        start = [sys.executable, str(folder / ".." / ".." / "scripts" / f"{words[1]}.py")] if os.name == "nt" else ["sh", f"{folder}/../../scripts/anc", words[1]]
        done = subprocess.run([*start, *words[2:]], cwd=self.elsewhere, env=env, capture_output=True, text=True, encoding="utf-8", timeout=300)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        return done.stdout

    def bytes_of_the_wiki(self) -> dict[str, bytes]:
        return {file.relative_to(self.kb).as_posix(): file.read_bytes() for file in sorted(self.kb.rglob("*")) if file.is_file()}

    def test_make_ask_guard_and_install_again(self) -> None:
        (self.project / "src").mkdir()
        (self.project / "src" / "returns.py").write_text('def can_return(days):\n    """Whether a parcel may still be sent back."""\n    return days <= 14\n', encoding="utf-8", newline="\n")
        for command in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "returns"]):
            subprocess.run(["git", *command], cwd=self.project, check=True, capture_output=True)
        for tool in PLACES:
            with self.subTest(tool=tool):
                self.kb = self.project / f"kb {tool}"
                plugin = self.install(tool)
                env = self.environment(tool, plugin)
                given = {"pack": "code-repo", "name": f"shop-{tool}", "dir": str(self.kb), "location": "..", "kind": "code", "question": "how many days until can_return says no?"}
                for skill, written in MAKE:
                    self.follow(plugin, env, skill, written, **given)
                self.assertIn("src/returns.py:1-3", self.follow(plugin, env, *ASK, **given))

                sql = next(iter(sorted((self.kb / "dumps").rglob("*.sql"))))
                for what, no in ((str(sql), True), (str(self.project / "returns.md"), False)):
                    hook = [sys.executable, "-I", str(plugin / "agent-src" / "hooks" / "guard.py"), "--plugin", "--agent", "claude" if tool == "codex" else tool]
                    done = subprocess.run(hook, input=json.dumps(event(tool, "edit", what, str(self.elsewhere))), cwd=plugin, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
                    self.assertEqual((done.returncode, refused(tool, done.stdout.strip())), (0, no), done.stderr)

                before = self.bytes_of_the_wiki()
                shutil.rmtree(plugin)
                self.install(tool)
                self.assertEqual(self.bytes_of_the_wiki(), before)
                self.assertIn("src/returns.py:1-3", self.follow(plugin, env, *ASK, **{**given, "dir": given["name"]}))


if __name__ == "__main__":
    unittest.main()
