"""Which repository and branch a piece of code evidence was read from, written `<repository>@<branch>`.

The branch stands in the anchor beside the commit, in `revision`: `branch main`. After it may stand from which commit the lines
were taken over. Every program that reads this format leaves `revision` out of the hash that a review stands on
(domain/row_hash.py); with a key of its own for the branch, an older one would take each reviewed row for a changed one.
No id holds the branch: after a merge the reviews and links of the items hold on.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.repository import repository_in

REVISION = "revision"
_BRANCH, _NEXT = "branch ", "; "  # git allows no space in the name of a branch


def branch_in(anchor: Mapping[str, Any]) -> str:
    """"" when nobody recorded it, and for what is not read from a commit."""
    said = str(anchor.get(REVISION) or "") if anchor.get("commit") else ""
    return said.removeprefix(_BRANCH).partition(_NEXT)[0] if said.startswith(_BRANCH) else ""


def taken_over_in(anchor: Mapping[str, Any]) -> str:
    """What `revision` says beside the branch."""
    said = str(anchor.get(REVISION) or "")
    return said.partition(_NEXT)[2] if said.startswith(_BRANCH) else said


def with_branch(anchor: Mapping[str, Any], branch: str, taken_over: str | None = None) -> dict[str, Any]:
    """`anchor` read from `branch`, "" for one that is not known."""
    note = taken_over_in(anchor) if taken_over is None else taken_over
    said = _NEXT.join(part for part in (_BRANCH + branch if branch else "", note) if part)
    return {**{k: v for k, v in anchor.items() if k != REVISION}, **({REVISION: said} if said else {})}


def repository_names(sources: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Source -> what its repository is called: the end of its address, with more of it where two repositories end alike.

    A source without an address goes by its own name."""
    addresses = {str(s["name"]): str(repository_in(s).get("address") or "").partition("://")[2].split("/") for s in sources}
    known = {tuple(parts) for parts in addresses.values()}

    def called(name: str, parts: list[str]) -> str:
        for size in range(1, len(parts)):
            if sum(list(one[-size:]) == parts[-size:] for one in known) == 1:
                return "/".join(parts[-size:])
        return "/".join(parts) or name

    return {name: called(name, parts) for name, parts in addresses.items()}


def read_from(source: str, anchor: Mapping[str, Any], names: Mapping[str, str]) -> str:
    """`<repository>@<branch>`, the repository alone without a known branch, "" when neither is more than the source says."""
    if not anchor.get("commit"):
        return ""
    name, branch = names.get(source, source), branch_in(anchor)
    return f"{name}@{branch}" if branch else "" if name == source else name
