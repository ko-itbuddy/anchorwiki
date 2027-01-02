"""What the answers of git about the settings of a folder rest on: the files it opens for them, read now.

Git needs two starts to tell which repository a folder lies in and what its settings are. In one command these
answers are used again only while every file below holds the same bytes, so a setting written meanwhile is seen.
Between two commands nothing is kept: git does not name the settings files that it looked for and did not find,
and a system-wide one that is made in between would be missed.
"""

from __future__ import annotations

import os
from pathlib import Path
from gungye_wiki.adapters.system.home_place import config_folder, home_of

_ORIGINS: dict[str, None] = {}  # settings files that git has named in this process, beside those of a repository


def _bytes(file: Path) -> bytes | str:
    """What a file holds; the kind of error where it cannot be read."""
    try:
        return file.read_bytes()
    except (OSError, ValueError) as exc:
        return type(exc).__name__


def _entry(place: Path) -> tuple[int, int, int] | None:
    """Which thing stands there, not when it changed: git writes in its folder all the time."""
    try:
        seen = os.lstat(place)
    except (OSError, ValueError):
        return None
    return seen.st_mode, seen.st_uid, seen.st_ino


def _git_dir(entry: Path) -> Path:
    if entry.is_dir():
        return entry
    said = _bytes(entry)
    named = said.decode("utf-8", "surrogateescape").rstrip("\n") if isinstance(said, bytes) else ""
    return entry.parent / named.removeprefix("gitdir: ")


def _home(env: dict[str, str]) -> Path:
    return home_of(env)


def _of_the_user(env: dict[str, str]) -> list[Path]:
    return [_home(env) / ".gitconfig", Path(env.get("XDG_CONFIG_HOME") or config_folder(_home(env))) / "git/config"]


def proof(cwd: Path, env: dict[str, str]) -> object | None:
    """All that decides what git says in `cwd`; None where no folder above it holds a `.git`."""
    try:
        here = cwd.resolve()
        way: list[object] = [str(here), sorted(env.items())]
        for folder in (here, *here.parents):
            entry = folder / ".git"
            way.append((_entry(folder), found := _entry(entry), _entry(folder / "HEAD")))
            if found is not None:
                break
        else:
            return None
        git_dir = _git_dir(entry)
        pointer = _bytes(git_dir / "commondir")
        common = git_dir / os.fsdecode(pointer).rstrip("\n") if isinstance(pointer, bytes) else git_dir
        files = [git_dir / "HEAD", git_dir / "gitdir", git_dir / "config.worktree", common / "config", *_of_the_user(env), *map(Path, sorted(list(_ORIGINS)))]
        return *way, _bytes(entry), pointer, _entry(git_dir), _entry(common), [(str(file), _bytes(file)) for file in files]
    except (OSError, ValueError, RuntimeError):
        return None


def is_nearest(top: str, cwd: Path) -> bool:
    """Whether git took the first `.git` above `cwd`, which is the one the proof is about. It passes over one that is no repository."""
    here = cwd.resolve()
    return Path(top).resolve() == next((folder for folder in (here, *here.parents) if _entry(folder / ".git") is not None), None)


def all_were_in_the_proof(listed: str, env: dict[str, str]) -> bool:
    """Whether the proof held every file behind the answer of `git config --list --show-scope --show-origin -z`. The settings files of the
    user and the system that it did not hold are part of it from now on, also those that are named and not there yet."""
    parts, named, sure = listed.split("\0"), set(), True
    for scope, origin, entry in zip(parts[::3], parts[1::3], parts[2::3]):
        key, _, value = entry.partition("\n")
        file = origin.removeprefix("file:")
        includes = key.lower().startswith(("include.", "includeif."))
        if scope in ("local", "worktree"):
            sure = sure and not includes
        elif file != origin:
            named.add(file)
            if includes:
                named.add(os.path.join(os.path.dirname(file), value.replace("~", str(_home(env)), 1) if value.startswith("~/") else value))
                sure = sure and not (value.startswith("%") or value.startswith("~") and not value.startswith("~/"))
    fresh = named - _ORIGINS.keys()
    _ORIGINS.update(dict.fromkeys(fresh))
    return sure and not fresh and all(map(os.path.isabs, named))
