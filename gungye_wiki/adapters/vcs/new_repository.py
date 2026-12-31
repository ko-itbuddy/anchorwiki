"""A folder that this program has just made becomes a git repository of its own: one commit with its files, and no remote."""

from __future__ import annotations

import subprocess
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.vcs.auto_commit import _active_hook, _requires_signing
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.adapters.vcs.git_facts import forget
from gungye_wiki.domain.signs import is_commit


@dataclass(frozen=True)
class Started:
    """How far it came. The files stay as they are in any case."""

    repository: bool
    commit: str = ""
    why: str = ""  # there is no commit
    unset: tuple[str, ...] = ()  # the settings of git without which it names no author


def start_repository(folder: Path, message: str, files: Collection[str]) -> Started:
    """`folder` lies in no repository. `files`, by their paths from there on: those that must be in the commit.

    The author is the one that the user's git names. Git would make one up from the names of the user and the computer where none is
    set, and `run_git` starts no hook and asks for no key: in each of these cases the commit is left to the user."""
    try:
        _asked(folder, "init", "--quiet")
    except (OSError, ValueError) as exc:
        return Started(False, why=str(exc))
    finally:
        forget()
    try:
        if unset := tuple(name for name in ("user.name", "user.email") if not _setting(folder, name)):
            return Started(True, why=f"git does not know who you are: {' and '.join(unset)} not set", unset=unset)
        if hook := _active_hook(folder, folder / ".git"):
            return Started(True, why=f"your git runs a {hook} hook, which only a commit of yours starts")
        if _requires_signing(folder):
            return Started(True, why="your git signs commits, which only you can do")
        _asked(folder, "add", "--all")
        there = set(_asked(folder, "ls-files", "-z").split("\0"))
        if left := sorted(set(files) - there):
            return Started(True, why=f"your git ignores {left[0]}, and the wiki is not whole without it")
        _asked(folder, "commit", "--quiet", "--file=-", given=message)
        made = _asked(folder, "rev-parse", "HEAD").strip()
        return Started(True, made) if is_commit(made) else Started(True, why="git made no commit")
    except (OSError, ValueError) as exc:
        return Started(True, why=str(exc))
    finally:
        forget()


def _setting(folder: Path, name: str) -> str:
    return _text(run_git(folder, ["config", "--get", name])).strip()


def _asked(folder: Path, *args: str, given: str | None = None) -> str:
    """What git answers, or ValueError with what it says."""
    done = run_git(folder, list(args), input=None if given is None else given.encode("utf-8"))
    if done.returncode:
        said = done.stderr.decode("utf-8", "replace").strip().splitlines()
        raise ValueError(f"git {args[0]}: {said[-1] if said else f'exit {done.returncode}'}")
    return _text(done)


def _text(done: subprocess.CompletedProcess[Any]) -> str:
    return str(done.stdout.decode("utf-8", "surrogateescape"))
