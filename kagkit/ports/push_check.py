"""What the check of a push needs from outside."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from kagkit.domain.publicity import Seen


@dataclass(frozen=True)
class PushedKB:
    folder: str  # in the repository, "" = its top
    config: dict[str, Any] | None  # its kb.toml in that commit, None when it cannot be read


class Publicity(Protocol):
    def ask(self, address: str) -> Seen:
        """What the server says to someone without a login."""
        ...


class PushedTrees(Protocol):
    def kbs(self, commit: str) -> list[PushedKB]:
        """The knowledge bases in the tree of a commit."""
        ...


class PushHook(Protocol):
    """The hook file in the repository of a KB."""

    repository: str  # the git folder all worktrees share, "" = the KB lies in no repository

    def state(self) -> str:
        """`there`, `missing`, or `foreign`: another hook is in its place and does not start ours."""
        ...

    def put(self) -> None:
        """Write our file, or renew it; never another's."""
        ...

    def take_out(self) -> bool:
        """Whether a file of ours was there."""
        ...

    def push_addresses(self) -> list[str]:
        """Where `git push` can bring this repository, as its settings say."""
        ...


class PushAnswers(Protocol):
    """What a person answered on this computer."""

    def is_not_public(self, address: str) -> bool: ...
    def say_not_public(self, address: str) -> None: ...
    def is_off(self, repository: str) -> bool: ...
    def set_off(self, repository: str, off: bool) -> None: ...
