"""Store step transitions through the same gateway as other tool-written rows."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.domain.model import TOOL_CHECKED, Change, Rows, canonical_json
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.workflow_steps import Check, Step, one_line
from gungye_wiki.ports.protocols import DumpCodec, RowChecker
from gungye_wiki.ports.rows import Row, Why


def _node(id_: str, type_: str, label: str, attrs: dict[str, Any], summary: str = "") -> Change:
    return _put("node", {"id": id_, "type": type_, "label": label, "summary": summary, "attrs_json": canonical_json(attrs)})


def _put(table: str, row: Row) -> Change:
    return Change("upsert", table, {**row, "origin": "extract", "confidence": TOOL_CHECKED})


def _edge(src: str, rel: str, dst: str) -> Change:
    return _put("edge", {"src": src, "rel": rel, "dst": dst})


def _decode(row: Row) -> Step:
    attrs = json.loads(row["attrs_json"])
    evidence = Check(attrs["checked_count"], attrs["commit"], attrs["verdict"]) if "checked_count" in attrs else None
    return Step(row["id"].removeprefix("workflow."), row["label"], attrs["state"], attrs["irreversible"] == "yes",
                **{key: attrs.get(key, "") for key in ("whom", "what", "how_to_verify", "approval", "reason", "rollback")},
                checked=evidence)


def _encode(step: Step) -> Change:
    attrs: dict[str, Any] = {"state": step.state, "irreversible": "yes" if step.irreversible else "no"}
    attrs.update({key: value for key in ("whom", "what", "how_to_verify", "approval", "reason", "rollback") if (value := getattr(step, key))})
    if step.checked:
        attrs.update(checked_count=step.checked.checked_count, commit=step.checked.commit, verdict=step.checked.verdict)
    return _node(f"workflow.{step.id}", "workflow_step", one_line(step.label, "step label"), attrs)


def change_step(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, id_: str, transition: Callable[[Step | None], Step],
    *, skill: tuple[str, str] | None = None, after: str = "", read: bool = False, lesson: str = "",
) -> Step:
    key = f"workflow.{id_}"
    if read:
        with codec.look(dump_dir) as unit:
            return transition(_find(unit.everything(), key))
    with codec.change(dump_dir) as unit:
        rows = unit.everything()
        step = transition(_find(rows, key))
        if step.id != id_:
            raise ValueError("a transition must keep its step id")
        if step.rollback and (step.rollback == id_ or rows.get("node", (f"workflow.{step.rollback}",)) is None):
            raise ValueError("the rollback target must be a different existing step")
        changes = [_encode(step)]
        if skill:
            name, summary = skill
            skill_id = f"skill.{name}"
            changes.extend((_node(skill_id, "skill", one_line(name, "skill name"), {}, one_line(summary, "skill summary")),
                            _edge(key, "uses_skill", skill_id)))
            if lesson:
                changes.append(_edge(lesson, "in_skill", skill_id))
        if after:
            if after == id_:
                raise ValueError("a step cannot follow itself")
            changes.append(_edge(f"workflow.{after}", "next_step", key))
        updated, result = apply_gateway_changes(rows, changes, pack, check_rows, by_tool=True)
        if not result.ok:
            raise ValueError(result.error)
        unit.become(updated, of=unit.mark())
        if refused := unit.keep(Why(whole=True)):
            raise ValueError(refused[0].format())
        return step



def _find(rows: Rows, key: str) -> Step | None:
    row = rows.get("node", (key,))
    return _decode(row) if row else None
