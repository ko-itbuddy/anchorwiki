"""Whether an AI may confirm a line of the work log that an AI wrote: only one of another session, and both have to be known."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from gungye_wiki.domain.log_lines import PERSON, TYPES
from gungye_wiki.domain.model import TOOL_CHECKED, Rows
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.who_wrote import is_who

_TIES = ("follows", "corrects")  # how a line that ends or corrects another one is tied to it


def is_line(table: str, row: Mapping[str, Any]) -> bool:
    return table == "node" and row["type"] in TYPES and row["origin"] == "extract" and str(row["id"]).startswith("log.")


def sessions_in(said: object) -> frozenset[str]:
    """Those of the sessions named in a line that the program itself wrote there."""
    return frozenset(name for part in str(said or "").split(",") if is_who(name := part.strip()))


def writers_of(rows: Rows, line: Mapping[str, Any], evidence: Collection[Mapping[str, Any]]) -> frozenset[str] | None:
    """The AI sessions behind what this row says: of its own line, and of the one that ended or corrected it. None: not known of all."""
    cited = sorted(evidence, key=lambda e: int(e["seq"]))
    lines = [line]
    if later := {e["anchor_json"] for e in cited[1:]}:
        tied = {f"node:{e['src']}" for e in rows.table("edge") if e["dst"] == line["id"] and e["rel"] in _TIES}
        keys = {e["row_key"] for e in rows.table("evidence") if e["row_key"] in tied and e["anchor_json"] in later}
        if not keys:
            return None
        lines += [n for n in rows.table("node") if f"node:{n['id']}" in keys]
    found: frozenset[str] = frozenset()
    for one in lines:
        attrs = json.loads(one["attrs_json"] or "{}")
        if attrs.get("by") == PERSON:
            continue
        if not (named := sessions_in(attrs.get("sessions"))):
            return None
        found |= named
    return found


def why_no_ai(rows: Rows, table: str, row: Mapping[str, Any], evidence: Collection[Mapping[str, Any]], session: str | None = None) -> str:
    """Why the review of an AI does not confirm this row, "" where it may. `evidence`: of this row. `session`: the one that reviews; None =
    that was looked at when it gave its verdict."""
    if not is_line(table, row) or row["confidence"] == TOOL_CHECKED:
        return ""
    person = f"the user confirms it in a terminal with log.py confirm {quoted(str(row['id']).rpartition('.')[2])}"
    writers = writers_of(rows, row, evidence)
    if writers is None:
        return f"it is not known which AI session wrote node:{row['id']}, so no AI can show that it is another one: {person}"
    if session == "":
        return f"it is not known which AI session reviews node:{row['id']} here, and it may be the one that wrote it: {person}"
    if session in writers:
        return (f"this is the AI session that wrote node:{row['id']}, or a helper of it, so its review does not confirm the line: "
                f"another session looks at it by itself, or {person}")
    return ""
