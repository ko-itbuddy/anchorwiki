"""What is said beside evidence about the branch that runs and about ended services, for an answer and for a listing."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.application.source_dates_uc import chunk_as_cited
from gungye_wiki.application.sources import all_but, own_sources, resolve_source
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.read_from import branch_in
from gungye_wiki.domain.source_state import ENDED, NOT_TOLD, RUNNING, ended_of, of_ended_only, said_of_rows, stands_on
from gungye_wiki.ports.protocols import KnowledgeStore, WorkspaceFS
from gungye_wiki.ports.running_branch import FilesOnBranch

Number = tuple[str, int]  # of a piece of evidence: its row and its place among those of the row
SaidBeside = Callable[[list[dict[str, Any]], Iterable[Mapping[str, Any]]], "Beside"]  # (evidence, passages) of a listing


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


def code_kinds(pack: Pack) -> set[str]:
    return {name for name, kind in pack.evidence_kinds.items() if kind.adapter == "code"}


@dataclass(frozen=True)
class Beside:
    """What stands beside the rows and passages of a listing, in the words of the answer."""

    told: Mapping[Number, tuple[str, str]]  # not on the running branch: (the mark, what it was compared with or why nobody can say)
    ended: Mapping[str, str]  # source -> the mark of its ended service

    def of(self, ev: Mapping[str, Any]) -> str:
        """The marks of one piece of evidence, "" when there is nothing to say."""
        if not (self.told or self.ended):
            return ""
        said = [self.told.get((str(ev["row_key"]), int(ev.get("seq") or 0)), ("", ""))[0], self.ended.get(str(ev["source"]), "")]
        return "".join(f" [{mark}]" for mark in said if mark)

    def gone(self, evidence: Iterable[Mapping[str, Any]]) -> bool:
        return of_ended_only((ev["source"] for ev in evidence), self.ended)

    def lines(self, shown: Iterable[Mapping[str, Any]], safe: Callable[[str], str]) -> list[str]:
        """Which of the shown rows are not on the running branch, once for each thing they were compared with."""
        rows: dict[tuple[str, str], dict[str, None]] = {}
        for ev in shown if self.told else ():
            if told := self.told.get((str(ev["row_key"]), int(ev.get("seq") or 0))):
                rows.setdefault(told, {})[str(ev["row_key"]).removeprefix("node:").removeprefix("edge:")] = None
        out = []
        for (mark, against), ids in rows.items():
            said, how = said_of_rows(mark, [safe(i) for i in ids], safe(against))
            out.append(f"{said} ({how})")
        return out


NOTHING_BESIDE = Beside({}, {})


def beside_rows(cited: Iterable[Mapping[str, Any]], sources: Mapping[str, Source], pack: Pack, files_on: FilesOnBranch | None) -> Beside:
    """What to say beside this evidence. git is asked only for a source whose running branch is written."""
    if files_on is None:
        return NOTHING_BESIDE
    by_row: dict[str, list[dict[str, Any]]] = {}
    for ev in cited:
        by_row.setdefault(str(ev["row_key"]), []).append(dict(ev))
    ended = ended_of({"name": name, "settings_json": source.settings_json} for name, source in sources.items())
    return Beside(compared_with_running(by_row, sources, code_kinds(pack), files_on), ended)


def beside_of(store: KnowledgeStore, fs: WorkspaceFS, kb_dir: str, pack: Pack, files_on: FilesOnBranch) -> SaidBeside:
    """`beside_rows` for a listing that has its rows from `store`."""
    rows = own_sources(store.load_all(without=all_but("source")).table("source"))
    sources = {str(row["name"]): resolve_source(row, kb_dir, fs) for row in rows}
    return lambda evidence, passages: beside_rows([*evidence, *(chunk_as_cited(c, sources) for c in passages)], sources, pack, files_on)
