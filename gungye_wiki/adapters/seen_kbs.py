"""Where KBs were seen on this computer: a list of places to look at, never a permission.

Every command notes the KB it runs in and looks at the folders beside its repository. Folders further
away are searched only after a person said yes to them once. Anyone can copy the name and the id of a
KB, so what is noted here is shown to the user and nothing else: no name is resolved from it, no rule
about private KBs reads it, and git is never started for it. Losing it costs a look, no more.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import time
import tomllib
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import TextIO

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.peers import replace_file
from gungye_wiki.adapters.system.home_place import holds_home
from gungye_wiki.adapters.system.names_here import one_name
from gungye_wiki.adapters.system.owner import belongs_to_me
from gungye_wiki.adapters.system.passing_places import is_temporary
from gungye_wiki.adapters.vcs.trust import make_settings_dir, only_mine, settings_dir
from gungye_wiki.adapters.codec.on_disk import files_in
from gungye_wiki.domain.links import stored_address
from gungye_wiki.domain.peers import Identity, identity_of
from gungye_wiki.domain.signs import is_commit

RAN, FOUND, BESIDE = "ran", "found", "beside"  # a command ran in it, a search met it, it lies beside such a one
_FRESH = 24 * 3600  # a note is written again, and the folders beside looked at, once a day
_SEARCH_AGAIN = 3600
_MOST_BESIDE, _DEEPEST = 300, 5
_LARGEST = 1_000_000
_MOST_REFS = 20_000_000  # `packed-refs` has a line for each branch and tag
_NOT_INTO = frozenset({"node_modules", "venv", "build", "dist", "target", "vendor", "__pycache__", "Library", "AppData"})
_PROBLEMS = (OSError, ValueError, RecursionError)


@dataclass(frozen=True)
class SeenKB:
    path: str
    id: str
    name: str
    visibility: str
    how: str
    when: int


def _folder() -> Path:
    return default_cache_dir() / "seen"


def _make_folder() -> None:
    """The cache folder above it too: `parents=True` leaves that one to the umask, and the other caches
    refuse a folder that others can write."""
    folder = _folder()
    folder.parent.parent.mkdir(parents=True, exist_ok=True)
    for place in (folder.parent, folder):
        place.mkdir(mode=0o700, exist_ok=True)


def _file(kb: Path) -> Path:
    return _folder() / f"{hashlib.sha256(os.fsencode(kb)).hexdigest()[:32]}.json"


def _who(kb: Path) -> Identity | None:
    """What `kb.toml` says now; None = no KB here, or one that is not to be noted."""
    try:
        info = (kb / "kb.toml").lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > _LARGEST:
            return None
        data = tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))
    except _PROBLEMS:
        return None
    who = identity_of(data.get("kb"))
    return who if who.id and data.get("cache") != "null" else None  # "null": this KB leaves nothing on the computer


def _read(file: Path) -> SeenKB | None:
    try:
        seen = SeenKB(**json.loads(file.read_text(encoding="utf-8")))
        fine = all(isinstance(getattr(seen, key), str) for key in ("path", "id", "name", "visibility", "how")) and isinstance(seen.when, int)
        return seen if fine and os.path.isabs(seen.path) and _file(Path(seen.path)) == file else None
    except (*_PROBLEMS, TypeError):
        return None


def _write(kb: Path, who: Identity, how: str) -> None:
    replace_file(_file(kb), json.dumps(asdict(SeenKB(str(kb), who.id, who.name, who.visibility, how, int(time.time())))), mode=0o600)


def _usable() -> bool:
    try:
        return only_mine(_folder())
    except OSError:
        return False


def _note(kb: Path, how: str) -> bool:
    """Whether something new was written."""
    who = _who(kb)
    if who is None or not str(kb).isprintable() or is_temporary(kb):
        return False
    old = _read(_file(kb))
    if old and (old.id, old.name, old.visibility) == (who.id, who.name, who.visibility):
        if how != RAN and old.how == RAN or old.how == how and 0 <= time.time() - old.when < _FRESH:
            return False
    _write(kb, who, how)
    return True


def note(kb_dir: Path) -> None:
    """A command runs in this KB. Never ends the command, and says nothing."""
    try:
        kb = kb_dir.resolve()
        if not (kb / "kb.toml").is_file():
            return
        _make_folder()
        if _usable() and _note(kb, RAN):
            project = kb.parent if kb.name == "kb" else kb  # where no repository says how far it goes
            top = next((place for place in (kb, *kb.parents) if (place / ".git").exists()), project)
            for found in _beside(top):
                _note(found, BESIDE)
    except _PROBLEMS:
        pass


def _kbs_in(folder: Path) -> list[Path]:
    return [kb for kb in (folder, folder / "kb") if not is_link(kb) and _who(kb)]


def _folders_in(folder: Path, most: int | None = None) -> Iterator[Path]:
    """The user's own folders in it, on the same disk; no links, nothing hidden."""
    disk = folder.stat().st_dev
    with os.scandir(folder) as entries:
        for count, entry in enumerate(entries):
            if count == most:
                return
            if entry.name.startswith(".") or entry.name in _NOT_INTO or is_link(entry) or not entry.is_dir(follow_symlinks=False):
                continue
            info = os.stat(entry.path, follow_symlinks=False)  # on Windows the one of `entry` names no disk
            if info.st_dev == disk and belongs_to_me(info):
                yield Path(entry.path)


def _beside(top: Path) -> Iterator[Path]:
    """Not when they lie in the home folder or above it: Documents, Desktop and other people's folders are there."""
    if holds_home(top.parent):
        return
    for folder in _folders_in(top.parent, _MOST_BESIDE):
        if folder != top:
            yield from _kbs_in(folder)


def seen() -> list[SeenKB]:
    """Each place is read again before it is named: what is gone goes, another KB there is noted as that one."""
    if not _usable():
        return []
    found = []
    for file in sorted(_folder().glob("*.json")):
        try:
            entry = _read(file)
            who = _who(Path(entry.path)) if entry else None
            if entry is None or who is None:
                file.unlink()
                continue
            if (who.id, who.name, who.visibility) != (entry.id, entry.name, entry.visibility):
                _write(Path(entry.path), who, entry.how)
            found.append(SeenKB(entry.path, who.id, who.name, who.visibility, entry.how, entry.when))
        except OSError:
            continue
    return sorted(found, key=lambda kb: (kb.name, kb.id, kb.path))


# --- Folders that a person allowed to be searched ---


def search_file() -> Path:
    return settings_dir() / "search-folders.txt"


def search_folders() -> list[str]:
    """What others can write to is not the answer of this user."""
    file = search_file()
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            return []
        return [line for line in file.read_text(encoding="utf-8").splitlines() if os.path.isabs(line)]
    except (OSError, UnicodeDecodeError):
        return []


def set_search_folders(folders: list[str]) -> None:
    file = search_file()
    make_settings_dir()
    replace_file(file, "".join(f"{folder}\n" for folder in folders), mode=0o600)


def search(seconds: float = 10.0) -> bool:
    """Look through the allowed folders. False = the time was over before the end."""
    end = time.monotonic() + seconds
    _make_folder()
    if not _usable():
        raise ValueError(f"{_folder()} can be written by others: take that right away")
    (_folder() / "searched").touch(mode=0o600)
    # By depth, so that a short time shows the near ones.
    level = [Path(folder) for folder in search_folders()]
    for depth in range(_DEEPEST + 1):
        below: list[Path] = []
        for folder in level:
            if time.monotonic() >= end:  # the clock of Windows stands still for up to 16 ms
                return False
            try:
                if kbs := _kbs_in(folder):
                    for kb in kbs:
                        _note(kb, FOUND)
                if folder not in kbs and depth < _DEEPEST:
                    below += [place for place in _folders_in(folder) if place not in kbs]
            except OSError:
                continue  # a folder that may not be read
        level = below
    return True


def seen_or_searched() -> list[SeenKB]:
    """For a question after a KB that is not where it should be: the allowed folders are looked through again, once an hour."""
    try:
        try:
            old = time.time() - (_folder() / "searched").stat().st_mtime > _SEARCH_AGAIN
        except FileNotFoundError:
            old = True
        if old and search_folders():
            search(3.0)
        return seen()
    except _PROBLEMS:
        return []


# --- What tells copies apart ---


def _repository(kb: Path) -> tuple[Path, Path, Path]:
    """Its top, the git folder of this checkout, and the one that all its worktrees share."""
    top = next(place for place in (kb, *kb.parents) if (place / ".git").exists())
    git = shared = top / ".git"
    if git.is_file():
        git = shared = (top / _first_line(git).removeprefix("gitdir: ")).resolve()
        if (git / "commondir").is_file():
            shared = (git / _first_line(git / "commondir")).resolve()
    return top, git, shared


def places_of(path: Path) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """Where a folder or file is, for comparing what two sources read: on this computer, links followed, and in its repository,
    which a clone, its worktrees and another clone of the same address name alike. Read from files; no git runs, nothing is asked."""

    def parts(of: Path) -> tuple[str, ...]:
        return tuple(map(one_name, of.parts))

    real = Path(os.path.realpath(path))
    found = [("", parts(real))]
    try:
        top, _, shared = _repository(real if real.is_dir() else real.parent)
    except (*_PROBLEMS, StopIteration):
        return tuple(found)
    try:
        with _ordinary(shared / "config") as config:
            url = _origin(config.read())
    except _PROBLEMS:
        url = ""
    space = stored_address(url).casefold() or "/".join(parts(shared))
    found.append((space, parts(real.relative_to(top))))
    return tuple(found)


def repository_of(kb: Path) -> tuple[str, str | None]:
    """(where the repository of a KB can be fetched, the folder of the KB in it or None without a repository), read from files.

    The address is "" when there is none or it is of no use to others, such as a folder of this computer.
    """
    try:
        top, _, shared = _repository(kb.resolve())
    except (*_PROBLEMS, StopIteration):
        return "", None
    folder = kb.resolve().relative_to(top).as_posix()
    try:
        with _ordinary(shared / "config") as config:
            url = _origin(config.read())
    except _PROBLEMS:
        url = ""
    return stored_address(url), "" if folder == "." else folder


_SECTION = re.compile(r"\s*\[(.*?)\]\s*(?:[;#].*)?")
_URL_LINE = re.compile(r"""\s*url\s*=\s*(?:"([^"\\]*)"|([^"\\;#]*?))\s*(?:[;#].*)?""", re.IGNORECASE)


def _origin(config: str) -> str:
    """The first address of `origin`. A way of writing it that is not read here gives none."""
    inside = goes_on = False
    for line in config.splitlines():
        goes_on, continued = line.endswith("\\"), goes_on
        if continued:
            continue
        if line.lstrip().startswith("["):
            section = _SECTION.fullmatch(line)
            inside = section is not None and re.fullmatch(r'(?i:remote)\s+"origin"', section[1]) is not None
        elif inside and "=" in line and line.partition("=")[0].strip().lower() == "url":
            found = _URL_LINE.fullmatch(line)
            return (found[1] or found[2] or "") if found else ""
    return ""


def commit_of(kb: Path) -> str:
    """The commit that is checked out, read from files; "" when it cannot be told."""
    try:
        _, git, shared = _repository(kb)
        head = _first_line(git / "HEAD")
        if ref := head.removeprefix("ref: ") if head.startswith("ref: refs/") else "":
            if ".." in ref:
                return ""
            if (shared / ref).is_file():
                head = _first_line(shared / ref)
            else:
                with _ordinary(shared / "packed-refs", _MOST_REFS) as packed:
                    head = next(line.split()[0] for line in packed.read().splitlines() if line.endswith(f" {ref}"))
        return head if is_commit(head) else ""
    except (*_PROBLEMS, StopIteration, IndexError):
        return ""


def _ordinary(file: Path, most: int = _LARGEST) -> TextIO:
    """A file of a repository that may be a stranger's, opened to be read. ValueError for a pipe or a device,
    which could keep us waiting for ever, and for one that is too large."""
    opened = os.open(file, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))  # opening a pipe waits too, without this
    info = os.fstat(opened)
    if not stat.S_ISREG(info.st_mode) or info.st_size > most:
        os.close(opened)
        raise ValueError(f"{file.name} is no ordinary file, or too large")
    return os.fdopen(opened, encoding="utf-8")


def _first_line(file: Path) -> str:
    with _ordinary(file) as text:
        return text.readline(4096).rstrip("\r\n")


def changed_at(kb: Path) -> float | None:
    """When the newest dump file was written here."""
    try:
        return max((path.stat().st_mtime for path in files_in(kb / "dumps").values()), default=None)
    except (OSError, ValueError):
        return None
