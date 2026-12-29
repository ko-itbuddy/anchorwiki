"""Files that really lie in a folder. A folder from someone else can hold links to files of the user."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

from kagkit.adapters.system.any_link import is_link
from kagkit.adapters.vcs.trust import Question, how_to_accept, is_trusted, shown, spelled

_TOLD: set[Path] = set()
KB_FOLDERS = ("dumps", "snapshots", ".state", "kb.db")  # what the program reads and writes in a KB


def is_inside(base: Path, path: Path) -> bool:
    return path.resolve().is_relative_to(base.resolve())


def _resolves_inside(real: Path, candidate: Path) -> bool:
    try:
        return candidate.resolve().is_relative_to(real)
    except (OSError, RuntimeError):
        return False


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
        elif folders[folder]:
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
