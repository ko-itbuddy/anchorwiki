"""Everything a KB needs that only the user of this machine can accept, found before anything is fetched."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from kagkit.adapters.vcs.git_env import question_about
from kagkit.adapters.vcs.inside import KB_FOLDERS, kb_link_question
from kagkit.adapters.vcs.trust import Question, command_to_accept, may_read, outside_fact, shown, trust_file


def linked_folders(kb_dir: Path) -> list[Question]:
    """Folders of the KB that lie elsewhere. Until they are accepted nothing in the KB is read."""
    return [q for name in KB_FOLDERS if (q := kb_link_question(kb_dir, name))]


def open_questions(kb_dir: Path, sources: Iterable[Path], packs: Iterable[Path] = (), git: bool = True) -> list[Question]:
    """Each once. Only settings are read here: git starts nothing for them, and no server is asked."""
    kb, sources = kb_dir.resolve(), list(sources)
    found = [_outside(kb, place) for place in (*packs, *sources)]
    if git:
        found += [question_about(_folder(place)) for place in (kb, *sources)]
    return list({(q.folder, q.facts): q for q in found if q}.values())


def _outside(kb: Path, place: Path) -> Question | None:
    if may_read(kb, place):
        return None
    real, named = place.resolve(), Path(os.path.abspath(place))
    link = f" (the knowledge base says {shown(named, 400)}, which leads there)" if named != real else ""
    return Question(real, tuple(outside_fact(kb)), (
        f"the knowledge base names places outside its own repository: {shown(real, 400)}{link}. Its text is copied into "
        "the knowledge base. If someone else gave you the knowledge base, look at the folder first."
    ))


def _folder(place: Path) -> Path:
    place = place.resolve()
    while not place.is_dir():
        place = place.parent
    return place


def refusal(kb_dir: Path, questions: Sequence[Question]) -> str:
    """One message for all of them: the command first, the lines to paste second."""
    many = "1 thing" if len(questions) == 1 else f"{len(questions)} things"
    return "\n".join((
        f"the knowledge base {shown(kb_dir.resolve(), 400)} needs {many} that you have not accepted on this machine yet. "
        "Nothing was fetched.",
        "Run this yourself in a terminal window. It shows each one and asks yes or no:",
        f"  {command_to_accept(kb_dir)}",
        f"Or add the line below each one you accept to {trust_file()} yourself:",
        *(f"- {q.why}\n  {q.line or q.UNSHOWABLE}" for q in questions),
    ))
