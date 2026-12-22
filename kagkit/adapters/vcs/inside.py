"""Files that really lie in a folder. A folder from someone else can hold links to files of the user."""

from __future__ import annotations

import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

from kagkit.adapters.vcs.trust import Question, command_to_accept, how_to_trust, is_trusted, shown

_TOLD: set[Path] = set()
KB_FOLDERS = ("dumps", "snapshots", ".state", "kb.db")  # what the program reads and writes in a KB


def is_inside(base: Path, path: Path) -> bool:
    return path.resolve().is_relative_to(base.resolve())


def inside(base: Path, paths: Iterable[Path]) -> Iterator[Path]:
    """The paths below the folder `base` that do not lead out of it when links are followed."""
    real = base.resolve()
    folders: dict[Path, bool] = {}
    left_out: list[str] = []
    for path in paths:
        folder = path.parent
        if folder not in folders:
            folders[folder] = folder.resolve().is_relative_to(real)
        if folders[folder] and (not path.is_symlink() or path.resolve().is_relative_to(real)):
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


def refuse_link_out(base: Path, target: Path) -> None:
    """Before writing `target`: neither it nor a folder between it and `base` may be a link away."""
    if target.is_symlink() or not is_inside(base, target.parent):
        raise ValueError(f"{shown(target)} is a link or lies behind one; not writing to what it points at")


def refuse_kb_link(kb_dir: Path, name: str) -> None:
    """A folder of the KB may lie elsewhere only when the user accepted where."""
    if asked := kb_link_question(kb_dir, name):
        raise ValueError(
            f"{asked.why} Run this yourself in a terminal window, it asks yes or no:\n  {command_to_accept(kb_dir)}\n"
            f"{how_to_trust(asked.folder, asked.facts)}"
        )


def kb_link_question(kb_dir: Path, name: str) -> Question | None:
    kb, place = kb_dir.resolve(), kb_dir / name
    fact = (f"{name} leads to {place.resolve()}",)
    if is_inside(kb, place) or is_trusted(kb, fact):
        return None
    return Question(kb, fact, f"{shown(place)} is a link that leads out of the knowledge base, to {shown(place.resolve())}.")


def write_unit(folder: str | Path, name: str, text: str) -> None:
    base = Path(folder)
    base.mkdir(parents=True, exist_ok=True)
    refuse_link_out(base, base / name)
    (base / name).write_text(text, encoding="utf-8", newline="\n")
