"""The number of the AI session that started this program, where its tool hands one over."""

from __future__ import annotations

import os
from collections.abc import Mapping

# What each tool sets for the commands that it runs: Claude Code, Codex CLI, Antigravity. A helper agent of Claude Code has the number
# of the session that started it. Gemini CLI sets none.
NAMES = ("CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID", "ANTIGRAVITY_CONVERSATION_ID")


def session_here(environ: Mapping[str, str] | None = None) -> str:
    """"" where no tool says it. A tool that another one started has the number of both: all of them together tell it from the first."""
    given = os.environ if environ is None else environ
    return "\n".join(f"{name}={given[name]}" for name in NAMES if given.get(name))
