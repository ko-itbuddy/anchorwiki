"""What an answer says when somebody asks about the empty value of a column: its steps, and whether it can come to be empty.

Everything comes out of the rows of the wiki and the definition files. No database is asked, and none is written."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from gungye_wiki.application.can_it_be_uc import SqlReading, by_tool, can_column_be, facts_of, why_not
from gungye_wiki.application.db_kb_uc import ddl_setting
from gungye_wiki.application.relations_uc import edge_key, where_of
from gungye_wiki.application.sources import resolve_source
from gungye_wiki.application.value_uc import steps_of_value
from gungye_wiki.domain.asked_value import asks_can_be_empty, asks_if_empty
from gungye_wiki.domain.can_it_be import NOT_NAMED, UNKNOWN, Calculated, Chain, Entrance, Facts, Verdict, Writer
from gungye_wiki.domain.can_it_be import Step as ChainStep
from gungye_wiki.domain.can_it_be_text import verdict_as_dict
from gungye_wiki.domain.filters import Condition, Where
from gungye_wiki.domain.model import TOOL_CHECKED
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.relations import IN
from gungye_wiki.domain.table_access import DELETE, UPDATE, VALUE_UNREAD, WRITES
from gungye_wiki.domain.value_steps import BEFORE, COLUMN, NOT_FOLLOWED, VALUE_TYPES, Step, ValueTable
from gungye_wiki.domain.value_steps_text import value_as_dict
from gungye_wiki.domain.value_use import NOT_NAMED_AT, PASSED_ON, SETS_VALUE, UNCONFIRMED
from gungye_wiki.domain.writer_rules import GAP
from gungye_wiki.ports.ddl import CheckQuery
from gungye_wiki.ports.protocols import VersionControl, WorkspaceFS

if TYPE_CHECKING:
    from gungye_wiki.application.view_uc import CheckedView

_SETS = WRITES - {DELETE}
MOST = 5  # values of one question that are answered
MOST_WAYS = 5  # ways back from the column that are tried, each with one more reading of the definitions


@dataclass(frozen=True)
class AskedValues:
    """What a command knows and the rows do not. Each text is a command that can be run as it is printed."""

    follow: Collection[str]  # `[values] follow` of kb.toml
    sql: SqlReading | None
    to_follow: Callable[[str], str]  # the id of a column -> what follows it
    to_read: str  # reads the sources again
    to_close: str  # lists the open places
    to_judge: Callable[[str], str]  # the question -> the same one with the reader of definition files
    to_check: CheckQuery


def values_asked(
    view: CheckedView, pack: Pack, named: Iterable[Mapping[str, Any]], question: str, asked: AskedValues, sources: Sequence[Mapping[str, Any]],
    vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
) -> list[dict[str, Any]]:
    """For each column or field of `named` that the question calls by name, when it asks about an empty value. Nothing for another question."""
    found = [one for one in named if one["type"] in VALUE_TYPES]
    names = [str(text) for one in found for text in (one["id"], one.get("label"), str(one.get("label") or "").rpartition(".")[2])]
    if not found or not asks_if_empty(question, names):
        return []
    wants = asks_can_be_empty(question, names)
    return [_of_one(view, pack, one, question if wants else "", asked, sources, vcs, fs, kb_dir) for one in found[:MOST]]


def _of_one(
    view: CheckedView, pack: Pack, one: Mapping[str, Any], question: str, asked: AskedValues, sources: Sequence[Mapping[str, Any]],
    vcs: VersionControl | None, fs: WorkspaceFS, kb_dir: str,
) -> dict[str, Any]:
    """`question`: "" when nobody asks whether it can be."""
    column = str(one["id"])
    out: dict[str, Any] = {"id": column, "type": one["type"], "label": one.get("label") or column}
    if one["type"] == COLUMN and column not in asked.follow:
        return {**out, "followed": False, "to_follow": asked.to_follow(column), **({"can_be": {"said": UNKNOWN, "lines": [], "missing": []}} if question else {})}
    steps = steps_of_value(view, pack, one, asked.follow, sources, vcs, fs, kb_dir)
    assert steps is not None  # of a column or a field there always is a table
    out |= {**value_as_dict(steps), "followed": True}
    if ends := [name for short in steps.short if short.reason == NOT_FOLLOWED for name in short.names]:
        out["to_follow"] = asked.to_follow(ends[0])
    if question and one["type"] == COLUMN:
        verdict = _judged(view, pack, column, steps, asked.sql, sources, vcs, fs, kb_dir)
        if verdict is not None:
            query = _check(view, pack, column, asked.to_check, sources, kb_dir, fs)
            out["can_be"] = verdict_as_dict(verdict, query, _begins(view, pack, steps), _again(view, pack, steps),
                                            {"read": asked.to_read, "close": asked.to_close, "judge": asked.to_judge(question)})
    return out


# --- the verdict


def _judged(
    view: CheckedView, pack: Pack, column: str, steps: ValueTable, sql: SqlReading | None, sources: Sequence[Mapping[str, Any]], vcs: VersionControl | None,
    fs: WorkspaceFS, kb_dir: str,
) -> Verdict | None:
    def entrance(one: str) -> Entrance:
        """A column that no code writes is filled from outside. That it takes the empty value counts only when nothing about it is open."""
        facts = facts_of(view, pack, one, sources, vcs, fs, kb_dir, sql=sql) if one.startswith(f"{COLUMN}.") else None
        if facts is None:
            return Entrance(id=one)
        defined = facts.definition
        return Entrance(id=one, where=defined.where, why=defined.why, tool=defined.tool, accepts=True if _open_to_all(facts) else False if defined.nullable is False else None)

    ways = ways_back(steps, column)
    chains = [Chain(entrance(way[0].takes[0]), tuple(ChainStep(id=s.by, where=s.where, why=s.why, tool=_of_tool(s), if_empty=s.if_empty) for s in way)) for way in ways]
    made = [Calculated(id=s.gives, by=s.by, where=s.where, why=s.why, tool=_of_tool(s)) for s in steps.calculated]
    return can_column_be(view, pack, column, sources, vcs, fs, kb_dir, sql=sql, decided=lambda *given: writers_in(pack, *given), chains=chains, calculated=made)


def _open_to_all(facts: Facts) -> bool:
    known = facts.definition
    return (bool(facts.sources) and all(s.whole for s in facts.sources or ()) and facts.writers == () and facts.open_places == () and known.proved
            and known.nullable is True and known.complete is True and not known.generated and known.others == () and not known.limits and facts.unread == ())


def _of_tool(step: Step) -> bool:
    return step.confidence in (TOOL_CHECKED, "confirmed")


def ways_back(steps: ValueTable, column: str) -> list[tuple[Step, ...]]:
    """The ways on which an empty value surely reaches the column, each from a value that nothing before it sets. A step that takes
    several values, or that one program hands to another, is on none of them."""
    by_gives: dict[str, list[Step]] = {}
    for step in steps.steps:
        if step.way == BEFORE:
            by_gives.setdefault(step.gives, []).append(step)
    found: list[tuple[Step, ...]] = []
    waiting: list[tuple[Step, ...]] = [(step,) for step in by_gives.get(column, ())]
    for way in waiting:
        first = way[0]
        if len(found) == MOST_WAYS:
            break
        if not first.by or len(first.takes) != 1 or not first.decided or first.if_empty != PASSED_ON or first.takes[0] in {column, *(s.gives for s in way)}:
            continue
        if before := by_gives.get(first.takes[0]):
            waiting.extend((step, *way) for step in before)
        else:
            found.append(way)
    return found


def writers_in(pack: Pack, view: CheckedView, column: str, functions: Sequence[str]) -> list[Writer]:
    """Every statement of these functions that writes the table of a followed column, with the word that its place cites. One of which
    the rows prove nothing stays undecided: that the relation cites a place without a word never means that the statement is harmless."""
    store = view.full
    edges = store.edges_of([column])
    tables = {str(e["src"]) for e in edges if e["rel"] == "has" and e["dst"] == column}
    setting = {str(e["src"]): e for e in edges if e["rel"] == SETS_VALUE and e["dst"] == column and e["src"] in functions}
    writing = [e for e in store.edges_of(sorted(tables), rel=_SETS, direction=IN) if e["dst"] in tables and e["src"] in functions]
    proofs = store.evidence_of([edge_key(e) for e in (*setting.values(), *writing)])
    unread = {str(json.loads(gap.get("attrs_json") or "{}").get("from")) for gap in _unread(view, column)}
    view.stale.read([edge_key(e) for e in setting.values()])
    out: list[Writer] = []
    for one in functions:
        rels = [e for e in writing if e["src"] == one]
        words: dict[str, list[Mapping[str, Any]]] = {}
        if edge := setting.get(one):
            for proof in proofs.get(edge_key(edge), ()):
                words.setdefault(_at(proof), []).append(proof)
        for nth, rel in enumerate(rels):
            here: dict[str, Mapping[str, Any]] = {_at(proof): proof for proof in proofs.get(edge_key(rel), ())}
            if not here or nth == 0 and one in unread:
                out.append(Writer(id=one, rel=str(rel["rel"]), tool=True))
            for at in dict.fromkeys((*here, *(words if nth == 0 else ()))):  # a statement that only the value cites belongs to one of them
                for own in words.get(at, ()):
                    assert edge is not None
                    said = str(json.loads(own["locator_json"]).get("said") or UNCONFIRMED)
                    out.append(Writer(id=one, rel=str(rel["rel"]), if_empty=said, where=where_of(pack, own), why=why_not(view, edge_key(edge)), tool=by_tool(edge)))
                left = [p for p in proofs.get(edge_key(rel), ()) if _at(p) == at and column in json.loads(json.loads(p["locator_json"]).get(NOT_NAMED_AT) or "[]")]
                if left and rel["rel"] == UPDATE:  # of an INSERT the rows say what the column gets, also when it is not named
                    out.append(Writer(id=one, rel=UPDATE, if_empty=NOT_NAMED, where=where_of(pack, left[0]), tool=True))
                elif at not in words:
                    out.append(Writer(id=one, rel=str(rel["rel"]), where=where_of(pack, here[at]), tool=True))
    return out


def _at(proof: Mapping[str, Any]) -> str:
    """The place of a statement, whatever else its line says."""
    at = json.loads(proof["locator_json"])
    return json.dumps([proof.get("source"), *(at.get(key) for key in ("path", "symbol", "line", "line_end"))])


def _unread(view: CheckedView, column: str) -> list[dict[str, Any]]:
    """The open places where the table of the column is used and nobody could read what becomes of the value."""
    found = view.full.matching(Where(types=(GAP,), conditions=(Condition("reason", "in", (VALUE_UNREAD,), (GAP,)), Condition("rel", "in", (SETS_VALUE,), (GAP,)))))
    gaps = view.full.neighbours(sorted(found), depth=0)[0] if found else []
    return [gap for gap in gaps if column in json.loads(json.loads(gap.get("attrs_json") or "{}").get("candidates") or "[]")]


# --- what a person does then


def _begins(view: CheckedView, pack: Pack, steps: ValueTable) -> list[dict[str, Any]]:
    """The values that nothing before them sets, and the functions that get the value from the code."""
    before = [s for s in steps.steps if s.way == BEFORE]
    given = {s.gives for s in before}
    values = list(dict.fromkeys(one for s in before for one in s.takes if one not in given)) or ([] if before else [steps.start])
    proofs = view.full.evidence_of([f"node:{one}" for one in values]) if values else {}
    places = {one: where_of(pack, proofs[f"node:{one}"][0]) if proofs.get(f"node:{one}") else "" for one in values}
    return [*({"id": one, "place": places[one], "is_value": True} for one in values),
            *({"id": s.by, "place": s.where, "is_value": False} for s in before if s.by and not s.takes)]


def _again(view: CheckedView, pack: Pack, steps: ValueTable) -> list[dict[str, Any]]:
    """The steps that calculate a stored value from another one, before and after the one that was asked about."""
    made = [s for s in steps.steps if s.by and s.takes and s.gives.startswith(f"{COLUMN}.")]
    started = _started_by(view, pack, [s.by for s in made])
    return [{"by": s.by, "gives": s.gives, "place": s.where, "started_by": started.get(s.by, [])} for s in made]


def _started_by(view: CheckedView, pack: Pack, functions: Sequence[str]) -> dict[str, list[str]]:
    """Function -> the schedules that start it, as far as the wiki ties them to the function itself."""
    if not functions:
        return {}
    nodes, edges = view.full.neighbours(sorted(set(functions)))
    clocks = {str(n["id"]): str(n["label"]) for n in nodes if (spec := pack.node_types.get(str(n["type"]))) and spec.part == "clock"}
    out: dict[str, list[str]] = {}
    for edge in edges:
        for one, other in ((str(edge["src"]), str(edge["dst"])), (str(edge["dst"]), str(edge["src"]))):
            if one in functions and other in clocks:
                out.setdefault(one, []).append(clocks[other])
    return {one: sorted(set(names)) for one, names in out.items()}


def _check(view: CheckedView, pack: Pack, column: str, to_check: CheckQuery, sources: Sequence[Mapping[str, Any]], kb_dir: str, fs: WorkspaceFS) -> str:
    nodes, edges = view.full.neighbours([column], rel="has", direction=IN)
    here = {str(n["id"]): n for n in nodes}
    table = next((here[str(e["src"])] for e in edges if e["rel"] == "has" and e["dst"] == column and str(e["src"]) in here), None)
    if table is None:
        return ""
    proofs = view.full.evidence_of([f"node:{table['id']}"]).get(f"node:{table['id']}", [])
    raw = next((s for s in sources if proofs and s["name"] == proofs[0]["source"]), None)
    setting = ddl_setting(resolve_source(raw, kb_dir, fs)) if raw is not None else None
    schema = str(json.loads(table.get("attrs_json") or "{}").get("schema") or "")
    return to_check(schema, str(table["label"]), str(here[column]["label"]).rpartition(".")[2], setting.dialect if setting else "")


__all__ = ["AskedValues", "values_asked", "ways_back", "writers_in"]
