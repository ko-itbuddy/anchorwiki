"""The direct relations of a thing that a question calls by its exact name: which ones it asks for, and how the list is written.

They are a set and are never cut: a reader takes "30 of 30" as all there are.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from kagkit.domain.addresses import address_note
from kagkit.domain.alignment import strip_korean_particle
from kagkit.domain.model import PERSON
from kagkit.domain.record_date import RecordDate, describe_record, describe_record_korean
from kagkit.domain.told import cell as _cell, cell_code as _code, in_text, inert, to_copy

IN, OUT = "in", "out"  # towards the thing that was named, or from it
OPENED = 10  # of how many things of one name the lists are written out; the others are on a line with their number

# Words of a question -> the relation of a pack. `쓰이다` says only that a thing is used: that is no kind.
_KINDS = {
    "writes": re.compile(r"(?<![가-힣])(?:써(?!레)|썼|쓰(?:는|나|니|고|지|기|면|던|려|냐)|쓴|쓸|씁|씀|기록하|기록한|저장하|저장한)|\b(?:writ(?:es?|ing|ten|ers?)|wrote)\b", re.I),
    "reads": re.compile(r"(?<![가-힣])(?:읽|조회하|조회한)|\bread(?:s|ing|ers?)?\b", re.I),
    "calls": re.compile(r"(?<![가-힣])(?:불러(?!오|와|온|올)|불렀|부르|부른|부릅|불리|불려|불린|호출)|\bcall(?:s|ed|ing|ers?|ees?)?\b", re.I),
    "imports": re.compile(r"(?<![가-힣])임포트|\bimport(?:s|ed|ing|ers?)?\b", re.I),
}
_KOREAN = {
    ("writes", IN): "쓰는 곳", ("writes", OUT): "쓰는 대상", ("reads", IN): "읽는 곳", ("reads", OUT): "읽는 대상",
    ("calls", IN): "부르는 곳", ("calls", OUT): "부르는 대상", ("imports", IN): "가져다 쓰는 곳", ("imports", OUT): "가져다 쓰는 대상",
}
_WHO = re.compile(r"누가|누구|어디서|어디에서|뭐가|무엇이|뭣이|불리|불려|불린|호출\s?(?:되|돼|된|됨|됩)|읽히|읽혀|읽힌"
                  r"|\bwho\b|\b(?:called|written|read|imported)\s+by\b|\b(?:callers?|writers?|readers?|importers?)\b", re.I)
_WHAT = re.compile(r"뭘|뭐를|무엇을|무얼|무슨|어디에(?!서)|어디로|\bwhat\s+(?:does|do|did)\b|\bcallees?\b", re.I)
_TO, _FROM = "에다 에 를 을".split(), "가 이 은 는".split()  # behind the name: it is written to, or it writes
_PASSIVE = re.compile(r"\b(?:is|are|was|were|gets?|be)\b", re.I)

LEFT_OUT = (  # why a relation is in no list, in the order in which it is said
    ("changed", "{}개는 원본이 바뀜", "{} changed"),
    ("gone", "{}개는 원본이 없어짐", "{} gone"),
    ("unchecked", "{}개는 원본을 확인하지 못함", "{} could not be checked"),
    ("refuted", "{}개는 검토에서 틀렸다고 함", "{} refuted"),
)

_NOT_CURRENT = {
    "changed": ("원본이 바뀌었습니다", "its original has changed"), "gone": ("원본이 없어졌습니다", "its original is gone"),
    "unchecked": ("원본을 확인하지 못했습니다", "its original could not be checked"),
}


def beside_its_type(question: str, label: str, types: Iterable[str]) -> bool:
    """`order` in "order 테이블에 누가 써?" and "the order table": the word of its type stands beside it."""
    words = [strip_korean_particle(w).lower() for w in re.findall(r"[\w.]+", question)]
    kinds, name = {t.lower() for t in types if t}, label.lower()
    return any(w == name and kinds.intersection(words[max(0, at - 1):at] + words[at + 1:at + 2]) for at, w in enumerate(words))


def asked_for(question: str, written: str, names: Iterable[str], known: Iterable[str], types: Iterable[str] = ()) -> dict[str, str]:
    """Relation -> `in`, `out` or "" (both), for the thing that stands as `written` in the question. Empty: no kind is named.

    `names` are all things that the question calls by name: `write_log` says nothing about writing.
    """
    start = question.lower().find(written.lower())
    end = start + len(written)
    bare = question
    for name in sorted({*names, written} - {""}, key=len, reverse=True):
        bare = re.sub(re.escape(name), lambda m: "_" * len(m[0]), bare, flags=re.I)
    known = set(known)
    found = {rel: m for rel, words in _KINDS.items() if rel in known and (m := words.search(bare))}

    def direction(verb: re.Match[str]) -> str:
        if _WHO.search(bare):
            return IN
        if _WHAT.search(bare):
            return OUT
        if start < 0:
            return ""
        kinds = "|".join(re.escape(t) for t in types if t)
        if behind := re.match(rf"[`'\"]?\s*(?:(?:{kinds})\s*)?(에다|에서|에|를|을|가|이|은|는)(?![가-힣])", bare[end:], re.I):
            return IN if behind[1] in _TO else OUT if behind[1] in _FROM else ""
        if verb[0].isascii():
            return IN if verb.start() < start or _PASSIVE.search(bare[:start]) else OUT
        return ""

    return {rel: direction(m) for rel, m in found.items()}


def grouped(entries: Sequence[Mapping[str, Any]], asked: Mapping[str, str], labels: Mapping[str, str]) -> list[dict[str, Any]]:
    """The relations of one thing by kind and direction, the kinds asked for first; one that it does not have is there with 0.

    An entry has `rel`, `direction`, `why` ("" or why it is left out) and `item`; `under`: the wider relation it belongs to. Who asks for
    the wider one is asking for it too. `labels`: relation -> its name in the pack, in its order.
    """
    places = {(e["rel"], e["direction"]) for e in entries}
    wanted = {(e["rel"], e["direction"]) for e in entries if _is_asked((e["rel"], e["direction"]), asked)
              or _is_asked((e.get("under", ""), e["direction"]), asked)}
    for rel, way in asked.items():
        if not any(rel in (e["rel"], e.get("under")) and (e["rel"], e["direction"]) in wanted for e in entries):
            places.add((rel, way or IN))
            wanted.add((rel, way or IN))
    order = {rel: at for at, rel in enumerate(labels)}
    out = []
    for rel, way in sorted(places, key=lambda p: (p not in wanted, order.get(p[0], len(order)), p[0], p[1])):
        mine = [e for e in entries if (e["rel"], e["direction"]) == (rel, way)]
        items = [e["item"] for e in mine if not e["why"]]
        out.append({
            "rel": rel, "label_ko": labels.get(rel, ""), "direction": way, "asked": (rel, way) in wanted, "total": len(mine), "shown": len(items),
            **{why: sum(e["why"] == why for e in mine) for why, _, _ in LEFT_OUT}, "items": items,
        })
    return out


def without_the_wider(entries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """One thing is listed once: `writes` goes when `deletes` between the same two is listed. What was confirmed of it stands there."""
    listed = {(e["under"], e["direction"], e["item"]["id"]): e["item"] for e in entries if e.get("under") and e["item"]}
    out = []
    for e in entries:
        same = listed.get((e["rel"], e["direction"], e["item"]["id"])) if e["item"] else None
        if same is None:
            out.append(e)
        elif e["item"]["confidence"] == "confirmed" and same["confidence"] != "confirmed":
            for one in entries:
                if one["item"] and (one.get("under"), one["direction"], one["item"]["id"]) == (e["rel"], e["direction"], e["item"]["id"]):
                    one["item"]["confirmed_as"] = {"rel": e["rel"], "confirmed_by": e["item"].get("confirmed_by", "")}
    return out


def _is_asked(place: tuple[str, str], asked: Mapping[str, str]) -> bool:
    return place[0] in asked and asked[place[0]] in ("", place[1])


def _name(group: Mapping[str, Any]) -> str:
    known = _KOREAN.get((group["rel"], group["direction"]))
    return known or f"{group['label_ko'] or group['rel']} ({'이 항목으로' if group['direction'] == IN else '이 항목에서'})"


def _number(group: Mapping[str, Any], korean: bool) -> str:
    if not group["total"]:
        return "0개" if korean else "0"
    said = f"{group['total']}개 중 {group['shown']}개" if korean else f"{group['shown']} of {group['total']}"
    return ", ".join([said, *((ko if korean else en).format(group[why]) for why, ko, en in LEFT_OUT if group[why])])


def _what_may_be_missing(group: Mapping[str, Any], korean: bool) -> list[str]:
    lines = []
    for key in ("open", "not_read"):
        if not (short := group.get(key)):
            continue
        n, more = short["total"], short["total"] - len(short["places"])
        named = ", ".join(f"`{_cell(p)}`" if korean else in_text(p) for p in short["places"])
        if korean:
            what = f"정하지 못한 곳이 {n}곳 있습니다" if key == "open" else f"읽지 못하는 언어의 코드 파일이 {n}개 있습니다({_cell(short['languages'])})"
            lines.append(f"    - {what}. 더 있을 수 있습니다: {named}{f' 외 {more}곳' if more else ''}")
        else:
            what = f"{n} place(s) could not be decided" if key == "open" else f"{n} code file(s) in a language that is not read ({in_text(short['languages'])})"
            lines.append(f"      {what}, there may be more: {named}{f' and {more} more' if more else ''}")
    return lines


def number_of(one: Mapping[str, Any]) -> int:
    return sum(g["total"] for g in one["groups"])


def _parted(one: Mapping[str, Any]) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    """(groups that are written out, groups that are a number): all are written out when nothing of the kind asked for is there."""
    asked = [g for g in one["groups"] if g["asked"]]
    if not any(g["shown"] for g in asked):
        return list(one["groups"]), []
    return asked, [g for g in one["groups"] if not g["asked"]]


def kind_was_found(relations: Sequence[Mapping[str, Any]]) -> bool:
    return any(g["asked"] and g["shown"] for one in relations for g in one["groups"])


def _marks(item: Mapping[str, Any], code: Callable[[object], str], korean: bool) -> str:
    out = ""
    if status := item.get("status"):
        out += f" [{status} -> {code(item['superseded_by'])}]" if item.get("superseded_by") else f" [{status}]"
    if item.get("no_source"):  # as the evidence table and the rows of `query.py` say it
        by_person = item.get("confirmed_by") == PERSON
        if korean:
            out += " [근거 없음: 사람이 맞다고 했고, 출처는 적혀 있지 않음]" if by_person else " [근거 없음: 모델의 검토만으로는 확인된 것이 아님]"
        else:
            out += " [no source given: a person said so]" if by_person else " [no source given: a model's review alone confirms nothing]"
    elif item.get("no_evidence"):
        out += " [관계의 근거 없음, 위치는 항목의 것]" if korean else " [the relation cites nothing; the place is that of the item]"
    if as_wider := item.get("confirmed_as"):
        by_person = as_wider["confirmed_by"] == PERSON
        if korean:
            out += f" [{code(as_wider['rel'])} 관계로는 {'사람이' if by_person else '모델의 검토로'} 확인함]"
        else:
            out += f" [confirmed as {code(as_wider['rel'])} by {'a person' if by_person else 'the review of a model'}]"
    if item.get("undecided"):
        out += f" [undecided: {code(', '.join(item['undecided']))}]"
    if item.get("several_definitions"):
        out += f" [{code(item['several_definitions'])}]"
    return out + inert(address_note(item)) + (f" {inert(item['decisions'])}" if item.get("decisions") else "")


def lines_of_relations(relations: Sequence[Mapping[str, Any]], badge: Callable[[Mapping[str, Any]], str], *, korean: bool) -> list[str]:
    """One short line for each relation, in Markdown (Korean) or for a terminal (English)."""
    lines: list[str] = []
    code = _cell if korean else in_text
    if len(relations) > OPENED:
        name, one = str(relations[0]["label"]), str(relations[0]["id"])
        ask = to_copy("uv run scripts/answer.py --kb <dir>", one, "its full id")
        lines.append(
            f"- **`{_code(name)}`: 항목 {len(relations)}개가 이 이름입니다.** 모두 아래에 있고 관계 목록은 앞의 {OPENED}개만 펼쳤습니다. 하나만 물으려면 그 전체 id 로: {ask}" if korean
            else f"  {len(relations)} things are called {in_text(name)}: all are named here, the lists of the first {OPENED} are written out; ask for one by its full id: {ask}")
    for at, one in enumerate(relations):
        many = number_of(one)
        about = f"({code(one['type'])}){' ' + code(one['place']) if one['place'] else ''}{_marks(one, code, korean)}"
        if one.get("not_current"):
            ko, en = _NOT_CURRENT[one["status"]]
            lines.append(f"- `{_code(one['id'])}`: **{ko}. 지금 확인된 사실이 아닙니다.** 관계 {many}개" if korean else f"  {in_text(one['id'])}: {en}, not verified: {many} relation(s)")
        else:
            lines.append(f"- `{badge(one)}` **`{_code(one['id'])}`** {about}: 관계 {many}개" if korean else f"  {badge(one)} {in_text(one['id'])} {about}: {many} relation(s)")
        if at >= OPENED:
            continue
        opened, others = _parted(one)
        for group in opened:
            written = [(describe_record_korean if korean else describe_record)(RecordDate.from_dict(item)) for item in group["items"]]
            once = len(written) > 1 and len(set(written)) == 1  # the same date for all of them is said above them
            of_all = f" · {'모두' if korean else 'all'} {inert(written[0])}" if once else ""
            lines.append(f"  - **{_cell(_name(group))} (`{_code(group['rel'])}`): {_number(group, True)}**{of_all}" if korean
                         else f"    {in_text(group['rel'])}, {group['direction']}: {_number(group, False)}{of_all}")
            for item, date in zip(group["items"], written, strict=True):
                name = f"`{badge(item)}` `{_code(item['id'])}`" if korean else f"{badge(item)} {in_text(item['id'])}"
                lines.append(f"    - {name} {code(item['place']) or '미확인'}{_marks(item, code, korean)}{'' if once else f' · {inert(date)}'}")
            lines += _what_may_be_missing(group, korean)
        if others:
            lines.append("  - 다른 관계 (이름만 물으면 모두 나옴): " + ", ".join(f"{_cell(_name(g))} {g['total']}개" for g in others) if korean
                         else "    other relations (ask for the name alone to see them): " + ", ".join(f"{in_text(g['rel'])}, {g['direction']}: {g['total']}" for g in others))
        if any(g[why] for g in one["groups"] for why in ("changed", "gone", "unchecked")):
            lines.append("  - 원본이 바뀌었거나 확인하지 못한 것은 `--include-stale` 로 함께 보입니다" if korean else "    --include-stale lists the changed, gone and unchecked ones too")
    return [" ".join(line.splitlines()) for line in lines]  # a name with a line end forges no line


def ids_in(relations: Iterable[Mapping[str, Any]]) -> set[str]:
    """The things that were named, and all that they are related to."""
    relations = list(relations)
    return {str(one["id"]) for one in relations} | {str(i["id"]) for i in items_in(relations)}


def ids_on_lines(relations: Sequence[Mapping[str, Any]]) -> set[str]:
    """Those of them that `lines_of_relations` names: a list that is not written out is only a number there."""
    return {str(one["id"]) for one in relations} | {str(i["id"]) for one in relations[:OPENED] for g in _parted(one)[0] for i in g["items"]}


def items_in(relations: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [i for one in relations for g in one["groups"] for i in g["items"]]


def edges_in(relations: Iterable[Mapping[str, Any]]) -> set[tuple[str, str, str]]:
    """(src, rel, dst) of all relations on the lists."""
    return {(i["id"], g["rel"], one["id"]) if g["direction"] == IN else (one["id"], g["rel"], i["id"])
            for one in relations for g in one["groups"] for i in g["items"]}


__all__ = ["IN", "LEFT_OUT", "OPENED", "OUT", "asked_for", "beside_its_type", "edges_in", "grouped", "ids_in", "ids_on_lines", "items_in", "kind_was_found", "lines_of_relations", "number_of"]
