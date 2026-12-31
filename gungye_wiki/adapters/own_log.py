"""Which KB holds the work log of this user, which folders have a log of their own, and which clones each log may look into."""

from __future__ import annotations

import hashlib
import json
import os
import re
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field, replace
from datetime import date, time
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.peers import read_list, replace_file
from gungye_wiki.adapters.vcs.push_hook import shared_git_folder
from gungye_wiki.adapters.vcs.trust import make_settings_dir, only_mine, settings_dir
from gungye_wiki.domain.peers import problem_with


@dataclass(frozen=True)
class OwnRepo:
    """A clone that the user named: whose commits are their own, and how its tickets begin."""

    name: str
    folder: str
    emails: tuple[str, ...] = ()
    tickets: tuple[str, ...] = ()


class _Repos:
    repos: tuple[OwnRepo, ...]

    def repo(self, name: str) -> OwnRepo | None:
        return next((r for r in self.repos if r.name == name), None)


@dataclass(frozen=True)
class ApartLog(_Repos):
    """A log of its own for what is done below some folders, such as the work for one company. No other log takes anything from there.

    It is on no list of knowledge bases, so that a question to all of them does not reach it.
    """

    name: str
    kb: str  # its folder
    folders: tuple[str, ...]
    remotes: str = ""
    repos: tuple[OwnRepo, ...] = ()

    def holds(self, place: Path) -> bool:
        return is_below(place, (*self.folders, self.kb))


@dataclass(frozen=True)
class Agreed:
    """The user's yes to the remotes around a log that is not the default one."""

    kb: str  # its folder
    remotes: str


@dataclass(frozen=True)
class OwnLog(_Repos):
    """`kb` is the default log: what names no other log goes there, whatever project it is about."""

    kb: str = ""  # its name on the user's list; "" while there are only logs apart
    remotes: str = ""  # `Remotes.mark` of those that the user agreed to for the default log
    repos: tuple[OwnRepo, ...] = ()
    rest: Mapping[str, Any] = field(default_factory=dict)  # what a later version wrote
    apart: tuple[ApartLog, ...] = ()
    agreed: tuple[Agreed, ...] = ()

    def agreed_to(self, kb_dir: Path, mark: str) -> bool:
        """Whether the user said yes to these remotes for the log in this folder. It holds for that log alone, and whichever one is the default."""
        mine = self.of(kb_dir)
        return mine is not None and mine.remotes == mark or any(one.remotes == mark and _same(Path(one.kb), kb_dir.resolve()) for one in self.agreed)

    def agreeing(self, kb_dir: Path, mark: str) -> OwnLog:
        """With this yes for a log that is not the default one; "" takes it away."""
        folder = kb_dir.resolve()
        others = tuple(one for one in self.agreed if not _same(Path(one.kb), folder))
        return replace(self, agreed=(*others, Agreed(str(folder), mark)) if mark else others)

    def with_default(self, name: str, kb_dir: Path, mark: str) -> OwnLog:
        """With another default log. The yes for the one so far stays with that log."""
        before = next((Path(e.path) for e in read_list() if e.name == self.kb), None) if self.kb not in ("", name) else None
        kept = self.agreeing(before, self.remotes) if before and self.remotes else self
        return replace(kept.agreeing(kb_dir, ""), kb=name, remotes=mark)

    def apart_at(self, place: Path) -> ApartLog | None:
        """The log that alone may take what is done at this place."""
        return next((one for one in self.apart if one.holds(place)), None)

    def of(self, kb_dir: Path) -> OwnLog | ApartLog | None:
        """What is set for the log in this folder; None for one that is none of this user's."""
        folder = kb_dir.resolve()
        if found := next((one for one in self.apart if Path(one.kb).resolve() == folder), None):
            return found
        return self if any(e.name == self.kb and Path(e.path).resolve() == folder for e in read_list()) else None

    def having(self, changed: OwnLog | ApartLog) -> OwnLog:
        if isinstance(changed, OwnLog):
            return changed
        return replace(self, apart=(*(one for one in self.apart if one.name != changed.name), changed))


_KNOWN = ("kb", "remotes", "repos", "apart", "agreed")


@dataclass(frozen=True)
class Remotes:
    """The remotes of the repository that a folder lies in; whoever reads one of them reads the folder."""

    repository: str = ""
    names: tuple[str, ...] = ()
    mark: str = ""  # changes with the repository and with every name and address


def is_below(place: Path, folders: Iterable[str]) -> bool:
    """Whether a place, what a link there leads to, or the clone that it is a worktree of lies in one of these folders, in whatever letters."""
    ways = [place.absolute(), place.resolve()]
    if shared := shared_git_folder(ways[1]):
        ways.append(shared)
    return any(_same(one, Path(folder)) for folder in folders for way in ways for one in (way, *way.parents))


def _same(one: Path, other: Path) -> bool:
    try:
        return one == other or os.path.samefile(one, other)
    except OSError:
        return False


def own_log_file(*, home: Path | None = None, env: Mapping[str, str] | None = None) -> Path:
    """A file of its own: whoever writes `defaults.toml` keeps only the keys that it knows."""
    return settings_dir(home=home, env=env) / "work-log.toml"


def read_own_log(*, home: Path | None = None, env: Mapping[str, str] | None = None) -> OwnLog:
    file = own_log_file(home=home, env=env)
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            raise ValueError(f"{file} can be written by others, so it does not say what you chose: take that right away")
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return OwnLog()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"{file} cannot be read: {exc}") from exc
    kb, remotes, apart = data.get("kb", ""), data.get("remotes", ""), tuple(_apart(one, file) for one in _tables(data, "apart", file))
    if not isinstance(kb, str) or not (kb or apart) or kb and problem_with("name", kb) or not isinstance(remotes, str):
        raise ValueError(f'{file} needs kb = "<name>"; to write it again: uv run scripts/log.py init')
    return OwnLog(kb, remotes, tuple(_repo(r, file) for r in _tables(data, "repos", file)), {k: v for k, v in data.items() if k not in _KNOWN}, apart,
                  tuple(_agreed(one, file) for one in _tables(data, "agreed", file)))


def _tables(data: Mapping[str, Any], key: str, file: Path) -> list[dict[str, Any]]:
    found = data.get(key, [])
    if not isinstance(found, list) or not all(isinstance(one, dict) for one in found):
        raise ValueError(f"{file}: {key} is a list of tables")
    return found


def _repo(one: Mapping[str, Any], file: Path) -> OwnRepo:
    lists = [one.get(key, []) for key in ("emails", "tickets")]
    if not all(isinstance(one.get(key), str) and one[key] for key in ("name", "folder")) or not all(
        isinstance(many, list) and all(isinstance(x, str) for x in many) for many in lists
    ):
        raise ValueError(f'{file}: each of repos needs a name and a folder; emails and tickets are lists of texts')
    return OwnRepo(one["name"], one["folder"], *map(tuple, lists))


def _apart(one: Mapping[str, Any], file: Path) -> ApartLog:
    name, kb, folders, remotes = one.get("name"), one.get("kb"), one.get("folders"), one.get("remotes", "")
    if (not isinstance(name, str) or problem_with("name", name) or not isinstance(kb, str) or not kb or not isinstance(remotes, str)
            or not isinstance(folders, list) or not folders or not all(isinstance(x, str) and x for x in folders)):
        raise ValueError(f"{file}: each of apart needs a name, a kb and folders")
    return ApartLog(name, kb, tuple(folders), remotes, tuple(_repo(r, file) for r in _tables(one, "repos", file)))


def _agreed(one: Mapping[str, Any], file: Path) -> Agreed:
    kb, remotes = one.get("kb"), one.get("remotes")
    if not (isinstance(kb, str) and kb and isinstance(remotes, str) and remotes):
        raise ValueError(f"{file}: each of agreed needs a kb and its remotes")
    return Agreed(kb, remotes)


def _toml(value: Any) -> str:
    if isinstance(value, dict):
        return "{" + ", ".join(f"{json.dumps(k, ensure_ascii=False)} = {_toml(v)}" for k, v in value.items()) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(map(_toml, value)) + "]"
    if isinstance(value, (date, time)):
        return value.isoformat()
    return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")


def write_own_log(new: OwnLog) -> None:
    make_settings_dir()
    lines = ["# The knowledge base of your work log, written by `gye log`."]
    if new.kb:
        lines.append(f"kb = {json.dumps(new.kb)}")
    if new.remotes:
        lines += ["# You agreed to the remotes that its repository had then.", f"remotes = {json.dumps(new.remotes)}"]
    lines += [f"{json.dumps(key, ensure_ascii=False)} = {_toml(value)}" for key, value in new.rest.items()]
    for repo in new.repos:
        lines += ["", "[[repos]]", *(f"{key} = {_toml(getattr(repo, key))}" for key in ("name", "folder", "emails", "tickets"))]
    for yes in new.agreed:
        lines += ["", "# Another log, and the remotes around it that you agreed to.", "[[agreed]]", *(f"{key} = {_toml(value)}" for key, value in asdict(yes).items())]
    for one in new.apart:
        lines += ["", "# What is done below these folders goes into this log and into no other.", "[[apart]]", *(f"{key} = {_toml(value)}" for key, value in asdict(one).items())]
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
