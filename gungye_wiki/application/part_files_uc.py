"""The parts of a reading as files, for a reader that has no command to run.

They hold text of the originals, so they lie in the `.state` folder of the knowledge base: only this user can read them
and git ignores them. They go when the marks come back. A reading that nobody ended goes with the next question.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta, timezone

from gungye_wiki.ports.protocols import Clock, WorkspaceFS

FOLDER = (".state", "reading")
KEEP = timedelta(hours=6)  # of a reading that nobody ended
_WHEN = "%Y%m%dT%H%M%SZ"
_NAME = re.compile(r"(\d{8}T\d{6}Z)-([0-9a-f]{10})")


def _readings(fs: WorkspaceFS, kb_dir: str) -> dict[str, tuple[datetime, str]]:
    """The folder of each reading that has files, with its time and its id."""
    root = fs.join_path(kb_dir, *FOLDER)
    found = {}
    for path in fs.list_files(root) if fs.is_dir(root) else ():
        for name in path[len(root):].replace("\\", "/").split("/"):
            if m := _NAME.fullmatch(name):
                found[fs.join_path(root, name)] = (datetime.strptime(m[1], _WHEN).replace(tzinfo=timezone.utc), m[2])
                break
    return found


def _whole(text: str) -> Callable[[str], str]:
    """What makes a file hold this text, whatever it held."""
    return lambda _: text + "\n"


def write_parts(fs: WorkspaceFS, clock: Clock, kb_dir: str, reading: str, texts: Sequence[str]) -> list[str]:
    """One file for each part, in their order. Files of the same reading that lie there already are replaced."""
    remove_parts(fs, kb_dir, reading)
    root = fs.join_path(kb_dir, *FOLDER)
    fs.change_private(fs.join_path(root, ".gitignore"), lambda _: "*\n")
    folder = fs.join_path(root, f"{clock.now().astimezone(timezone.utc).strftime(_WHEN)}-{reading}")
    paths = [fs.join_path(folder, f"part-{n}.txt") for n in range(1, len(texts) + 1)]
    try:
        for path, text in zip(paths, texts, strict=True):
            fs.change_private(path, _whole(text))
    except BaseException:
        fs.remove_tree(folder)
        raise
    return paths


def remove_parts(fs: WorkspaceFS, kb_dir: str, reading: str) -> None:
    for folder, (_, name) in _readings(fs, kb_dir).items():
        if name == reading:
            fs.remove_tree(folder)


def remove_old_parts(fs: WorkspaceFS, clock: Clock, kb_dir: str) -> None:
    for folder, (when, _) in _readings(fs, kb_dir).items():
        if clock.now() - when > KEEP:
            fs.remove_tree(folder)
