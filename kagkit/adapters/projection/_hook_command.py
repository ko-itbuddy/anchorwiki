"""Shell commands that start the repository's hook scripts, whatever folder the session is in.

Claude Code runs a hook in the session's current folder, which a `cd` moves into other repositories.
The hook scripts are therefore found from the folder the session was started in: `CLAUDE_PROJECT_DIR`
stays there after a `cd` (https://code.claude.com/docs/en/hooks), and `GEMINI_PROJECT_DIR` names the
project root (https://geminicli.com/docs/hooks). Otherwise the other repository's own
`agent-src/hooks/guard.py` would decide, or none would be found and every call would be blocked.
From that folder `git rev-parse --show-cdup` prints the way up to the repository root ("" at the root
and outside a repository). `--project` keeps uv from reading the project files of the current folder.

A variable that is unset, empty or names no folder leaves `cd` where it is: the current folder counts.
`"$(cd "${NAME}"; ...)"` runs in sh, bash and PowerShell, so one line serves all three. PowerShell does
not read `${NAME}` from the environment: there it counts only when the CLI puts the folder in itself, as
Claude Code documents for its placeholders.

Codex documents no such variable (https://learn.chatgpt.com/docs/hooks); its hooks run in the
session's folder. There a guard that is not found blocks and says how to go on. Codex starts cmd.exe
on Windows and has a separate key for that.
"""

from __future__ import annotations

_START_FOLDER = {"claude": "CLAUDE_PROJECT_DIR", "gemini": "GEMINI_PROJECT_DIR"}
_UP = "./$(git rev-parse --show-cdup)"
_LOST = "AnchorWiki guard not found from this folder, so the call is blocked. Start a new session in the AnchorWiki folder."


def _run(script: str, agent: str) -> str:
    root = _UP
    if name := _START_FOLDER.get(agent):
        go = f'cd "${{{name}}}"'
        root = f"$({go}; pwd)/$({go}; git rev-parse --show-cdup)"
    return f'uv run --project "{root}" "{root}agent-src/hooks/{script}" --agent {agent}'


def guard_command(agent: str) -> str:
    """Exit code 2 (blocked, or the guard could not start) reaches the CLI."""
    run = _run("guard.py", agent)
    if agent in _START_FOLDER:
        return run
    return f'[ -f "{_UP}agent-src/hooks/guard.py" ] || {{ echo "{_LOST}" >&2; exit 2; }}; {run}'


def hint_command(agent: str) -> str:
    """Always exits 0: uv exits 2 when it cannot start a script, and 2 would block the user's message."""
    return f"{_run('skill_hint.py', agent)}; exit 0"


_UP_WINDOWS = "('./' + (git rev-parse --show-cdup))"


def _windows(script: str, agent: str, end: str) -> str:
    # No `$` inside: when the outer shell is PowerShell it would be expanded too early.
    run = f"uv run --project {_UP_WINDOWS} ({_UP_WINDOWS} + 'agent-src/hooks/{script}') --agent {agent}"
    return f'powershell -NoProfile -Command "{run}; {end}"'


def guard_command_windows(agent: str) -> str:
    lost = f"if (-not (Test-Path ({_UP_WINDOWS} + 'agent-src/hooks/guard.py'))) {{ [Console]::Error.WriteLine('{_LOST}'); exit 2 }}; "
    command = _windows("guard.py", agent, "exit (Get-Variable LASTEXITCODE -ValueOnly)")
    return command.replace('-Command "', f'-Command "{lost}', 1)


def hint_command_windows(agent: str) -> str:
    return _windows("skill_hint.py", agent, "exit 0")
