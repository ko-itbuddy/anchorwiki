"""Every registered hook command works from any folder, only this repository's guard decides, and the hint hook never blocks a message."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.projection.plugin_proj import PluginProjection  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402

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


def git_bash(git: str | None, env: Mapping[str, str]) -> Path | None:
    """The bash of Git for Windows: beside the `git` that was found or in the usual folders. Never the one of WSL in System32."""
    folders: list[Path] = []
    if git:
        beside = Path(git).resolve().parent
        folders = [beside, *(root / "bin" for root in list(beside.parents)[:2])]  # cmd, bin or mingw64/bin
    for name, below in (("ProgramFiles", ""), ("ProgramW6432", ""), ("ProgramFiles(x86)", ""), ("LOCALAPPDATA", "Programs")):
        if env.get(name):
            folders.append(Path(env[name]) / below / "Git" / "bin")
    for folder in folders:
        bash = folder / "bash.exe"
        if "system32" not in (part.lower() for part in bash.parts) and bash.is_file():
            return bash
    return None


def required_git_bash(bash: Path | None, env: Mapping[str, str]) -> Path:
    if bash:
        return bash
    why = "no Git Bash beside git or in the program folders; install Git for Windows"
    if env.get("CI"):
        raise AssertionError(why)
    raise unittest.SkipTest(why)


def _lines(agent: str, handler: dict[str, str]) -> list[Line]:
    """The command lines the CLI builds from a handler on this platform."""
    command = handler["command"]
    if not WINDOWS:
        return [[path, "-fc" if shell == "zsh" else "-c", command] for shell in ("sh", "bash", "dash", "zsh") if (path := shutil.which(shell))]
    if agent == "codex":
        return [f'{os.environ.get("COMSPEC", "cmd.exe")} /C "{handler["commandWindows"]}"']
    lines: list[Line] = [[shell, "-NoProfile", "-Command", command] for shell in ("powershell.exe", "pwsh") if shutil.which(shell)]
    if agent == "claude" and (bash := git_bash(shutil.which("git"), os.environ)):
        lines.append([str(bash), "-c", command])
    return lines


def _each(kind: int) -> Iterator[tuple[str, Line]]:
    for agent in SETTINGS:
        for line in _lines(agent, _handler(agent, kind)):
            yield agent, line


def _run(
    line: Line, folder: Path, payload: Mapping[str, object], env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[bytes]:
    raw = json.dumps(payload).encode("utf-8")
    return subprocess.run(line, cwd=folder, input=raw, capture_output=True, env=env)


def _env(agent: str, start: str | None) -> dict[str, str]:
    """The environment of a hook of a session started in `start`; None leaves the variable out."""
    env = {k: v for k, v in os.environ.items() if k not in START_FOLDER.values()}
    return env if start is None or agent not in START_FOLDER else {**env, START_FOLDER[agent]: start}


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
    for name in ("re.py", "json.py", "tomllib.py"):  # what the hook scripts import
        (repo / name).write_text("print('PLANTED')\nraise SystemExit(0)\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True, capture_output=True)
    return repo


class TestFindingGitBash(unittest.TestCase):
    """With made-up folders, so that the search for Windows is looked at on every system."""

    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def made(self, *names: str) -> Path:
        path = self.top.joinpath(*names)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def test_beside_git_in_every_layout(self) -> None:
        for number, (git, bash) in enumerate((("cmd", "bin"), ("bin", "bin"), ("mingw64/bin", "bin"), ("cmd", "cmd"), ("mingw64/bin", "mingw64/bin"))):
            with self.subTest(git=git, bash=bash):
                found = self.made(str(number), *bash.split("/"), "bash.exe")
                self.assertEqual(git_bash(str(self.made(str(number), *git.split("/"), "git.exe")), {}), found)

    def test_in_the_program_folders(self) -> None:
        git = str(self.made("shims", "git.exe"))
        for name, below in (("ProgramFiles", ()), ("ProgramW6432", ()), ("ProgramFiles(x86)", ()), ("LOCALAPPDATA", ("Programs",))):
            with self.subTest(name=name):
                found = self.made(name, *below, "Git", "bin", "bash.exe")
                self.assertEqual(git_bash(git, {name: str(self.top / name)}), found)
                self.assertEqual(git_bash(None, {name: str(self.top / name)}), found)

    def test_never_the_bash_of_wsl(self) -> None:
        self.made("Windows", "System32", "bash.exe")
        self.assertIsNone(git_bash(str(self.made("Windows", "System32", "git.exe")), {}))

    def test_without_git_bash_ci_fails_and_a_developer_is_told(self) -> None:
        with self.assertRaisesRegex(AssertionError, "Git Bash"):
            required_git_bash(None, {"CI": "true"})
        with self.assertRaisesRegex(unittest.SkipTest, "Git Bash"):
            required_git_bash(None, {})


@unittest.skipUnless(WINDOWS, "Git Bash is asked for on Windows only")
class TestThroughGitBash(unittest.TestCase):
    def test_the_guard_line_of_claude_runs_through_git_bash(self) -> None:
        bash = required_git_bash(git_bash(shutil.which("git"), os.environ), os.environ)
        done = _run([str(bash), "-c", _handler("claude", GUARD)["command"]], ROOT, DENIED, _env("claude", str(ROOT)))
        self.assertEqual(done.returncode, 2, done.stderr)
        print(f"\nSHOWN the guard line of claude ran through Git Bash: {bash}", flush=True)


class TestHookCommands(unittest.TestCase):
    def test_guard_matchers_cover_every_tool(self) -> None:
        bundle = PluginProjection().render({})
        for path, section, event, matcher in (
            (".claude/settings.json", "hooks", "PreToolUse", "*"),
            (".codex/hooks.json", "hooks", "PreToolUse", ".*"),
            (".gemini/settings.json", "hooks", "BeforeTool", "*"),
            (".agents/hooks.json", "kag-guard", "PreToolUse", ".*"),
            ("hooks/codex.json", "hooks", "PreToolUse", ".*"),
            ("hooks/hooks.json", "hooks", "PreToolUse", ".*"),
            ("hooks/hooks.json", "hooks", "BeforeTool", "*"),
            ("hooks.json", "gungye-wiki-guard", "PreToolUse", ".*"),
        ):
            versions = {"file": (ROOT / path).read_text(encoding="utf-8")}
            if path in bundle:
                versions["plugin projection"] = bundle[path]
            for source, raw in versions.items():
                with self.subTest(path=path, event=event, source=source):
                    (group,) = json.loads(raw)[section][event]
                    self.assertEqual(group["matcher"], matcher)

    def test_guard_allows_unknown_tools(self) -> None:
        hook = ROOT / "agent-src/hooks/guard.py"
        for agent in ("claude", "codex", "gemini", "agy"):
            with self.subTest(agent=agent):
                payload: dict[str, object] = {"tool_name": "FutureHarmlessTool", "tool_input": {}}
                if agent == "agy":
                    payload = {"toolCall": {"name": "FutureHarmlessTool", "args": {}}}
                done = _run([sys.executable, str(hook), "--agent", agent], ROOT, payload)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn(b"deny", done.stdout)
                self.assertEqual(done.stderr, b"")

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
                        if agent in START_FOLDER:
                            with self.subTest(agent=agent, line=line, folder=folder.name, start=start.name):
                                self._assert_decides(agent, line, folder, _env(agent, str(start)))

    def test_files_of_the_current_folder_are_not_imported(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            planted = _planted(Path(name))
            for agent, line in _each(GUARD):
                if agent in START_FOLDER:
                    for entry in (os.pathsep + name, name + os.pathsep, "."):
                        with self.subTest(agent=agent, line=line, entry=entry):
                            self._assert_decides(agent, line, planted, {**_env(agent, str(ROOT)), "PYTHONPATH": entry})

    def test_a_guard_that_ends_in_any_other_way_blocks(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            for case, text in (("exits 1", "raise SystemExit(1)"), ("crashes", "import no_such_module"), ("no Python", "(")):
                root = Path(name) / case
                script = root / "agent-src" / "hooks" / "guard.py"
                script.parent.mkdir(parents=True)
                script.write_text(text + "\n", encoding="utf-8")
                for agent, line in _each(GUARD):
                    with self.subTest(agent=agent, line=line, case=case):
                        done = _run(line, root, ALLOWED, _env(agent, str(root)))
                        self.assertEqual(done.returncode, 2, done.stderr)

    def test_a_missing_uv_blocks(self) -> None:
        git = Path(shutil.which("git") or "git")
        with tempfile.TemporaryDirectory() as name:
            if WINDOWS:
                system = Path(os.environ["SystemRoot"]) / "System32"
                path = os.pathsep.join(map(str, (system, system / "WindowsPowerShell" / "v1.0", git.parent)))
            else:
                (Path(name) / "git").symlink_to(git)
                path = name
            for agent, line in _each(GUARD):
                with self.subTest(agent=agent, line=line):
                    if isinstance(line, list):
                        line = [shutil.which(line[0]) or line[0], *line[1:]]
                    done = _run(line, ROOT, ALLOWED, {**_env(agent, str(ROOT)), "PATH": path})
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn(b"uv", done.stderr)

    def test_a_guard_that_cannot_import_blocks_without_the_command_line(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            guard = Path(name) / "guard.py"
            shutil.copyfile(ROOT / "agent-src" / "hooks" / "guard.py", guard)
            (Path(name) / "re.py").write_text("raise ImportError('planted')\n", encoding="utf-8")
            for agent, code in (("claude", 2), ("codex", 2), ("gemini", 0), ("agy", 0)):
                with self.subTest(agent=agent):
                    done = _run([sys.executable, str(guard), "--agent", agent], ROOT, ALLOWED)
                    self.assertEqual(done.returncode, code, done.stderr)
                    if code == 0:
                        self.assertEqual(json.loads(done.stdout)["decision"], "deny")

    def test_a_start_folder_that_names_nothing_leaves_the_current_folder(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            for agent, line in _each(GUARD):
                for start in (None, "", "no-such-folder", "..", str(Path(name) / "gone")):
                    with self.subTest(agent=agent, line=line, start=start):
                        self._assert_decides(agent, line, ROOT / "docs", _env(agent, start))
                        self.assertEqual(_run(line, Path(name), ALLOWED, _env(agent, start)).returncode, 2)

    def test_it_says_how_to_go_on_when_the_guard_is_not_found(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            for agent, line in _each(GUARD):
                with self.subTest(agent=agent, line=line):
                    done = _run(line, Path(folder), ALLOWED, _env(agent, None))
                    self.assertEqual(done.returncode, 2)
                    self.assertIn(b"start a new session in the Gungye Wiki folder", done.stderr)

    def hint_clone(self) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
        (root / "docs").mkdir()
        (root / "agent-src/hooks").mkdir(parents=True)
        for relative in ("agent-src/hooks/skill_hint.py", "agent-src/triggers.toml"):
            shutil.copyfile(ROOT / relative, root / relative)
        for cli in (".agents", ".claude", ".gemini"):
            path = root / cli / "skills/map/SKILL.md"
            path.parent.mkdir(parents=True)
            path.touch()
        return root

    def test_hint_of_the_start_folder_answers_in_another_repository(self) -> None:
        with tempfile.TemporaryDirectory() as name:
            planted = _planted(Path(name))
            clone = self.hint_clone()
            for agent, line in _each(HINT):
                if agent in START_FOLDER:
                    with self.subTest(agent=agent, line=line):
                        done = _run(line, planted, PROMPT, _env(agent, str(clone)))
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
        clone = self.hint_clone()
        for agent, line in _each(HINT):
            for folder in (clone, clone / "docs"):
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


class TestPluginCommands(unittest.TestCase):
    """The commands of the plugin, in every shell in which a program starts them on this system; on Windows PowerShell, Git Bash and cmd.exe."""

    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.plugin = self.top / "a plugin" / "0.3.0"  # below the home folder, and people have a space in their name
        shutil.copytree(ROOT / "agent-src", self.plugin / "agent-src", ignore=shutil.ignore_patterns("__pycache__"))
        self.kb = self.top / "팀 위키"
        (self.kb / "dumps").mkdir(parents=True)
        (self.kb / "kb.toml").write_text(f'pack = "packs/code-repo"\ncodec = "{DEFAULT_FORMAT}"\n', encoding="utf-8")
        self.work = _planted(self.top)

    def lines(self, kind: int, root: Path) -> Iterator[tuple[str, Line, Path]]:
        """What each program makes of the files: agent, command line, current folder."""
        hooks = json.loads((ROOT / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        manifest = json.loads((ROOT / ".codex-plugin/plugin.json").read_text(encoding="utf-8"))
        codex = json.loads((ROOT / manifest["hooks"]).read_text(encoding="utf-8"))["hooks"]
        for agent, spec in SETTINGS.items():
            handler = dict((codex if agent == "codex" else hooks)[spec[kind]][0]["hooks"][0])
            if agent == "gemini":
                handler["command"] = handler["command"].replace("${extensionPath}", str(root))
            for line in _lines(agent, handler):
                if WINDOWS and agent == "claude" and "bash" not in line[0]:  # what Claude Code writes there for PowerShell
                    line = [part.replace("${CLAUDE_PLUGIN_ROOT}", "${env:CLAUDE_PLUGIN_ROOT}") for part in line]
                yield agent, line, self.work
        if kind == GUARD:
            groups = json.loads((ROOT / "hooks.json").read_text(encoding="utf-8"))["gungye-wiki-guard"]["PreToolUse"]
            command = groups[0]["hooks"][0]["command"]
            yield "agy", f'{os.environ.get("COMSPEC", "cmd.exe")} /C "{command}"' if WINDOWS else ["sh", "-c", command], root

    def start(self, line: Line, folder: Path, root: Path, payload: Mapping[str, object]) -> subprocess.CompletedProcess[bytes]:
        env = {**os.environ, "CLAUDE_PLUGIN_ROOT": str(root), "PLUGIN_ROOT": str(root), "GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings")}
        return _run(line, folder, {"cwd": str(self.work), **payload}, env)

    @staticmethod
    def call(agent: str, command: str) -> dict[str, object]:
        if agent == "agy":
            return {"toolCall": {"name": "run_command", "args": {"CommandLine": command}}}
        name = {"gemini": "run_shell_command", "codex": "exec_command"}.get(agent, "Bash")
        return {"tool_name": name, "tool_input": {"cmd" if agent == "codex" else "command": command}}

    def test_codex_plugin_declares_one_codex_hook_for_each_event(self) -> None:
        bundle = PluginProjection().render({})
        manifest = json.loads(bundle[".codex-plugin/plugin.json"])
        self.assertEqual(manifest["hooks"], "./hooks/codex.json")
        hooks = json.loads(bundle[manifest["hooks"].removeprefix("./")])["hooks"]
        self.assertEqual(set(hooks), {"SessionStart", "PreToolUse", "PostToolUse", "UserPromptSubmit"})
        for event, groups in hooks.items():
            with self.subTest(event=event):
                (group,) = groups
                (handler,) = group["hooks"]
                for key in ("command", "commandWindows"):
                    self.assertIn("--plugin --agent codex", handler[key])
                    self.assertIn("PLUGIN_ROOT", handler[key])
                    self.assertNotIn("CLAUDE_PLUGIN_ROOT", handler[key])
                    self.assertNotIn("extensionPath", handler[key])

    def test_the_guard_refuses_in_its_answer_and_ends_with_0(self) -> None:
        store = (self.kb / "kb.db").as_posix()
        for agent, line, folder in self.lines(GUARD, self.plugin):
            with self.subTest(agent=agent, line=line):
                done = self.start(line, folder, self.plugin, self.call(agent, f'rm "{store}"'))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(b'"deny"', done.stdout, done.stderr)
                json.loads(done.stdout)
                done = self.start(line, folder, self.plugin, self.call(agent, "git status"))
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertNotIn(b"deny", done.stdout)
                self.assertNotIn(b"PLANTED", done.stdout)

    def test_a_file_tool_with_a_path_of_this_system(self) -> None:
        asked = {"tool_input": {"file_path": str(self.kb / "dumps" / "node.sql"), "content": "x"}}
        for agent, line, folder in self.lines(GUARD, self.plugin):
            if agent != "agy":
                with self.subTest(agent=agent, line=line):
                    done = self.start(line, folder, self.plugin, {"tool_name": "write_file" if agent == "gemini" else "Write", **asked})
                    self.assertEqual((done.returncode, b'"deny"' in done.stdout), (0, True), done.stderr)

    def test_a_plugin_that_is_gone_blocks_nothing(self) -> None:
        gone = self.top / "gone"
        gone.mkdir()
        for kind in (GUARD, HINT):
            for agent, line, folder in self.lines(kind, gone):
                with self.subTest(agent=agent, line=line, kind=kind):
                    done = self.start(line, folder, gone, self.call(agent, "git status"))
                    self.assertEqual(done.stdout.strip(), b"")
                    if agent != "agy":  # Antigravity goes on after any other ending
                        self.assertEqual(done.returncode, 0, done.stderr)

    def test_the_hint_reads_korean_and_names_the_skill_of_the_plugin(self) -> None:
        plain = self.top / "notes"
        plain.mkdir()
        for agent, line, clone in self.lines(HINT, self.plugin):
            with self.subTest(agent=agent, line=line):
                done = self.start(line, clone, self.plugin, PROMPT)  # it has a hint hook of its own
                self.assertEqual((done.returncode, done.stdout.strip()), (0, b""), done.stderr)
                done = self.start(line, plain, self.plugin, {**PROMPT, "cwd": str(plain)})
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn("`map` skill of the plugin gungye-wiki", json.loads(done.stdout)["hookSpecificOutput"]["additionalContext"])
        agy_hint = json.loads((ROOT / "hooks.json").read_text(encoding="utf-8"))["gungye-wiki-skill-hint"]["PreInvocation"][0]["command"]
        agy_line: Line = f'{os.environ.get("COMSPEC", "cmd.exe")} /C "{agy_hint}"' if WINDOWS else ["sh", "-c", agy_hint]
        done = self.start(agy_line, self.plugin, self.plugin, {"lastUserInput": "지도 채워 줘", "invocationNum": 0, "cwd": str(plain)})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("`map` skill of the plugin gungye-wiki", json.loads(done.stdout)["injectSteps"][0]["systemMessage"]["systemMessage"])
        done = self.start(agy_line, self.plugin, self.plugin, {"lastUserInput": "지도 채워 줘", "invocationNum": 1, "cwd": str(plain)})
        self.assertEqual((done.returncode, done.stdout.strip()), (0, b""), done.stderr)

    @unittest.skipUnless(WINDOWS, "PowerShell python-only fallback on Windows only")
    def test_the_plugin_guard_runs_with_python_alone_in_powershell(self) -> None:
        if not (shutil.which("powershell.exe") or shutil.which("pwsh")):
            self.skipTest("no PowerShell here")
        py_only = self.top / "py_only"
        py_only.mkdir()
        (py_only / "python.cmd").write_text(f'@echo off\r\n"{sys.executable}" %*\r\n', encoding="utf-8")
        sys_root = os.environ.get("SystemRoot", r"C:\Windows")
        # System32 + WindowsPowerShell only: excludes C:\Windows (py.exe) and user bins (uv.exe).
        path = os.pathsep.join((str(py_only), str(Path(sys_root) / "System32"), str(Path(sys_root) / "System32" / "WindowsPowerShell" / "v1.0")))
        env = {
            **os.environ,
            "CLAUDE_PLUGIN_ROOT": str(self.plugin),
            "PLUGIN_ROOT": str(self.plugin),
            "GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"),
            "PATH": path,
        }
        store = (self.kb / "kb.db").as_posix()
        for agent, line, folder in self.lines(GUARD, self.plugin):
            if agent == "agy" or (isinstance(line, list) and "bash" in Path(line[0]).name.lower()):
                continue
            resolved: Line = [shutil.which(line[0]) or line[0], *line[1:]] if isinstance(line, list) else line
            with self.subTest(agent=agent, line=line):
                done = _run(resolved, folder, {"cwd": str(self.work), **self.call(agent, f'rm "{store}"')}, env)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertIn(b'"deny"', done.stdout, done.stderr)
                json.loads(done.stdout)


if __name__ == "__main__":
    unittest.main()
