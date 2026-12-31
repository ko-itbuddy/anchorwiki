"""What to look at before a thing is changed: whether a question asks for it, which way it leads, and what is one step further.

`follows` in packs/relations.toml says which end to look at when the other one changes; nothing here knows a relation by its name.
That two things are linked says where to look, never that a change does something there.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.asked_words import Asked, find
from gungye_wiki.domain.pack_schema import Pack, RelationMeaning
from gungye_wiki.domain.relations import IN, LEFT_OUT, OUT

SHOWN = 5  # of each kind one step further; the rest is a number
_STEMS = (("바꾸", "바꿀"), ("바뀌", "바뀔"), ("고치", "고칠"), ("지우", "지울"), ("없애", "없앨"), ("건드리", "건드릴"), ("손대", "손댈"),
          *((f"{noun}하", f"{noun}할") for noun in ("수정", "변경", "삭제", "교체")))
_VERBS = {"change": "changing", "modify": "modifying", "edit": "editing", "rename": "renaming", "delete": "deleting", "remove": "removing",
          "drop": "dropping", "touch": "touching"}
# "바꾸면" and "before I change" speak of a change to come; "바꾸는 코드" asks who changes it.
_TO_COME = Asked(
    ko=(*(f"{stem}{end}" for stem, _ in _STEMS for end in ("면", "기 전", "기전", "려")), *(f"{late}{gap}때" for _, late in _STEMS for gap in ("", " ")),
        *(f"{noun}{end}" for noun in ("수정", "변경", "삭제", "교체") for end in (" 전", " 시", "시 "))),
    en=(*(f"{when} {who} {verb}" for when in ("if", "when", "before") for who in ("i", "we", "you") for verb in _VERBS),
        *(f"{when} {verb}" for when in ("before", "when", "by", "of", "does", "after") for verb in _VERBS.values())),
)
_LOOK = Asked(
    ko=("봐", "볼 ", "보면", "살펴", "살필", "확인", "점검", "조심", "주의", "깨지", "깨질", "깨져", "깨집", "같이", "함께", "고쳐야", "바꿔야", "수정해야", "변경해야", "영향"),
    en=("look at", "look", "check", "review", "affect", "affects", "break", "breaks", "careful", "watch", "else"),
)
_ALONE = Asked(ko=("영향",), en=("impact", "impacts", "impacted", "affected", "blast radius"))
_GLUE = frozenset({
    "if", "when", "before", "after", "by", "of", "does", "do", "will", "would", "can", "should",
    "i", "we", "you", "what", "which", "who", "happen", "happens", "it", "this", "that", "the", "a", "an", "is", "are",
    "전", "시", "때", "면", "거", "것", "뭐", "뭘", "무엇", "어떤", "어디", "어디를", "같이", "함께",
})


def boilerplate_words() -> frozenset[str]:
    """Lowercase single-word tokens belonging to change-impact phrasing, not the subject symbol."""
    words: set[str] = set(_GLUE)
    for stem, late in _STEMS:
        words.update((stem, late))
    for verb, ing in _VERBS.items():
        words.update((verb, ing))
    for asked in (_TO_COME, _LOOK, _ALONE):
        for phrase in (*asked.ko, *asked.en):
            for part in phrase.split():
                clean = part.strip().lower()
                if clean:
                    words.add(clean)
    return frozenset(words)


def asks_what_to_look_at(question: str, names: Iterable[str] = ()) -> bool:
    """`names`: what the question calls by name; `change_log` says nothing about a change."""
    bare = question.lower()
    for name in sorted({n.lower() for n in names if n}, key=lambda n: (-len(n), n)):
        bare = bare.replace(name, "_")
    return bool(find(_ALONE, bare) or find(_TO_COME, bare) and find(_LOOK, bare))


def leads_on(meant: RelationMeaning | None, way: str) -> bool:
    """Whether the thing at the other end is one to look at when this one changes. `way` IN: the other one is the source."""
    return meant is not None and meant.follows in ("both", "src" if way == IN else "dst")


def meanings(pack: Pack, rel: str) -> list[RelationMeaning]:
    """All that this name can mean in the pack, whatever types it joins."""
    spec = pack.rels.get(rel)
    return [*(meant for _, meant in spec.shared), *([spec.own] if spec.own else [])] if spec else []


def is_structure(pack: Pack, rel: str) -> bool:
    return any(meant.purpose == "structure" for meant in meanings(pack, rel))


def in_order(pack: Pack) -> list[str]:
    """The relations of the pack as packs/relations.toml orders them; those it does not have stand behind, as in the pack."""
    return sorted(pack.rels, key=lambda rel: min((meant.nth for meant in meanings(pack, rel)), default=RelationMeaning.nth))


def marked(pack: Pack, one: dict[str, Any]) -> dict[str, Any]:
    """The relations of one thing, with a mark on each list and item to look at, and on each list that says no reason for the link."""
    for group in one["groups"]:
        for item in group["items"]:
            if item.get("status") == "unchecked":
                continue
            way = item.get("end", group["direction"])
            meant = pack.meaning(group["rel"], *((item["type"], one["type"]) if way == IN else (one["type"], item["type"])))
            if leads_on(meant, way):
                item["look"] = True
        if look := sum(bool(item.get("look")) for item in group["items"]):
            group["look"] = look
        if any(meant.weak for meant in meanings(pack, group["rel"])):
            group["no_reason"] = True
    return one


def only_its_own(pack: Pack, one: dict[str, Any], starts: Collection[str], listed: set[tuple[str, str, str]]) -> dict[str, Any]:
    """Of a thing that is a start beside the one that was asked for: its lists without the structure, which is what made it a start,
    and without what stands in `listed`: a relation between two starts is listed at the first of them."""
    groups = []
    for group in one["groups"]:
        if is_structure(pack, group["rel"]):
            continue
        kept = []
        for item in group["items"]:
            src, dst = (item["id"], one["id"]) if item.get("end", group["direction"]) == IN else (one["id"], item["id"])
            if item["id"] in starts and (src, group["rel"], dst) in listed:
                continue
            listed.add((src, group["rel"], dst))
            kept.append(item)
        if total := group["total"] - len(group["items"]) + len(kept):
            groups.append({**group, "items": kept, "shown": len(kept), "total": total})
    return {**one, "groups": groups}


@dataclass(frozen=True)
class Step:
    """One relation from something directly linked to a thing further on."""

    rel: str
    way: str
    via: str
    other: str
    label: str
    why: str = ""  # as in LEFT_OUT
    edge: Mapping[str, Any] | None = None


def by_kind(steps: Iterable[Step], order: Collection[str], known: Collection[str]) -> list[tuple[str, str, dict[str, int], list[Step]]]:
    """(relation, direction, numbers, the steps to show) for each kind. A thing counts once in a kind, however many ways lead to it,
    and not at all when it is in `known`; it counts as left out only when no relation to it holds."""
    kinds: dict[tuple[str, str], dict[str, Step]] = {}
    for one in sorted(steps, key=lambda s: (bool(s.why), s.label, s.other, s.via)):
        if one.other not in known:
            kinds.setdefault((one.rel, one.way), {}).setdefault(one.other, one)
    place = {rel: at for at, rel in enumerate(order)}
    out = []
    for (rel, way), found in sorted(kinds.items(), key=lambda kind: (place.get(kind[0][0], len(place)), kind[0])):
        holds = [one for one in found.values() if not one.why]
        numbers = {"total": len(found), "holds": len(holds), **{why: sum(one.why == why for one in found.values()) for why, _, _ in LEFT_OUT}}
        out.append((rel, way, numbers, holds[:SHOWN]))
    return out


__all__ = ["OUT", "SHOWN", "Step", "asks_what_to_look_at", "boilerplate_words", "by_kind", "in_order", "is_structure", "leads_on", "marked", "only_its_own"]
