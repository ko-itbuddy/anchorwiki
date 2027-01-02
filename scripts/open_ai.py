"""CLI: gye claude [WIKI] [options...]    opens Claude Code in ~/gungye-wiki
     gye codex  [WIKI] [options...]    the same with Codex
     gye agy    [WIKI] [options...]    the same with Antigravity

~/gungye-wiki gets CLAUDE.md and AGENTS.md with the rules; a file that you changed stays yours. Claude Code gets the
skills and guards of this program for the one session; Codex and Antigravity have them through their plugin.

The tool always opens in ~/gungye-wiki: the instructions and settings that lie in a wiki, which may come from somebody
else, are not those of the session. WIKI is a name on your list (gye peers list), else a folder in ~/gungye-wiki; the
session is told that this wiki is meant, and by which `--kb`. Every further option goes to the tool as it
is; write `--` before a first word that is not an option, so that it is not taken for a wiki. The command ends with the
exit code of the tool."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("open_ai", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters import parser_packages  # noqa: E402
from gungye_wiki.adapters.ai_folder import keep_rules  # noqa: E402
from gungye_wiki.adapters.peers import read_list  # noqa: E402
from gungye_wiki.adapters.program import installed_plugins, starter  # noqa: E402
from gungye_wiki.adapters.projection.plugin_proj import RULES_START, for_plugin  # noqa: E402
from gungye_wiki.adapters.system.home_place import user_home  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from gungye_wiki.adapters.system.processes import changed_by_cmd  # noqa: E402
from gungye_wiki.adapters.which_kb import kb_of_folder  # noqa: E402
from gungye_wiki.domain.peers import problem_with  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from scripts._output import plain_output  # noqa: E402

_INSTALL = {
    "claude": "https://code.claude.com/docs/en/setup",
    "codex": "https://github.com/openai/codex",
    "agy": "https://antigravity.google/docs/cli/install",
}
_WIKIS = "GUNGYE_WIKI_WIKIS"  # read by the hook at the start of a session
_TOLD = 10  # so many wikis are named there, the others are counted
# The tools that take no plugin for one session: (their name in the list of installed plugins, how to install ours).
_BY_PLUGIN = {
    "codex": ("Codex", "codex plugin marketplace add ko-itbuddy/gungye-wiki && codex plugin add gungye-wiki@gungye-wiki-marketplace"),
    "agy": ("Antigravity", f"agy plugin install {quoted(str(ROOT))}"),
}


def _rules() -> str:
    text = (ROOT / "agent-src" / "instructions.md").read_text(encoding="utf-8")
    return for_plugin("instructions.md", text).replace(RULES_START, f"`gye` below is short for `{starter(ROOT)}`.\n")


def _prepare(tool: str) -> list[str]:
    """Brings the rules in ~/gungye-wiki up to date and returns what the tool is given before the options of the user."""
    home = user_home() / "gungye-wiki"
    home.mkdir(exist_ok=True)
    for file in keep_rules(home, _rules()):
        print(f"note {tool}: {file} is yours and stays as it is; delete it to get that of this version", file=sys.stderr)
    if tool == "claude":  # for this session only; an installed plugin of the same name is then left out by Claude Code
        return ["--plugin-dir", str(ROOT)]
    name, install = _BY_PLUGIN[tool]
    if not any(found == name for found, _, _ in installed_plugins()):
        print(f"note {tool}: this session has the rules of Gungye Wiki, not its skills and guards; they come with the plugin:\n  {install}",
              file=sys.stderr)
    return []


def _meant(wiki: str) -> str:
    """What `--kb` gets for the wiki that was named, "" where none was."""
    if not wiki:
        return ""
    if problem := problem_with("name", wiki):
        raise ValueError(f"{problem}; an option of the tool begins with `-`, and `--` goes before other words for it")
    home = user_home() / "gungye-wiki"
    listed = next((kb for kb in read_list() if kb.name == wiki), None)
    folder = Path(listed.path) if listed else home / wiki
    if not folder.is_dir():
        raise ValueError(f"no wiki called {wiki} is on your list (gye peers list) or in {home}; "
                         "write `--` before a word that is meant for the tool")
    return f"@{wiki}" if listed else str(kb_of_folder(folder) or folder)


def _wikis(wiki: str, kb: str) -> str:
    """The wiki that is meant and those of this computer by name, for the start of the session (`agent-src/hooks/session_start.py`)."""
    meant = [f"The wiki meant in this session is {wiki}: give --kb {quoted(kb)} to Gungye Wiki commands, unless the user names another."] if kb else []
    try:
        there = [each for each in read_list() if Path(each.path).is_dir()]
    except ValueError as exc:  # the tool opens all the same
        print(f"note the wikis of this computer are not told to the session: {exc}", file=sys.stderr)
        there = []
    if not there:
        return "\n".join(meant)
    there.sort(key=lambda each: each.name != wiki)  # the one that is meant is among those that are told
    lines = [f"- {each.name}{' (meant here)' if each.name == wiki else ''}" for each in there[:_TOLD]]
    more = [f"and {len(there) - _TOLD} more: gye peers list"] if len(there) > _TOLD else []
    return "\n".join([*meant, "Gungye Wiki wikis on this computer, for `--kb @<name>`:", *lines, *more])


def _environment(wiki: str, kb: str) -> dict[str, str]:
    """What the tool gets. The start file of `gye` names the packages of Gungye Wiki for itself; a `uv run` of the
    tool in one of your projects must not use them."""
    env = {name: value for name, value in os.environ.items() if name != _WIKIS}
    if told := _wikis(wiki, kb):
        env[_WIKIS] = told
    own = parser_packages.environment(ROOT)
    if own is not None and env.get("UV_PROJECT_ENVIRONMENT") == str(own):
        del env["UV_PROJECT_ENVIRONMENT"]
    return env


def _run(program: str, options: list[str], wiki: str, kb: str) -> int:
    with subprocess.Popen([program, *options], cwd=user_home() / "gungye-wiki", env=_environment(wiki, kb)) as process:
        # Ctrl-C in the terminal reaches both; it is meant for the tool, which decides what it ends.
        before = signal.signal(signal.SIGINT, signal.SIG_IGN)
        try:
            code = process.wait()
        finally:
            signal.signal(signal.SIGINT, before)
    return 128 - code if code < 0 else code  # as a shell tells of a program that a signal ended


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help") or argv[0] not in _INSTALL:
        print(__doc__)
        return 0 if not argv or argv[0] in ("-h", "--help") else 2
    tool, options = argv[0], argv[1:]
    wiki = options.pop(0).removeprefix("@") if options and not options[0].startswith("-") else ""
    if options[:1] == ["--"]:
        del options[0]
    with plain_output():
        program = on_path(tool)
        if not program:
            print(f"FAIL {tool} is not installed, or not on PATH. How to install it: {_INSTALL[tool]}", file=sys.stderr)
            return 1
        if changed := changed_by_cmd(program, [str(ROOT), *options]):
            print(f"FAIL {tool}: {program} would not get this option as you wrote it: {changed[0]}\n"
                  f"Start {tool} yourself in the folder, or leave the sign out.", file=sys.stderr)
            return 1
        try:
            kb = _meant(wiki)
            own = _prepare(tool)
            if kb:
                print(f"note {tool}: opened in {user_home() / 'gungye-wiki'}; the wiki meant there is {wiki} (--kb {quoted(kb)})", file=sys.stderr)
        except (OSError, ValueError) as exc:
            print(f"FAIL {tool} {exc}", file=sys.stderr)
            return 1
    try:
        return _run(program, [*own, *options], wiki, kb)
    except OSError as exc:
        with plain_output():
            print(f"FAIL {tool} could not be started: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
