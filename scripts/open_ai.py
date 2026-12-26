"""CLI: anc claude [WIKI] [options...]    opens Claude Code in ~/anchorwiki, or in the folder of the named wiki
     anc codex  [WIKI] [options...]    the same with Codex
     anc agy    [WIKI] [options...]    the same with Antigravity

WIKI is a name on your list (anc peers list), else a folder in ~/anchorwiki. Every further option goes to the tool as it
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

from kagkit.adapters import parser_packages  # noqa: E402
from kagkit.adapters.peers import read_list  # noqa: E402
from kagkit.adapters.system.on_path import on_path  # noqa: E402
from kagkit.adapters.system.processes import changed_by_cmd  # noqa: E402
from kagkit.domain.peers import problem_with  # noqa: E402
from scripts._output import plain_output  # noqa: E402

_INSTALL = {
    "claude": "https://code.claude.com/docs/en/setup",
    "codex": "https://github.com/openai/codex",
    "agy": "https://antigravity.google/docs/cli/install",
}


def _folder(wiki: str) -> Path:
    """Where the tool is opened. ~/anchorwiki is made when it is not there; nothing else is."""
    home = Path.home() / "anchorwiki"
    if not wiki:
        home.mkdir(exist_ok=True)
        return home
    if problem := problem_with("name", wiki):
        raise ValueError(f"{problem}; an option of the tool begins with `-`, and `--` goes before other words for it")
    listed = next((kb for kb in read_list() if kb.name == wiki), None)
    folder = Path(listed.path) if listed else home / wiki
    if not folder.is_dir():
        raise ValueError(f"no wiki called {wiki} is on your list (anc peers list) or in {home}; "
                         "write `--` before a word that is meant for the tool")
    return folder


def _environment() -> dict[str, str]:
    """What the tool gets. The start file of `anc` names the packages of AnchorWiki for itself; a `uv run` of the
    tool in one of your projects must not use them."""
    env = dict(os.environ)
    own = parser_packages.environment(ROOT)
    if own is not None and env.get("UV_PROJECT_ENVIRONMENT") == str(own):
        del env["UV_PROJECT_ENVIRONMENT"]
    return env


def _run(program: str, options: list[str], folder: Path) -> int:
    with subprocess.Popen([program, *options], cwd=folder, env=_environment()) as process:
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
        if changed := changed_by_cmd(program, options):
            print(f"FAIL {tool}: {program} would not get this option as you wrote it: {changed[0]}\n"
                  f"Start {tool} yourself in the folder, or leave the sign out.", file=sys.stderr)
            return 1
        try:
            folder = _folder(wiki)
        except (OSError, ValueError) as exc:
            print(f"FAIL {tool} {exc}", file=sys.stderr)
            return 1
    try:
        return _run(program, options, folder)
    except OSError as exc:
        print(f"FAIL {tool} could not be started: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
