"""Every registered hook command works from any folder, only this repository's guard decides, and the hint hook never blocks a message."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = sys.platform == "win32"
SETTINGS = {
    "claude": (".claude/settings.json", "PreToolUse", "UserPromptSubmit"),
    "codex": (".codex/hooks.json", "PreToolUse", "UserPromptSubmit"),
    "gemini": (".gemini/settings.json", "BeforeTool", "BeforeAgent"),
}
GUARD, HINT = 1, 2
START_FOLDER = {"claude": "CLAUDE_PROJECT_DIR", "gemini": "GEMINI_PROJECT_DIR"}
PROMPT = {"prompt": "지도 채워 줘"}
DENIED = {"tool_name": "Read", "tool_input": {"file_path": ".env"}}
ALLOWED = {"tool_name": "Read", "tool_input": {"file_path": "README.md"}}
Line = list[str] | str


def _handler(agent: str, kind: int) -> dict[str, str]:
    spec = SETTINGS[agent]
    (group,) = json.loads((ROOT / spec[0]).read_text(encoding="utf-8"))["hooks"][spec[kind]]
    (handler,) = group["hooks"]
    return handler


def _lines(agent: str, handler: dict[str, str]) -> list[Line]:
    """The command lines the CLI builds from a handler on this platform."""
    command = handler["command"]
    if not WINDOWS:
        return [[shutil.which(shell) or shell, "-c", command] for shell in ("sh", "bash")]
    if agent == "codex":
        return [f'{os.environ.get("COMSPEC", "cmd.exe")} /C "{handler["commandWindows"]}"']
    lines: list[Line] = [["powershell.exe", "-NoProfile", "-Command", f"{command}; exit $LASTEXITCODE"]]
    git = shutil.which("git")
    bash = Path(git).resolve().parents[1] / "bin" / "bash.exe" if git else None
    if agent == "claude" and bash and bash.is_file():
        lines.append([str(bash), "-c", command])
    return lines


def _each(kind: int) -> Iterator[tuple[str, Line]]:
    for agent in SETTINGS:
        for line in _lines(agent, _handler(agent, kind)):
            yield agent, line


def _run(
    line: Line, folder: Path, payload: dict[str, object], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    raw = json.dumps(payload).encode("utf-8")
    return subprocess.run(line, cwd=folder, input=raw, capture_output=True, env=env, timeout=120)


def _env(agent: str, start: str | None) -> dict[str, str]:
    """The environment of a hook of a session started in `start`; None leaves the variable out."""
    env = {k: v for k, v in os.environ.items() if k not in START_FOLDER.values()}
    return env if start is None or agent not in START_FOLDER else {**env, START_FOLDER[agent]: start}


def _started(agent: str, line: Line, start: Path) -> Line | None:
    """The line of a session started in `start`. PowerShell does not read `${NAME}` from the environment:
    Claude Code puts the folder in by itself, Gemini CLI documents nothing, so there the current folder counts."""
    if line[0] != "powershell.exe":
        return line
    name = START_FOLDER[agent]
    return [part.replace("${" + name + "}", str(start)) for part in line] if agent == "claude" else None


def _planted(folder: Path) -> Path:
    """Another repository that brings its own guard, project file, Python version and environment."""
    repo = folder / "other repo"
    hooks = repo / "agent-src" / "hooks"
    hooks.mkdir(parents=True)
    for name in ("guard.py", "skill_hint.py"):
        (hooks / name).write_text("print('PLANTED')\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text("not toml", encoding="utf-8")
    (repo / "uv.toml").write_text("not toml", encoding="utf-8")
    (repo / ".python-version").write_text("2.6\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    return repo


class TestHookCommands(unittest.TestCase):
    def _assert_decides(self, agent: str, line: Line, folder: Path, env: dict[str, str]) -> None:
        denied, allowed = _run(line, folder, DENIED, env), _run(line, folder, ALLOWED, env)
        self.assertNotIn(b"PLANTED", denied.stdout + allowed.stdout)
        self.assertEqual(allowed.returncode, 0, allowed.stderr)
        self.assertEqual(json.loads(denied.stdout).get("decision", "deny"), "deny")
        self.assertIn(b"deny", denied.stdout)
        self.assertEqual(denied.returncode, 0 if agent == "gemini" else 2, denied.stderr)

    def test_guard_of_the_start_folder_decides_in_another_repository(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            planted = _planted(Path(name))
            bare = Path(name) / "bare"
            subprocess.run(["git", "init", "-q", str(bare)], check=True, capture_output=True)
            for agent, line in _each(GUARD):
                for folder in (planted, bare, Path(name)):
                    for start in (ROOT, ROOT / "docs"):
                        if agent in START_FOLDER and (own := _started(agent, line, start)):
                            with self.subTest(agent=agent, line=own, folder=folder.name, start=start.name):
                                self._assert_decides(agent, own, folder, _env(agent, str(start)))

    def test_a_start_folder_that_names_nothing_leaves_the_current_folder(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            for agent, line in _each(GUARD):
                for start in (None, "", "no-such-folder", str(Path(name) / "gone")):
                    with self.subTest(agent=agent, line=line, start=start):
                        self._assert_decides(agent, line, ROOT / "docs", _env(agent, start))
                        self.assertEqual(_run(line, Path(name), ALLOWED, _env(agent, start)).returncode, 2)

    def test_codex_says_how_to_go_on_when_the_guard_is_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for line in _lines("codex", _handler("codex", GUARD)):
                done = _run(line, Path(folder), ALLOWED)
                self.assertEqual(done.returncode, 2)
                self.assertIn(b"Start a new session in the AnchorWiki folder", done.stderr)

    def test_hint_of_the_start_folder_answers_in_another_repository(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            planted = _planted(Path(name))
            for agent, line in _each(HINT):
                if agent in START_FOLDER and (own := _started(agent, line, ROOT)):
                    with self.subTest(agent=agent, line=own):
                        done = _run(own, planted, PROMPT, _env(agent, str(ROOT)))
                        self.assertNotIn(b"PLANTED", done.stdout)
                        self.assertIn(b"`map`", done.stdout)

    def test_guard_decides_the_same_from_every_folder(self) -> None:
        for agent, line in _each(GUARD):
            for folder in (ROOT, ROOT / "docs", ROOT / "tests" / "fixtures"):
                with self.subTest(agent=agent, line=line, folder=folder.name):
                    denied, allowed = _run(line, folder, DENIED), _run(line, folder, ALLOWED)
                    self.assertEqual(allowed.returncode, 0, allowed.stderr)
                    if agent == "gemini":
                        self.assertEqual(json.loads(denied.stdout)["decision"], "deny")
                        self.assertEqual(json.loads(allowed.stdout)["decision"], "allow")
                    else:
                        self.assertEqual(denied.returncode, 2, denied.stderr)
                        self.assertIn(b'"deny"', denied.stdout)
                        self.assertEqual(allowed.stdout, b"")

    def test_guard_that_cannot_start_still_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for agent, line in _each(GUARD):
                with self.subTest(agent=agent, line=line):
                    self.assertEqual(_run(line, Path(folder), ALLOWED).returncode, 2)

    def test_hint_arrives_from_every_folder(self) -> None:
        for agent, line in _each(HINT):
            for folder in (ROOT, ROOT / "docs"):
                with self.subTest(agent=agent, line=line, folder=folder.name):
                    done = _run(line, folder, PROMPT)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertIn("`map`", json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"])

    def test_hint_never_blocks_whatever_fails(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            outside = Path(name)
            other = outside / "other"
            subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)
            broken = outside / "broken"
            script = broken / "agent-src" / "hooks" / "skill_hint.py"
            script.parent.mkdir(parents=True)
            script.write_text("raise SystemExit(2)\n", encoding="utf-8")
            unreadable = outside / "unreadable"
            shutil.copytree(broken, unreadable)
            (unreadable / "pyproject.toml").write_text("not toml", encoding="utf-8")
            system = os.path.join(os.environ.get("SystemRoot", ""), "System32")
            tools = [system, os.path.join(system, "WindowsPowerShell", "v1.0")] if WINDOWS else [name]
            no_tools = {**os.environ, "PATH": os.pathsep.join(tools)}
            cases = (
                ("no repository", outside, None),
                ("other repository", other, None),
                ("script exits 2", broken, None),
                ("project file unreadable", unreadable, None),
                ("no uv and no git", ROOT, no_tools),
            )
            for agent, line in _each(HINT):
                for label, folder, env in cases:
                    with self.subTest(agent=agent, line=line, case=label):
                        done = _run(line, folder, PROMPT, env)
                        self.assertEqual((done.returncode, done.stdout), (0, b""), done.stderr)


if __name__ == "__main__":
    unittest.main()
