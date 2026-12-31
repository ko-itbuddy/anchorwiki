"""The steps of one value as an answer writes them: how far it was looked first, then a line for each step."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from gungye_wiki.domain.reach_text import Badge, how_far
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.relations import LEFT_OUT
from gungye_wiki.domain.told import cell, cell_code, in_text
from gungye_wiki.domain.value_steps import BEFORE, CHANGED, ENTERS, FIELD_ENDS, LEAVES, NOT_FOLLOWED, UNDECIDED, ValueTable
from gungye_wiki.domain.value_use import (
    DIFFERS, FAILS, FIELD_LEFT_OUT, NOT_COUNTED, PASSED_ON, REFUSED, REPLACED, ROW_LEFT_OUT, UNCONFIRMED,
)

_MORE = {
    UNDECIDED: ("값이 비면 어떻게 되는지 정하지 못한 곳 {}곳", "{} place(s) where no tool could tell what becomes of an empty value"),
    CHANGED: ("읽은 뒤에 원본이 바뀐 곳 {}곳", "{} place(s) whose text changed after it was read"),
    NOT_FOLLOWED: ("따라가도록 정하지 않아 다음을 모르는 열 {}개", "{} column(s) that are not followed, so that what comes next is not known"),
    LEAVES: ("값이 코드 안으로 넘어가 더 따라가지 못한 곳 {}곳", "{} place(s) from which the value goes on in the code, unseen"),
    ENTERS: ("값이 코드에서 들어와 그 앞을 모르는 곳 {}곳", "{} place(s) where the value comes from the code, and from where is not known"),
    FIELD_ENDS: ("다른 쪽과 이어지지 않은 본문 항목 {}개", "{} item(s) of a body that nothing leads on from"),
}
WORDS = {
    REFUSED: ("거절함", "refused"), FIELD_LEFT_OUT: ("항목을 빼고 보냄", "the item is left out"), PASSED_ON: ("빈 채로 넘김", "passed on empty"),
    REPLACED: ("다른 값으로 바꿈", "another value takes its place"), ROW_LEFT_OUT: ("그 행을 뺌", "the row is left out"),
    NOT_COUNTED: ("계산에 넣지 않음", "not counted"), FAILS: ("오류가 남", "fails"), UNCONFIRMED: ("미확인", "not verified"),
    DIFFERS: ("곳마다 다름", "differs from place to place"),
}
_WHY = {why: (ko.removeprefix("{}개는 "), en.removeprefix("{} ")) for why, ko, en in LEFT_OUT}


def value_as_dict(found: ValueTable) -> dict[str, Any]:
    """For JSON and for the text alike, with every sensitive value masked."""
    start = found.things[found.start]
    return dict(mask_tree({
        "id": found.start, "type": start.type, "label": start.label,
        "looked_everywhere": found.looked_everywhere, "sources": found.sources,
        "short": [{"reason": short.reason, "total": short.total, "names": list(short.names)} for short in found.short],
        "steps": [{
            "number": s.number, "way": s.way, "distance": s.distance, "by": s.by, "takes": list(s.takes), "gives": s.gives, "if_empty": s.if_empty,
            "differs": s.differs, "place": s.where, "commit": s.commit, "confidence": s.confidence,
            **({"confirmed_by": s.confirmed_by} if s.confirmed_by else {}), **({"why": s.why} if s.why else {}),
        } for s in found.steps],
        "calculated": [{"id": s.gives, "by": s.by, "step": s.number} for s in found.calculated],
        "labels": {one: thing.label for one, thing in found.things.items() if thing.label},
    }))


def _differing(steps: Sequence[Mapping[str, Any]], korean: bool) -> list[str]:
    """Which steps do what, when they do not all do the same. Which one is right is for a person to say."""
    by_word: dict[str, list[str]] = {}
    for step in steps:
        if step["differs"]:
            by_word.setdefault(step["if_empty"], []).append(str(step["number"]))
    if not by_word:
        return []
    said = "; ".join(f"{WORDS[word][0 if korean else 1]}: {', '.join(numbers)}" for word, numbers in by_word.items())
    return [f"- **서로 다르게 처리합니다.** {said}. 어느 쪽이 맞는지는 사람이 정해야 합니다" if korean
            else f"  they treat it differently: {said}. Which one is right is for a person to say"]


def _step(one: Mapping[str, Any], step: Mapping[str, Any], badge: Badge, korean: bool) -> str:
    code = (lambda name: f"`{cell_code(name)}`") if korean else in_text
    plain = cell if korean else in_text
    name = lambda one_id: code(one["labels"].get(one_id) or one_id)  # noqa: E731
    takes = ", ".join(map(name, step["takes"])) or ("코드 안의 값" if korean else "a value in the code")
    way = f"{takes} → {name(step['by'])}" if step["by"] else takes
    if step["gives"]:
        way += f" → {name(step['gives'])}"
    place = plain(step["place"]) if step["place"] else "미확인" if korean else "no place given"
    proof = f"{place}, {plain(step['commit'][:12])}" if step["commit"] else place
    marks = [f"`{badge(step)}`" if korean else badge(step)]
    if step.get("why"):
        marks.append(_WHY[step["why"]][0 if korean else 1])
    if step["differs"]:
        marks.append("다른 단계와 다름" if korean else "differs from other steps")
    word = WORDS[step["if_empty"]][0 if korean else 1]
    before = step["way"] == BEFORE
    side = ("앞" if before else "뒤") if korean else "before" if before else "after"
    return (f"{'- ' if korean else '  '}{step['number']}. ({side}) {way} — {'비면' if korean else 'if empty'}: "
            f"{f'**{word}**' if korean else word} ({proof}) {' · '.join(marks)}")


def lines_of_value(one: Mapping[str, Any], badge: Badge, *, korean: bool) -> list[str]:
    """In Markdown (Korean) or for a terminal (English). `one`: as `value_as_dict` gives it."""
    lines = [how_far(one, korean, _MORE)]
    name = f"`{cell_code(one['id'])}`" if korean else in_text(one["id"])
    if not one["steps"]:
        lines.append(f"- **{name}**: 이 값을 쓰거나 정하는 곳이 위키에 적혀 있지 않습니다. 없다는 뜻은 아닙니다" if korean
                     else f"  {name}: the wiki records nothing that uses or sets this value; that does not mean that nothing does")
    lines += [*_differing(one["steps"], korean), *(_step(one, step, badge, korean) for step in one["steps"])]
    if stored := one["calculated"]:
        names = ", ".join(dict.fromkeys(f"`{cell_code(s['id'])}`" if korean else in_text(s["id"]) for s in stored))
        lines.append(f"- 이 값으로 만들어 저장한 것: {names}. 값만 손으로 고치면 이것은 옛 값으로 남습니다" if korean
                     else f"  stored from this value: {names}. A change of the value by hand leaves these as they were")
    return [" ".join(line.splitlines()) for line in lines]  # a name with a line end forges no line


__all__ = ["WORDS", "lines_of_value", "value_as_dict"]
