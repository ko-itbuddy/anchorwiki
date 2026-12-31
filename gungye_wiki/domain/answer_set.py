"""One question to several KBs: their answers side by side.

They are not merged into one ranking: an id means something only inside its KB, and there is no score across KBs.
What a KB did not answer is always said, and "nothing" only when every KB was asked and answered.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, grade_badge, marks
from gungye_wiki.domain.peers import PUBLIC
from gungye_wiki.domain.told import one_line, span

ANSWER_SET_VERSION = 1
FOUND, NOTHING, INCOMPLETE = "found", "nothing", "incomplete"
_BEST_FIRST = (FOUND, "undecided", "weak")
_ROW = re.compile(r"^(- |\| )(?=`|\*\*`)", re.MULTILINE)  # quoted text of an original is indented, so it is never one
_SUMMARY = 160  # characters of a row that gets one line


@dataclass(frozen=True)
class Asked:
    """One KB and what it said. Without a packet it did not answer, and `reason` says why."""

    name: str
    visibility: str = ""  # "" = not stated
    trusted: bool = False  # the user said so on the own list
    packet: AnswerPacket | None = None
    reason: str = ""

    @property
    def result(self) -> str:
        return self.packet.result if self.packet else ""

    @property
    def has_rows(self) -> bool:
        return self.packet is not None and (self.result != NOTHING or bool(self.packet.facts))

    @property
    def shown(self) -> str:
        return f"`{span(self.name)}`"


def result_of(asked: Sequence[Asked]) -> str:
    found = {one.result for one in asked if one.has_rows}
    best = next((result for result in _BEST_FIRST if result in found), FOUND if found else "")
    return best or (NOTHING if all(one.packet for one in asked) else INCOMPLETE)


def as_json(question: str, asked: Sequence[Asked]) -> dict[str, Any]:
    return {
        "answer_set_version": ANSWER_SET_VERSION,
        "question": question,
        "result": result_of(asked),
        "complete": all(one.packet for one in asked),
        "kbs": [
            {"name": one.name, "visibility": one.visibility, "trusted": one.trusted, "status": "answered" if one.packet else "failed",
             "result": one.result, "reason": one.reason}
            for one in asked
        ],
        "answers": [_named(one) for one in asked if one.packet],
    }


def _named(one: Asked) -> dict[str, Any]:
    """A KB that does not say who it is leaves `kb` of its rows empty; beside other KBs each row needs a name."""
    assert one.packet is not None
    said = one.packet.to_dict()
    for part in ("facts", "leads", "edges", "relations", "links", "stale", "unchecked", "drifts", "counts"):
        said[part] = [{**row, "kb": row.get("kb") or one.name} for row in said[part]]
    return said


def _not_shown(packet: AnswerPacket) -> str:
    said = [f"원본이 바뀌었거나 없어져 뺀 항목 {n}개" for n in [len(packet.stale) + packet.gone] if n]
    said += [f"원본을 확인하지 못한 항목 {len(packet.unchecked)}개" for _ in packet.unchecked[:1]]
    if packet.missing_text and packet.facts:  # without a row the whole sentence follows
        said.append(f"이 컴퓨터에 원문이 없어 찾지 못한 구절 {packet.missing_text.passages}개")
    said += [f"경고 {len(packet.warnings)}개" for _ in packet.warnings[:1]]
    return f" ({', '.join(said)})" if said else ""


def _who(one: Asked) -> str:
    said = {PUBLIC: "공개", "": "공개 여부를 적지 않음"}.get(one.visibility, "비공개")
    return said if one.trusted else f"{said}, 신뢰한다고 표시하지 않은 위키"


def overview(question: str, asked: Sequence[Asked]) -> str:
    """What has to be known before the rows. Never shortened: each KB is in it."""
    lines = [f"# Gungye Wiki 응답: {one_line(question)}" if question else "# Gungye Wiki 응답", ""]
    lines.append(f"위키 {len(asked)}개에 물었고 {sum(bool(one.packet) for one in asked)}개가 답했습니다. 순서는 물은 순서이며, 잘 맞는 순서가 아닙니다.")
    if closed := [one.shown for one in asked if one.has_rows and one.visibility != PUBLIC]:
        lines.append(f"**공개라고 적지 않은 위키의 내용이 들어 있습니다:** {', '.join(closed)}. 볼 수 없는 사람에게 옮기지 마세요.")
    lines.append("")
    for one in asked:
        if one.packet is None:
            said = f"**답하지 못함**, 답이 있는지 모릅니다: {one_line(one.reason)}"
        elif one.has_rows:
            weak = "" if one.result == FOUND else ", 질문에 꼭 맞지는 않음"
            said = f"행 {len(one.packet.facts)}개{weak}{_not_shown(one.packet)}"
        else:
            said = f"맞는 기록 없음{_not_shown(one.packet)}" + (f". {one.packet.missing_text.in_korean(one.packet.kb)}" if one.packet.missing_text else "")
        lines.append(f"- {one.shown} ({_who(one)}): {said}")
    return "\n".join(lines) + "\n"


def section(one: Asked, answer: str) -> str:
    """The answer of one KB as it gives it alone, with its name at each row."""
    body = "\n".join(line for line in answer.splitlines() if not line.startswith("# Gungye Wiki "))
    return f"\n# 위키 {one.shown} ({_who(one)})\n\n" + _ROW.sub(lambda m: f"{m[1]}{one.shown} ", body.strip("\n")) + "\n"


def _brief(one: Asked, fact: CitedFact) -> str:
    assert one.packet is not None
    grade = grade_badge(fact.to_dict(), one.packet.unverified_badge)
    place = ""
    if fact.evidence:  # no line at the top of these rows says it for all
        first = fact.evidence[0]
        origin = first.read_from or (one.packet.read_from if first.kind == "code" else "")
        place = f" `{span(f'{origin} {first.locator}' if origin else first.locator)}`"
    text = one_line(fact.summary or fact.label)
    return f"- {one.shown} `{grade}` `{span(fact.id)}`{place}: {text[:_SUMMARY]}{'…' if len(text) > _SUMMARY else ''}{marks(fact)}\n"


def in_brief(asked: Sequence[Asked], room: int) -> str:
    """One line for a row, the KBs in turn, so that none takes the place of another; at the end what found no room."""
    text = "\n발췌를 뺀 줄입니다. 원문은 그 위키에만 물으면 나옵니다 (for the excerpts ask one KB alone, `--kb NAME`):\n"
    left = room - len(text.encode("utf-8", "surrogateescape"))
    waiting = [(one, list(one.packet.facts)) for one in asked if one.packet and one.has_rows]
    lines: dict[str, list[str]] = {one.name: [] for one, _ in waiting}
    for turn in range(max((len(facts) for _, facts in waiting), default=0)):
        for one, facts in waiting:
            if turn < len(facts) and len(lines[one.name]) == turn:
                line = _brief(one, facts[turn])
                if (size := len(line.encode("utf-8", "surrogateescape"))) <= left:
                    lines[one.name].append(line)
                    left -= size
    return text + "".join(line for one, _ in waiting for line in lines[one.name])


_TOPIC_LIMIT = 12


def topic_bundle(packet: AnswerPacket, selection: int | None = None) -> dict[str, Any]:
    """A topic's numbered items, with relations and original excerpts under their own item."""
    facts = packet.facts
    if selection is not None and not 1 <= selection <= len(facts):
        raise ValueError(f"--select 범위는 1-{len(facts)}입니다")
    numbered = list(enumerate(facts, 1))
    shown = numbered if selection is None else [numbered[selection - 1]]
    summary = selection is None and len(facts) > _TOPIC_LIMIT
    relations = [*packet.relations, *packet.edges]
    if selection is not None:
        selected_id = shown[0][1].id
        relations = [one for one in relations if selected_id in (one.get("src"), one.get("dst"))]
    items = []
    for number, fact in shown:
        items.append({"number": number, "id": fact.id, "kind": fact.node_type, "label": fact.label, "summary": fact.summary}
                     if summary else {"number": number, **fact.to_dict()})
    return {
        "question": packet.question, "result": packet.result, "items": items,
        "relations": [] if summary else relations, "links": list(packet.links),
        "left_out": len(facts) - len(items) + packet.left_out, "relations_left_out": packet.edges_left_out + (len(relations) if summary else 0),
        "details_left_out": len(facts) if summary else 0,
        "summary": summary, "warnings": list(packet.warnings), "about": list(packet.about),
    }


def render_topic(bundle: dict[str, Any]) -> str:
    lines = [one_line(bundle["question"]), *map(one_line, bundle["about"]), *map(one_line, bundle["warnings"])]
    for item in bundle["items"]:
        lines.append(f"{item['number']}. [{one_line(item.get('kind', item.get('type', '')))}] {one_line(item['label'])} — {one_line(item['summary'])}")
        if decision := item.get("decision"):
            lines.append(f"   결정 · {one_line(str(decision.get('state', '')))}")
        for ev in item.get("evidence", ()):
            lines.append(f"   {one_line(ev['source'])} · {one_line(ev['locator'])} · {one_line(ev['drift_status'])}")
            lines.extend(f"     {one_line(line)}" for line in str(ev.get("excerpt", "")).splitlines())
    for relation in bundle["relations"]:
        lines.append(f"- {one_line(str(relation.get('src', '')))} · {one_line(str(relation.get('rel', '')))} · {one_line(str(relation.get('dst', '')))}")
    lines.append(f"생략한 항목 {bundle['left_out']}개, 관계 {bundle['relations_left_out']}개")
    if bundle["summary"]:
        lines.append(f"세부 근거 {bundle['details_left_out']}개를 요약했습니다.")
        lines.append("같은 질문에 --select 번호를 붙이면 항목과 근거를 볼 수 있습니다.")
    return "\n".join(lines)
