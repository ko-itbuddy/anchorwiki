"""Shell commands that start the repository's hook scripts from any folder inside the repository.

The CLIs run a hook in the session's current folder, and their project variables
(`CLAUDE_PROJECT_DIR`, `GEMINI_PROJECT_DIR`) name the folder the session was started in, not the
repository root. `git rev-parse --show-cdup` prints the way up to the root ("" at the root, and ""
outside a repository). `"$(...)"` means the same in sh, bash and PowerShell; Codex starts cmd.exe
on Windows and has a separate key for that.
"""

from __future__ import annotations


def guard_command(agent: str) -> str:
    """Exit code 2 (blocked, or the guard could not start) reaches the CLI."""
    return f'uv run "$(git rev-parse --show-cdup)agent-src/hooks/guard.py" --agent {agent}'


def hint_command(agent: str) -> str:
    """Always exits 0: uv exits 2 when it cannot start a script, and 2 would block the user's message."""
    return f'uv run "$(git rev-parse --show-cdup)agent-src/hooks/skill_hint.py" --agent {agent}; exit 0'


def _windows(script: str, agent: str, end: str) -> str:
    # No `$` inside: when the outer shell is PowerShell it would be expanded too early.
    run = f"uv run ((git rev-parse --show-cdup) + 'agent-src/hooks/{script}') --agent {agent}"
    return f'powershell -NoProfile -Command "{run}; {end}"'


def guard_command_windows(agent: str) -> str:
    return _windows("guard.py", agent, "exit (Get-Variable LASTEXITCODE -ValueOnly)")


def hint_command_windows(agent: str) -> str:
    return _windows("skill_hint.py", agent, "exit 0")
