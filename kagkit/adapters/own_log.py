"""Which KB holds the work log of this user, and what they said about a repository around it."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from kagkit.adapters.peers import replace_file
from kagkit.adapters.vcs.push_hook import shared_git_folder
from kagkit.adapters.vcs.trust import make_settings_dir, only_mine, settings_dir
from kagkit.domain.peers import problem_with


@dataclass(frozen=True)
class OwnLog:
    kb: str = ""  # its name on the user's list
    remotes: str = ""  # `Remotes.mark` of those that the user agreed to


@dataclass(frozen=True)
class Remotes:
    """The remotes of the repository that a folder lies in; whoever reads one of them reads the folder."""

    repository: str = ""
    names: tuple[str, ...] = ()
    mark: str = ""  # changes with the repository and with every name and address


def own_log_file() -> Path:
    """A file of its own: 0.3.0 writes `defaults.toml` anew and keeps only what it knows itself."""
    return settings_dir() / "work-log.toml"


def read_own_log() -> OwnLog:
    file = own_log_file()
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            raise ValueError(f"{file} can be written by others, so it does not say what you chose: take that right away")
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return OwnLog()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{file} cannot be read: {exc}") from exc
    kb, remotes = data.get("kb"), data.get("remotes", "")
    if not isinstance(kb, str) or problem_with("name", kb) or not isinstance(remotes, str):
        raise ValueError(f'{file} needs kb = "<name>"; to write it again: uv run scripts/log.py init')
    return OwnLog(kb, remotes)


def write_own_log(new: OwnLog) -> None:
    make_settings_dir()
    lines = ["# The knowledge base of your work log, written by `anc log init`.", f"kb = {json.dumps(new.kb)}"]
    if new.remotes:
        lines += ["# You agreed to the remotes that its repository had then.", f"remotes = {json.dumps(new.remotes)}"]
    replace_file(own_log_file(), "\n".join(lines) + "\n", mode=0o600)


def remotes_around(folder: Path) -> Remotes:
    """Read without git, so that the index needs none. A file that the settings include is not followed: it counts as a remote."""
    shared = shared_git_folder(folder)
    if shared is None:
        return Remotes()
    names: list[str] = []
    said: list[str] = []
    inside = False
    for file in ("config", "config.worktree"):
        try:
            text = (shared / file).read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for line in map(str.strip, text.splitlines()):
            if line.startswith("["):
                remote, include = re.match(r'\[\s*remote\s+"(.*)"\s*\]', line, re.IGNORECASE), re.match(r"\[\s*include", line, re.IGNORECASE)
                inside = bool(remote or include)
                names += [remote[1]] if remote else ["one that an included file may name"] if include else []
            if inside:
                said.append(line)
    if not names:
        return Remotes(str(shared))
    mark = hashlib.sha256("\n".join([os.path.normcase(shared), *said]).encode("utf-8", "surrogatepass")).hexdigest()
    return Remotes(str(shared), tuple(dict.fromkeys(names)), mark)
