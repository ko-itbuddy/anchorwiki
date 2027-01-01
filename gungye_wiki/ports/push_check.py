"""What the check of a push needs from outside."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Collection, Mapping, Protocol

from gungye_wiki.domain.publicity import Seen


NO_ID = "-"  # a KB that states no id goes by this and its folder; alone, in an older line, it is any such KB


@dataclass(frozen=True)
class PushedKB:
    folder: str  # in the repository, "" = its top
    config: dict[str, Any] | None  # its kb.toml in that commit, None when it cannot be read


class Publicity(Protocol):
    def ask(self, address: str) -> Seen:
        """What the server says to someone without a login."""
        ...


class NotSeen(Exception):
    """What is pushed could not be looked at. `line`: how the user accepts the settings that are in the way, "" = it is not that."""

    def __init__(self, why: str, line: str = "") -> None:
        super().__init__(why)
        self.line = line


class PushedTrees(Protocol):
    def kbs(self, pushed: list[str]) -> list[PushedKB]:
        """The knowledge bases in these commits, tags or trees. Raises only NotSeen."""
        ...


class PushHook(Protocol):
    """The hook file in the repository of a KB."""

    repository: str  # the git folder all worktrees share, "" = the KB lies in no repository

    def state(self) -> str:
        """`there`, `legacy` (an unchanged old hook), `missing`, `companion` (a linked but missing helper), or `foreign`."""
        ...

    def put(self) -> None:
        """Write our file, or renew it; never another's."""
        ...

    def take_out(self) -> bool:
        """Whether a file of ours was there."""
        ...

    def kbs(self) -> Mapping[str, str]:
        """The KBs in this checkout: id (or `NO_ID` and its folder) and folder."""
        ...

    def push_addresses(self) -> list[str]:
        """Where `git push` can bring this repository, as its settings say."""
        ...


class PushAnswers(Protocol):
    """What a person answered on this computer."""

    def is_not_public(self, address: str) -> bool: ...
    def say_not_public(self, address: str) -> None: ...
    def is_off(self) -> bool:
        """Whether a person switched the check off for all of this computer."""
        ...

    def off_for(self, repository: str) -> frozenset[str]:
        """The ids of the KBs that a person switched it off for in the repository at this place."""
        ...

    def set_off(self, off: bool, repository: str = "", kbs: Collection[str] = ()) -> None: ...
