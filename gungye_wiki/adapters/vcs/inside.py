"""Files that really lie in a folder. A folder from someone else can hold links to files of the user."""

from __future__ import annotations

import os
import sys
from collections.abc import Iterable, Iterator
from os.path import isdir, isfile, lexists
from pathlib import Path

from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.adapters.system.may_open import can_list
from gungye_wiki.adapters.vcs.trust import Question, how_to_accept, is_trusted, shown, spelled
from gungye_wiki.domain.model import unsafe_relpath
from gungye_wiki.domain.stand_in import is_annex_pointer, names_annex_content, of_this_repository

_TOLD: set[Path] = set()
KB_FOLDERS = ("dumps", "snapshots", ".state", "kb.db")  # what the program reads and writes in a KB


def is_inside(base: Path, path: Path) -> bool:
    return path.resolve().is_relative_to(base.resolve())


def source_file_name(location: str, file: str, *, fallback: bool = False) -> str:
    """A real source-relative name. A missing file can keep its name only under plain folders."""
    try:
        base = Path(location).resolve(strict=True)
        if isfile(base):
            return base.name if not file or file == base.name else ""
        if not file or unsafe_relpath(file):
            return ""
        path = base / file
        for parent in path.parents:
            if parent == base:
                break
            if is_link(parent) or (lexists(parent) and (not isdir(parent) or not can_list(parent) or not is_inside(base, parent))):
                return ""
        if is_link(path) or lexists(path):
            if fallback and is_link(path):
                return ""
            return path.resolve(strict=True).relative_to(base).as_posix() if isfile(path) and is_inside(base, path) else ""
        try:
            path.lstat()
        except FileNotFoundError:
            return file
    except (OSError, RuntimeError, ValueError):
        pass
    return ""


def _resolves_inside(real: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(real)
    except (OSError, RuntimeError):
        return False


def annex_link_target(path: Path) -> str:
    """Where a link of git-annex without its content points, "" for every other path."""
    if not path.is_symlink() or path.exists():
        return ""
    try:
        target = os.readlink(path)
    except OSError:
        return ""
    return target if is_annex_pointer(target) else ""


def annex_stand_in(path: Path) -> str:
    """The link target or pointer line of git-annex that lies where the file should, "" for every other path."""
    if path.is_symlink():
        return annex_link_target(path)
    try:
        with path.open("rb") as stream:
            start = stream.read(4097)
    except OSError:
        return ""
    text = start.decode("utf-8", "replace")
    return text if len(start) <= 4096 and is_annex_pointer(text) else ""


def annex_clone(folder: Path) -> bool | None:
    """Whether the clone that holds `folder` is one of git-annex; None when it is in no clone."""
    for place in (folder, *folder.parents):
        common = place / ".git"
        if not common.exists():
            continue
        try:
            if common.is_file():  # a worktree
                common = place / common.read_text(encoding="utf-8").partition("gitdir:")[2].strip()
                if (common / "commondir").is_file():
                    common = common / (common / "commondir").read_text(encoding="utf-8").strip()
            if (common / "annex" / "objects").is_dir() or (common / "refs" / "heads" / "git-annex").is_file():
                return True
            if any((remote / "git-annex").is_file() for remote in (common / "refs" / "remotes").glob("*")):
                return True
            packed = common / "packed-refs"
            return packed.is_file() and any(line.endswith("/git-annex") for line in packed.read_text(encoding="utf-8").splitlines())
        except (OSError, UnicodeDecodeError):
            return False
    return None


def honoured_stand_in(folder: Path, stand_in: str) -> bool:
    """Whether a stand-in may be what git-annex left: a key, and in a clone that of git-annex and of this repository."""
    if not names_annex_content(stand_in):
        return False
    annex = annex_clone(folder.resolve())
    return annex is None or annex and of_this_repository(stand_in)


def inside(base: Path, paths: Iterable[Path]) -> Iterator[Path]:
    """The paths below the folder `base` that do not lead out of it when links are followed."""
    try:
        real = base.resolve()
    except (OSError, RuntimeError):
        return
    folders: dict[Path, bool] = {}
    left_out: list[str] = []
    for path in paths:
        folder = path.parent
        if folder not in folders:
            folders[folder] = _resolves_inside(real, folder)
        if folders[folder] and (not is_link(path) or _resolves_inside(real, path)):
            yield path
        elif folders[folder] and not annex_link_target(path):  # that one is named where its content is asked for
            left_out.append(shown(path.relative_to(base)))
    if left_out and real not in _TOLD:
        _TOLD.add(real)
        print(
            f"WARN {len(left_out)} link(s) in {shown(base)} lead out of it and were not read "
            f"({', '.join(left_out[:3])}); register the folder they point to with add_source.py",
            file=sys.stderr,
        )


def in_same_repository(kb_dir: Path, place: str) -> bool:
    """Whether a folder or file lies in the KB or in its repository. By the files alone: no git is started."""
    def top(path: Path) -> Path | None:
        return next((folder for folder in (path, *path.parents) if (folder / ".git").exists()), None)

    real = Path(place)
    try:
        if not real.exists():  # also an address of the web
            return False
    except OSError:  # a folder above is closed
        return False
    kb, real = kb_dir.resolve(), real.resolve()
    return is_inside(kb, real) or (repository := top(kb)) is not None and top(real) == repository


def refuse_link_out(base: Path, target: Path) -> None:
    """Before writing `target`: neither it nor a folder between it and `base` may be a link away."""
    if is_link(target) or not is_inside(base, target.parent):
        raise ValueError(f"{shown(target)} is a link or lies behind one; not writing to what it points at")


def refuse_kb_link(kb_dir: Path, name: str) -> None:
    """A folder of the KB may lie elsewhere only when the user accepted where."""
    if asked := kb_link_question(kb_dir, name):
        raise ValueError(f"{asked.why}\n{how_to_accept(kb_dir)}")


def kb_link_question(kb_dir: Path, name: str) -> Question | None:
    kb, place = kb_dir.resolve(), kb_dir / name
    fact = (f"{name} leads to {place.resolve()}",)
    if is_inside(kb, place) or is_trusted(kb, fact):
        return None
    return Question(kb, fact, f"{spelled(place)} is a link that leads out of the knowledge base, to {spelled(place.resolve())}.")


def write_unit(folder: str | Path, name: str, text: str) -> None:
    base = Path(folder)
    base.mkdir(parents=True, exist_ok=True)
    refuse_link_out(base, base / name)
    (base / name).write_text(text, encoding="utf-8", newline="\n")
