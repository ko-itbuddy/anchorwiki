"""Which AI session wrote a row, and which one reviewed it last.

It stands behind the hash of the content in `said`, in the line of `row_time` that the row has anyway: `<content>`, `<content>.<writer>` or
`<content>.<writer>.<reviewer>`. So it belongs to that content, and the line of a row that a program wrote is no longer for it. What is not
known is not there, and without a writer no reviewer is kept: there is nothing to compare it with. It is a hint for people and no
evidence: anybody can set the number that a session has.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import Rows, says_person
from gungye_wiki.domain.signs import is_hex

SESSIONS = frozenset({"sqldump-5", "sqldump-6"})  # the formats whose files tell it
_LENGTH = 12
Who = tuple[str, str]  # writer, reviewer: "" where unknown
NOBODY: Who = ("", "")


def sealed(wiki: str, session: str) -> str:
    """What is stored of a session. The id of the wiki is in it, so nobody can follow a session from one wiki to another."""
    return hashlib.sha256(f"{wiki}\n{session}".encode("utf-8")).hexdigest()[:_LENGTH] if wiki and session else ""


def content_of(said: str | None) -> str | None:
    return said.partition(".")[0] if said else said


def who_of(said: str | None) -> Who:
    _, writer, reviewer = [*(said or "").split("."), "", ""][:3]
    return writer, reviewer


def with_who(content: str | None, who: Who) -> str | None:
    writer, reviewer = who
    return ".".join(part for part in (content, writer, reviewer) if part) if content and writer else content


def is_who(said: str) -> bool:
    """Whether what stands behind the content is one session or two."""
    parts = said.split(".")
    return len(parts) <= 2 and all(is_hex(part, _LENGTH) for part in parts)


def agreed(some: Iterable[Who]) -> Who:
    """What the lines of one content say together. Two branches can name two sessions: then nobody knows which one was last."""
    said = list(some)

    def one(at: int) -> str:
        found = {who[at] for who in said} - {""}
        return found.pop() if len(found) == 1 else ""

    return one(0), one(1)


def reviewed_now(stored: Rows, new: Rows, session: str) -> dict[str, str]:
    """Row key -> the session of the last review that this write brings; "" for one of a person."""
    had = {(r["row_key"], r["round"]) for r in stored.table("review")}
    came = [r for r in new.table("review") if (r["row_key"], r["round"]) not in had]
    return {str(r["row_key"]): "" if says_person(r["reviewer_checklist_version"]) else session for r in sorted(came, key=lambda r: int(r["round"]))}


def writer_of(row: Mapping[str, Any], session: str) -> Who:
    return (session, "") if row.get("origin") == "agent" else NOBODY
