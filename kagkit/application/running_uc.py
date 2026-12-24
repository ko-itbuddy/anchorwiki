"""Which code evidence of an answer is not on the branch that runs, for the sources whose running branch is written."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from kagkit.domain.model import Source
from kagkit.domain.read_from import branch_in
from kagkit.domain.source_state import ENDED, NOT_TOLD, RUNNING, stands_on
from kagkit.ports.running_branch import FilesOnBranch

Number = tuple[str, int]  # of a piece of evidence: its row and its place among those of the row


def compared_with_running(
    ev_by_key: Mapping[str, list[dict[str, Any]]], sources: Mapping[str, Source], code_kinds: Collection[str], files_on: FilesOnBranch,
) -> dict[Number, tuple[str, str]]:
    """Evidence -> (the mark, what it was compared with or why nobody can say); what stands on the running branch is left out."""
    asked = {}
    for key, rows in ev_by_key.items():
        for ev in rows:
            source = sources.get(str(ev["source"]))
            if source is None or str(ev["kind"]) not in code_kinds:
                continue
            settings = json.loads(source.settings_json or "{}")
            running, locator, anchor = settings.get(RUNNING), json.loads(str(ev["locator_json"])), json.loads(str(ev["anchor_json"]))
            if running and not settings.get(ENDED) and "path" in locator and branch_in(anchor) != running:
                asked[(key, int(ev.get("seq") or 0))] = ((source.location, str(running), str(locator["path"])), locator, anchor)
    if not asked:
        return {}
    there = files_on(dict.fromkeys(ask for ask, _, _ in asked.values()))
    told = {}
    for number, (ask, locator, anchor) in asked.items():
        on = there[ask]
        if on.untold:
            told[number] = (NOT_TOLD, on.untold)
        elif mark := stands_on(on.blob, on.text, locator, anchor):
            told[number] = (mark, on.against)
    return told
