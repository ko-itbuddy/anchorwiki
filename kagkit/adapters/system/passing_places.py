"""Folders that are cleared away: those for temporary files, and those where AI tools keep conversations and working copies.

Where the tools keep them: code.claude.com/docs/en/claude-directory and /worktrees, learn.chatgpt.com/codex/environments/git-worktrees,
docs/cli/session-management.md, checkpointing.md and git-worktrees.md of google-gemini/gemini-cli. The folders of Antigravity and
`sessions`, `tmp` and `.tmp` of Codex stand in no page of theirs; they are as those tools made them on a computer.

A folder is compared with another one by what the system says is one folder, so links and another spelling of a name are followed as
the system follows them; where nothing is there any more, by the text of the path."""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

TEMPORARY, COPY, KEPT_BY_A_TOOL = "temporary", "copy", "kept"


@dataclass(frozen=True)
class Passing:
    kind: str  # TEMPORARY, COPY (a working copy that a tool made) or KEPT_BY_A_TOOL (conversations and what belongs to them)
    tool: str  # "" for a folder for temporary files
    root: Path  # what goes away as a whole


_CLAUDE = ("projects", "file-history", "plans", "paste-cache", "image-cache", "uploads", "session-env", "shell-snapshots", "tasks",
           "sessions", "todos", "debug")
_CODEX = ("sessions", "tmp", ".tmp")
_ANTIGRAVITY = ("antigravity", "antigravity-ide", "antigravity-cli", "antigravity-backup")
_OF_ANTIGRAVITY = ("brain", "conversations", "scratch", "playground")
_IN_A_PROJECT = ((".claude", "Claude Code"), (".gemini", "Gemini CLI"))  # <project>/<this>/worktrees/<name>


def _same(one: Path, other: Path) -> bool:
    if one == other:
        return True
    try:
        return os.path.samefile(one, other)
    except OSError:
        return False


def _within(folder: Path, root: Path) -> bool:
    root = root.resolve()
    return folder.is_relative_to(root) or any(_same(at, root) for at in (folder, *folder.parents))


def temporary_folders() -> Iterator[Path]:
    for named in (tempfile.gettempdir(), "/tmp", "/var/tmp", os.environ.get("CLAUDE_CODE_TMPDIR", "")):
        if named:
            yield Path(named)


def _moved(variable: str, usual: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / usual)


def _of_tools() -> Iterator[tuple[str, str, Path]]:
    claude, codex = _moved("CLAUDE_CONFIG_DIR", ".claude"), _moved("CODEX_HOME", ".codex")
    gemini = Path(os.environ.get("GEMINI_CLI_HOME") or Path.home()) / ".gemini"  # the variable stands for the home folder
    yield from ((KEPT_BY_A_TOOL, "Claude Code", claude / name) for name in _CLAUDE)
    yield from ((KEPT_BY_A_TOOL, "Codex", codex / name) for name in _CODEX)
    yield COPY, "Codex", codex / "worktrees"
    yield from ((KEPT_BY_A_TOOL, "Gemini CLI", gemini / name) for name in ("tmp", "history"))
    antigravity = Path.home() / ".gemini"
    yield from ((KEPT_BY_A_TOOL, "Antigravity", antigravity / app / name) for app in _ANTIGRAVITY for name in _OF_ANTIGRAVITY)


def passing_place(folder: Path) -> Passing | None:
    """Where this folder, or a file, goes away; None where it stays. What a tool keeps is said before the temporary folder around it."""
    folder = folder.resolve()
    for kind, tool, root in _of_tools():
        if _within(folder, root):
            return Passing(kind, tool, root.resolve())
    for at in (folder, *folder.parents):
        for name, tool in _IN_A_PROJECT:
            if _same(at.parent, at.parent.parent.parent / name / "worktrees"):
                return Passing(COPY, tool, at)
    for root in temporary_folders():
        if _within(folder, root):
            return Passing(TEMPORARY, "", root.resolve())
    return None


def is_temporary(folder: Path) -> bool:
    """Below a folder for temporary files."""
    folder = folder.resolve()
    return any(_within(folder, root) for root in temporary_folders())


def lies_within(folder: Path, root: Path) -> bool:
    return _within(folder.resolve(), root)
