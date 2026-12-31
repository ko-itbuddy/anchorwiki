"""The cited files as they stand on the branch that runs, from what is cloned on this computer."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Collection, Mapping

Ask = tuple[str, str, str]  # (folder of the source, name of the running branch, path below the folder)


@dataclass(frozen=True)
class OnBranch:
    against: str = ""  # what was compared with: `origin/main@1a2b3c4`
    blob: str = ""  # the content id of the file there, "" when it is not there
    text: str | None = None  # None: not there, or not text
    untold: str = ""  # why nobody can say


FilesOnBranch = Callable[[Collection[Ask]], Mapping[Ask, OnBranch]]
