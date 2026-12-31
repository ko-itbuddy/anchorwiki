"""The direct relations of a thing that a question calls by its exact name: which ones it asks for, and how the list is written.

They are a set and are never cut: a reader takes "30 of 30" as all there are.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from gungye_wiki.domain.addresses import address_note
from gungye_wiki.domain.blocking import lines as blocking_lines
from gungye_wiki.domain.asked_words import Asked, find
from gungye_wiki.domain.alignment import KOREAN_PARTICLES, strip_korean_particle
from gungye_wiki.domain.code_facts import USES_COMPONENT
from gungye_wiki.domain.crud_table import COLUMNS, Row, crud_rows, in_table, may_be
from gungye_wiki.domain.model import PERSON
from gungye_wiki.domain.pack_schema import TWO_WAY, Pack
from gungye_wiki.domain.record_date import RecordDate, describe_record, describe_record_korean
from gungye_wiki.domain.table_access import CREATE, DELETE, MARKS, RESTORES, UNKNOWN_VALUE, UPDATE, WRITE
from gungye_wiki.domain.told import cell as _cell, cell_code as _code, in_text, inert, to_copy

IN, OUT = "in", "out"  # towards the thing that was named, or from it
BOTH = "both"  # a two-way relation: one list, whichever end it was stored from
Name = tuple[str, str, bool]  # what a list is called (ko, en), and whether the relation is two-way
Place = tuple[str, str, str]  # relation, what is apart, direction
TABLE_WORDS = ("collection", "컬렉션")  # what a table is called beside the words of the pack: one of MongoDB
OPENED = 10  # of how many things of one name the lists are written out; the others are on a line with their number


# The words of a question -> the relation of a pack stand in the packs. Restoring is no relation of its own but a part of a change.
RESTORE_WORDS = Asked(ko=("되살리", "되살려", "되살린", "복구", "복원"), en=("restore", "restores", "restoring"), done=("restored",))
# Which lists answer who calls, creates, updates, deletes or restores, in their order: (relation, what is apart from a common
# change). A place where the code does not say what it does may do the thing asked for, so it is named, in a list that says so.
# A component is "called" by what shows it as a tag; an address by what requests it, so requests count towards the thing only.
_ANSWERED_BY = {
    "calls": (("calls", ""), (USES_COMPONENT, ""), ("requests", "")),
    CREATE: ((CREATE, ""), (WRITE, "")),
    UPDATE: ((UPDATE, ""), (UPDATE, MARKS), (UPDATE, RESTORES), (WRITE, ""), (UPDATE, UNKNOWN_VALUE)),
    DELETE: ((DELETE, ""), (UPDATE, MARKS), (WRITE, ""), (UPDATE, UNKNOWN_VALUE)),
    RESTORES: ((UPDATE, RESTORES), (WRITE, ""), (UPDATE, UNKNOWN_VALUE)),
}
_APART = {  # Korean before 곳 or 대상, English
    MARKS: ("지웠다고 표시만 하는", "marks as deleted, the row stays"),
    RESTORES: ("되살리는", "restores what was marked as deleted"),
    UNKNOWN_VALUE: ("지움 표시를 바꾸지만 켜는지 끄는지는 코드에 없는", "changes the mark of a deletion, the code does not say whether on or off"),
}
_IN_CELL = {MARKS: ("지움 표시만", "marks as deleted"), RESTORES: ("되살림", "restores"), UNKNOWN_VALUE: ("지움 표시", "mark of a deletion")}
_MAY = {CREATE: ("새로 넣는지는", "creates"), UPDATE: ("고치는지는", "updates"), DELETE: ("지우는지는", "deletes"), RESTORES: ("되살리는지는", "restores")}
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

_UNTIED = {  # what is open, by what the thing that was asked about is to it: Korean, English
    "table": ("스키마에 묶지 않은 데이터베이스 연결이 {}개 있고 이 테이블의 스키마가 후보입니다",
              "{} open gap(s) have this table's schema as a candidate (a database connection that is not tied to a schema)"),
    "route": ("서버에 묶지 않은 요청 주소가 {}개 있고 이 주소가 후보입니다",
              "{} open gap(s) have this route as a candidate (an address that is not tied to a server)"),
    "database of source": ("이 코드가 있는 소스에 스키마에 묶지 않은 데이터베이스 연결이 {}개 있습니다",
                           "{} open gap(s) in its source: a database connection that is not tied to a schema"),
    "address of source": ("이 코드가 있는 소스에 서버에 묶지 않은 요청 주소가 {}개 있습니다",
                          "{} open gap(s) in its source: an address that is not tied to a server"),
}
_TIE = "uv run scripts/map.py --kb <dir> --gaps --fillable --reason base-unbound"

_NOT_CURRENT = {
    "changed": ("원본이 바뀌었습니다", "its original has changed"), "gone": ("원본이 없어졌습니다", "its original is gone"),
    "unchecked": ("원본을 확인하지 못했습니다", "its original could not be checked"),
}


# A question that asks where something leads to or what it is linked with.
_LINKED = re.compile(r"다음|이전|이동|넘어가|넘어감|이어지|이어진|이어져|연결|링크|상위|하위|어디로|누르면|클릭"
                     r"|\b(?:next|previous|before|after|leads?|goes?|links?|linked|connected|related|parent|child(?:ren)?|click(?:s|ing)?)\b", re.I)

# "서" alone makes another word of a title: 기획, 기획서.
_BEHIND_A_TITLE = {*KOREAN_PARTICLES, *(a + b for a in ("에서", "에", "으로", "로", "와", "과") for b in ("는", "도", "만"))} - {"서"}


def titles_in(question: str, labels: Mapping[str, str], asks: Callable[[str, str], bool] | None = None) -> dict[str, str]:
    """Id -> its whole title as the question writes it, when the question asks for links. Of titles inside each other the longest.

    `asks`: whether the question asks for something else that is told of this id, whose title it writes so; that decides then."""
    found: dict[str, tuple[int, int]] = {}
    for one, label in labels.items():
        for at in re.finditer(rf"(?<!\w){re.escape(label.strip())}(\w*)", question, re.I) if label.strip() else ():
            if not (rest := at[1]) or rest in _BEHIND_A_TITLE:
                found[one] = (at.start(), at.end() - len(rest))
                break
    bare = question
    for start, end in found.values():
        bare = bare[:start] + "_" * (end - start) + bare[end:]
    if asks is None and not _LINKED.search(bare):
        return {}
    whole = {one: question[a:b] for one, (a, b) in found.items() if not any((c, d) != (a, b) and c <= a and b <= d for c, d in found.values())}
    return {one: written for one, written in whole.items() if asks is None or asks(one, written)}


def beside_its_type(question: str, label: str, types: Iterable[str]) -> bool:
    """`order` in "order 테이블에 누가 써?" and "the order table": the word of its type stands beside it."""
    words = [strip_korean_particle(w).lower() for w in re.findall(r"[\w.]+", question)]
    kinds, name = {t.lower() for t in types if t}, label.lower()
    return any(w == name and kinds.intersection(words[max(0, at - 1):at] + words[at + 1:at + 2]) for at, w in enumerate(words))


def asked_for(question: str, written: str, names: Iterable[str], words: Mapping[str, Asked], types: Iterable[str] = ()) -> dict[str, str]:
    """Relation -> `in`, `out` or "" (both), for the thing that stands as `written` in the question. Empty: no kind is named.

    `names` are all things that the question calls by name: `write_log` says nothing about writing.
    """
    start = question.lower().find(written.lower())
    end = start + len(written)
    bare = question
    for name in sorted({*names, written} - {""}, key=len, reverse=True):
        bare = re.sub(re.escape(name), lambda m: "_" * len(m[0]), bare, flags=re.I)
    # Of several changes asked for, the first of `_ANSWERED_BY` names the list of what may do one of them.
    rels = [*(rel for rel in words if rel not in _ANSWERED_BY), *(rel for rel in _ANSWERED_BY if rel in words)]

    def direction(verb: re.Match[str]) -> str:
        if verb.end() <= start and (verb[0].lower().endswith(" by") or bare[verb.end():start].lower().split()[:1] == ["by"]):
            return OUT  # "changed by X": X is what changes it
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

    found: dict[str, str] = {}
    for rel in rels:
        if verb := find(words[rel], bare):
            found[rel] = direction(verb)
        elif way := next((way for own, way in ((words[rel].at_src, OUT), (words[rel].at_dst, IN)) if own and find(own, bare)), ""):
            found[rel] = way
    return found


def _answers(rel: str, place: Place, wider: set[str]) -> bool:
    """Whether the list at `place` answers who was asked for `rel`."""
    answers = _ANSWERED_BY.get(rel, ())
    if rel == "calls":
        return rel in wider or place[:2] in answers and (place[0] != "requests" or place[2] == IN)
    return place[:2] in answers if answers else rel == place[0] or rel in wider


def names_of(pack: Pack, kind: str, entries: Sequence[Mapping[str, Any]]) -> dict[tuple[str, str], Name]:
    """(relation, direction) -> what its list is called, seen from a thing of type `kind`, as the catalogue of relations says.

    A list without a row is named too. A relation that the catalogue and the pack say nothing of has no entry.
    """
    seen = [(str(e["rel"]), str(e["direction"]), str(e["item"]["type"])) for e in entries if e["item"]]
    rest = [(rel, way, other) for rel, spec in pack.rels.items() for way in (IN, OUT) for other in pack.node_types
            if spec.allows(*((kind, other) if way == OUT else (other, kind)))]
    found: dict[tuple[str, str], Name] = {}
    for rel, way, other in (*seen, *rest):
        meant = pack.meaning(rel, kind, other) if way == OUT else pack.meaning(rel, other, kind)
        if (rel, way) not in found and meant and (end := meant.at_src if way == OUT else meant.at_dst):
            found[rel, way] = (end.ko, end.en, meant.way == TWO_WAY)
    return found


def _once(items: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """A two-way relation that is stored from both ends is one. What was confirmed of it stands."""
    by_id: dict[str, dict[str, Any]] = {}
    for item in items:
        if item["id"] not in by_id or item["confidence"] == "confirmed" != by_id[item["id"]]["confidence"]:
            by_id[item["id"]] = item
    return list(by_id.values())


def grouped(entries: Sequence[Mapping[str, Any]], asked: Mapping[str, str], labels: Mapping[str, str],
            names: Mapping[tuple[str, str], Name] | None = None) -> list[dict[str, Any]]:
    """The relations of one thing by kind and direction, the kinds asked for first; one that it does not have is there with 0.
    The use of a component is listed only where the thing has it: a table or an address has no components.

    An entry has `rel`, `direction`, `why` ("" or why it is left out) and `item`; `under`: the wider relation it belongs to. Who asks for
    the wider one is asking for it too. `apart`: MARKS, RESTORES or UNKNOWN_VALUE, which have a list of their own. `labels`: relation -> its
    name in the pack, in its order. `names`: of `names_of`. `other`: of a relation that is left out, the thing at its other end.
    """
    names = names or {}
    two = {rel: name for (rel, _), name in names.items() if name[2]}
    entries = [e if e["rel"] not in two else {**e, "direction": BOTH, "item": e["item"] and {**e["item"], "end": e["direction"]}} for e in entries]
    places: dict[Place, set[str]] = {}  # -> the wider relations of it
    for e in entries:
        places.setdefault((e["rel"], e.get("apart", ""), e["direction"]), set()).add(e.get("under", ""))
    wanted: dict[Place, int] = {}
    may: dict[Place, str] = {}  # a list of what may do the thing asked for -> that thing
    for rel, way in asked.items():
        answers = _ANSWERED_BY.get(rel, ())
        way = "" if rel in two else way  # neither end of a two-way relation is its source
        for place, wider in places.items():
            if way in ("", place[2]) and _answers(rel, place, wider):
                rank = answers.index(place[:2]) if place[:2] in answers else 0
                wanted[place] = min(rank, wanted.get(place, rank))
                if answers and place[0] == WRITE:
                    may.setdefault(place, rel)
        first = (*(answers[0] if answers else (rel, "")), way or (BOTH if rel in two else IN))
        if rel == "calls":  # nobody calls it: said when no list that answers has a row in this direction
            covered = any(p[2] == first[2] and p[:2] in answers or rel in places[p] for p in wanted)
        else:
            covered = not answers and any(rel in places[p] for p in wanted if p in places)
            # "써" asks for both: what shows a component uses it, though nothing writes to it.
            covered = covered or rel == WRITE and USES_COMPONENT in asked and (USES_COMPONENT, "", first[2]) in places
        if rel != USES_COMPONENT and first not in wanted and not covered:
            wanted[first] = 0
            places.setdefault(first, set())
    order = {rel: at for at, rel in enumerate(labels)}
    out = []
    for place in sorted(places, key=lambda p: (p not in wanted, wanted.get(p, 0), order.get(p[0], len(order)), p)):
        rel, apart, way = place
        mine = [e for e in entries if (e["rel"], e.get("apart", ""), e["direction"]) == place]
        items = [e["item"] for e in mine if not e["why"]]
        total = len(mine)
        if way == BOTH:
            once = _once(items)
            total, items = total - len(items) + len(once), once
        unsaid = sorted({e["other"] for e in mine if e["why"] not in ("", "refuted") and e.get("other")})
        name = two.get(rel) or names.get((rel, way))
        out.append({
            "rel": rel, "label_ko": labels.get(rel, ""), "direction": way, "asked": place in wanted, "total": total, "shown": len(items),
            "arrow": "↔" if way == BOTH else "←" if way == IN else "→",
            **({"name": name[0], "name_en": name[1]} if name else {}), **({"unsaid": unsaid} if unsaid else {}),
            **({"apart": apart} if apart else {}), **({"may": may[place]} if place in may else {}),
            **{why: sum(e["why"] == why for e in mine) for why, _, _ in LEFT_OUT}, "items": items,
        })
    return out


def without_the_wider(entries: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    """One thing is listed once: a `writes` of which no kind is recorded goes when `deletes` between the same two is listed. What was
    confirmed of it stands there. A `writes` with the word of the code (`save`) is a statement of its own and stays."""
    def same_relation(rel: str, entry: Mapping[str, Any]) -> tuple[str, str, str, bool]:
        item = entry["item"]
        return rel, entry["direction"], item["id"], item.get("status") == "unchecked"

    listed = {same_relation(e["under"], e): e["item"] for e in entries if e.get("under") and e["item"]}
    out = []
    for e in entries:
        same = listed.get(same_relation(e["rel"], e)) if e["item"] and not e["item"].get("said") else None
        if same is None:
            out.append(e)
        elif e["item"]["confidence"] == "confirmed" and same["confidence"] != "confirmed":
            for one in entries:
                if one["item"] and same_relation(one.get("under", ""), one) == same_relation(e["rel"], e):
                    one["item"]["confirmed_as"] = {"rel": e["rel"], "confirmed_by": e["item"].get("confirmed_by", "")}
    return out


def _name(group: Mapping[str, Any], korean: bool = True) -> str:
    end = "곳" if group["direction"] == IN else "대상"
    if not korean:
        if group.get("apart"):
            return _APART[group["apart"]][1]
        if group.get("may"):
            return f"the code does not say whether it {_MAY[group['may']][1]}"
        return str(group.get("name_en") or in_text(group["rel"]))
    if group.get("apart"):
        return f"{_APART[group['apart']][0]} {end}"
    if group.get("may"):
        return f"쓰지만 {_MAY[group['may']][0]} 코드에 없는 {end}"
    return str(group.get("name") or f"{group['label_ko'] or group['rel']} ({'이 항목으로' if group['direction'] == IN else '이 항목에서'})")


def _number(group: Mapping[str, Any], korean: bool) -> str:
    if count := group.get("unresolved"):
        said = (f"확인한 {group['total']}개 가운데 {group['shown']}개 표시, 이 소스에 미해석 참조 {count}건" if korean
                else f"{group['shown']} shown, {group['total']} known, {count} unresolved references in this source")
    elif not group["total"]:
        return "0개" if korean else "0"
    else:
        said = f"{group['total']}개 중 {group['shown']}개" if korean else f"{group['shown']} of {group['total']}"
    shown_unchecked = sum(item.get("status") == "unchecked" for item in group.get("items", ()))
    counts = {why: group[why] for why, _, _ in LEFT_OUT}
    counts["unchecked"] += shown_unchecked
    return ", ".join([said, *((ko if korean else en).format(counts[why]) for why, ko, en in LEFT_OUT if counts[why])])


def _what_may_be_missing(group: Mapping[str, Any], korean: bool) -> list[str]:
    lines = []
    if short := group.get("untied"):
        more = short["total"] - len(short["places"])
        named = ", ".join(f"`{_cell(p)}`" if korean else in_text(p) for p in short["places"])
        what = _UNTIED[short["of"]][0 if korean else 1].format(short["total"])
        lines.append(f"    - {what}. 개수가 실제보다 적을 수 있습니다: {named}{f' 외 {more}곳' if more else ''}. 묶을 행 보기: `{_TIE}`" if korean
                     else f"      {what}, the number may be too small: {named}{f' and {more} more' if more else ''}; to tie it: {_TIE}")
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
    if group.get("not_counted"):
        lines.append("    - 부르지 않고 값으로 넘긴 곳(콜백, 별칭)은 세지 않습니다" if korean else "      code that hands it over as a value (callback, alias) is not counted")
    return lines


NAMED = 3  # things that are written out on one line


def _through_the_method_above(group: Mapping[str, Any], korean: bool) -> list[str]:
    """Who calls what this one implements, on one line: the program may arrive here, though the code names the other method."""
    if not (above := group.get("above")):
        return []
    def names(ids: Sequence[str]) -> str:
        more = len(ids) - NAMED
        cut = "" if more <= 0 else f" 외 {more}개" if korean else f" and {more} more"
        return ", ".join(f"`{_code(one)}`" if korean else in_text(one) for one in ids[:NAMED]) + cut
    methods, callers = names(above["of"]), names(above["items"])
    return [f"    - 이것이 구현하는 상위 메서드({methods})를 부르는 곳이 {above['total']}곳 더 있고, 실행할 때 이것으로 이어질 수 있습니다: {callers}" if korean
            else f"      {above['total']} more call {methods}, which this implements, and may arrive here when the program runs: {callers}"]


def number_of(one: Mapping[str, Any]) -> int:
    """How many relations it has. One relation can stand in two lists: a function that changes rows and marks others as deleted."""
    twice = [(g["rel"], g["direction"], item["id"]) for g in one["groups"] for item in g["items"]]
    return sum(g["total"] for g in one["groups"]) - (len(twice) - len(set(twice)))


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
    if ended := item.get("ended"):
        out += f" [{code(ended)}]"
    if item.get("status") == "unchecked":
        out += " [원본 미확인]" if korean else " [unchecked]"
    elif status := item.get("status"):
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
    if tool := item.get("imported_from"):
        out += f" [옮겨 옴: {code(tool)}]" if korean else f" [imported from {code(tool)}]"
    if item.get("undecided"):
        out += f" [undecided: {code(', '.join(item['undecided']))}]"
    if item.get("several_definitions"):
        out += f" [{code(item['several_definitions'])}]"
    if item.get("values"):
        out += f" [{code(item['values'])}]"
    return out + inert(address_note(item)) + (f" {inert(item['decisions'])}" if item.get("decisions") else "")


def _word(group: Mapping[str, Any], item: Mapping[str, Any], code: Callable[[object], str]) -> str:
    """The word of the code, where the list is there because of it: `save`, `UPDATE deleted_at`."""
    if not item.get("said") or not (group.get("may") or group.get("apart")):
        return ""
    return f" [{code(item['said'] + (': ' + item['unsure'] if item.get('unsure') else ''))}]"


def _arrow(one: Mapping[str, Any], group: Mapping[str, Any], item: Mapping[str, Any], code: Callable[[object], str], korean: bool) -> str:
    """Of a link that a service says: both ends by their names, in its direction, and what a person clicks on."""
    if not (link := item.get("link")):
        return ""
    ends = [code(one["label"]), code(item["label"])]
    arrow = "↔" if group["direction"] == BOTH else "→"
    by = ", ".join(code(b) for b in link["by"])
    clicked = f" ({'누르는 곳' if korean else 'click'}: {by})" if by else ""
    return f" {f' {arrow} '.join(ends if group['direction'] == OUT else ends[::-1])}{clicked}"


def _kind_not_recorded(group: Mapping[str, Any], korean: bool) -> list[str]:
    if not group.get("may") or not (n := sum(not item.get("said") for item in group["items"])):
        return []
    return [f"    - 이 중 {n}개는 행에 무엇을 하는지 적히지 않은 관계입니다. `map.py`를 실행하면 도구가 그린 것은 종류가 나뉩니다" if korean
            else f"      {n} of them were stored without what they do to the rows; map.py tells the kinds of those that a tool has drawn"]


def _short(place: str, row_id: str) -> str:
    """`:27` or `:27-30` where the lines stand in the file that the id of the function names, else the whole place."""
    file = row_id.partition(".")[2].partition("::")[0]  # source/path
    whole = place.replace(":", "/", 1)
    return re.sub(r":(\d+)-\1$", r":\1", whole[len(file):]) if file and whole.startswith(f"{file}:") else place


def _cells(row: Row, badge: Callable[[Mapping[str, Any]], str], date: Callable[[Mapping[str, Any]], str], korean: bool) -> list[str]:
    """The id and the four cells of one function. Every relation stands in one cell with its place: one of no kind behind a `?`."""
    code = _cell if korean else in_text
    entries = [*(e for c in COLUMNS for e in row.found[c]), *row.unsaid]
    badges = {badge(item) for _, item in entries}

    def written(group: Mapping[str, Any], item: Mapping[str, Any]) -> str:
        own = "" if len(badges) == 1 else f"`{badge(item)}` "
        place = f"`{_code(_short(item['place'], row.id))}`" if item["place"] else "미확인"
        apart = f" {_IN_CELL[group['apart']][0 if korean else 1]}" if group.get("apart") else ""
        said = f" [{code(item['said'])}]" if group["rel"] == WRITE and item.get("said") else _word(group, item, code)
        return f"{own}{place}{apart}{said}{_marks(item, code, korean)}{date(item)}"

    parts = {c: [written(*e) for e in row.found[c]] for c in COLUMNS}
    for group, item in row.unsaid:  # it stands in the first cell that it may belong into and that nothing was found for
        may = may_be(item)
        at = next((c for c in may if not row.found[c]), may[0])
        parts[at].append(f"? {written(group, item)}")
    name = f"{f'`{badges.pop()}` ' if len(badges) == 1 else ''}"
    name += f"`{_code(row.id)}`" if korean else in_text(row.id)
    return [name, *(", ".join(parts[c]) or ("?" if c in row.unknown else "") for c in COLUMNS)]


def _table(one: Mapping[str, Any], rows: Sequence[Row], badge: Callable[[Mapping[str, Any]], str], korean: bool) -> list[str]:
    groups = [g for g in one["groups"] if in_table(g)]
    every = [item for g in groups for item in g["items"]]
    describe = describe_record_korean if korean else describe_record
    dates = {inert(describe(RecordDate.from_dict(item))) for item in every}
    once = len(every) > 1 and len(dates) == 1  # the same date for all of them is said above them
    of_all = f" · {'모두' if korean else 'all'} {next(iter(dates))}" if once else ""
    sums = {key: sum(g[key] for g in groups) for key in ("total", "shown", *(why for why, _, _ in LEFT_OUT))}
    sums["items"] = every
    head = f"`{_cell(one['label'])} ← *`" if korean else f"{in_text(one['label'])} ← *"
    lines = [f"  - **{head} CRUD: 만듦(C) · 읽음(R) · 고침(U) · 지움(D), 코드 {len(rows)}곳, 관계 {_number(sums, True)}**{_look_mark(groups, True)}{of_all}" if korean
             else f"    {head} CRUD (creates, reads, updates, deletes): {len(rows)} place(s) in the code, relations {_number(sums, False)}{_look_mark(groups, False)}{of_all}",
             f"    | {'코드' if korean else 'code'} | C | R | U | D |", "    |---|---|---|---|---|"]
    date = (lambda item: "") if once else (lambda item: f" · {inert(describe(RecordDate.from_dict(item)))}")
    lines += [f"    | {' | '.join(_cells(row, badge, date, korean))} |" for row in rows]
    lines.append("    - `?` 코드에서 정하지 못함 · 빈 칸: 읽었고 없음" if korean else "      ? = the code does not say; empty = read, nothing found")
    missing = [line for g in (*groups, *one.get("also_open", ())) for line in _what_may_be_missing(g, korean)]
    return lines + list(dict.fromkeys(missing))


def with_ended(relations: Sequence[Mapping[str, Any]], ended: Mapping[str, str]) -> tuple[dict[str, Any], ...]:
    """Each row and each related item of the code of an ended service says so, and stands below those in use."""
    def marked(item: Mapping[str, Any]) -> dict[str, Any]:
        return {**item, "ended": ended[item["source"]]} if item.get("source") in ended else dict(item)

    def below(items: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return sorted(map(marked, items), key=lambda item: "ended" in item)

    def lists(groups: Iterable[Mapping[str, Any]]) -> list[dict[str, Any]]:
        return [{**group, "items": below(group["items"])} for group in groups]

    return tuple(below(
        {**one, "groups": lists(one["groups"]), **({"look": {**look, "further": lists(look["further"])}} if (look := one.get("look")) else {})}
        for one in relations))


def lines_of_relations(
    relations: Sequence[Mapping[str, Any]], badge: Callable[[Mapping[str, Any]], str], *, korean: bool, full: bool = False,
) -> list[str]:
    """One short line for each relation, in Markdown (Korean) or for a terminal (English)."""
    lines: list[str] = []
    asked = [one for one in relations if "inside" not in one]
    if len(asked) > OPENED:
        name, first = str(asked[0]["label"]), str(asked[0]["id"])
        ask = to_copy("uv run scripts/answer.py --kb <dir>", first, "its full id")
        if full:
            lines.append(f"- **`{_code(name)}`: 항목 {len(asked)}개가 이 이름입니다.** 한 항목만 보려면 {ask}" if korean
                         else f"  {len(asked)} things are called {in_text(name)}. Show one by its full id with {ask}")
        else:
            lines.append(
                f"- **`{_code(name)}`: 항목 {len(asked)}개가 이 이름입니다.** 모두 아래에 있고 관계 목록은 앞의 {OPENED}개만 펼쳤습니다. 하나만 물으려면 그 전체 id 로: {ask}" if korean
                else f"  {len(asked)} things are called {in_text(name)}: all are named here, the lists of the first {OPENED} are written out; ask for one by its full id: {ask}")
    for at, one in enumerate(asked):
        lines += _lines_of(one, badge, korean, opened=full or at < OPENED, full=full and _direct_question(one))
        if one.get("look"):
            lines += _look_lines(one, [other for other in relations if other.get("inside") == one["id"]], badge, korean)
    return [" ".join(line.splitlines()) for line in lines]  # a name with a line end forges no line


def _direct_question(one: Mapping[str, Any]) -> bool:
    return bool(set(one.get("asked_incoming", ())) & {"calls", "reads", WRITE, CREATE, UPDATE, DELETE})


def _lines_of(one: Mapping[str, Any], badge: Callable[[Mapping[str, Any]], str], korean: bool, opened: bool, full: bool = False) -> list[str]:
    """One thing with its lists; not `opened`: only that it is there."""
    lines: list[str] = []
    code, many = _cell if korean else in_text, number_of(one)
    about = f"({code(one['type'])}){' ' + code(one['place']) if one['place'] else ''}{_marks(one, code, korean)}"
    if one.get("not_current"):
        ko, en = _NOT_CURRENT[one["status"]]
        lines.append(f"- `{_code(one['id'])}`: **{ko}. 지금 확인된 사실이 아닙니다.** 관계 {many}개" if korean else f"  {in_text(one['id'])}: {en}, not verified: {many} relation(s)")
    else:
        lines.append(f"- `{badge(one)}` **`{_code(one['id'])}`** {about}: 관계 {many}개" if korean else f"  {badge(one)} {in_text(one['id'])} {about}: {many} relation(s)")
    if not opened:
        return lines
    if blocking := one.get("blocking"):
        lines += blocking_lines(blocking, code, korean)
    written_out, others = (one["groups"], []) if full else _parted(one)
    if one.get("table") and not any(g["asked"] for g in one["groups"]) and (rows := crud_rows(one["groups"], one.get("unknown", {}))):
        lines += _table(one, rows, badge, korean)
        written_out = [g for g in written_out if not in_table(g)]
    for group in written_out:
        written = [(describe_record_korean if korean else describe_record)(RecordDate.from_dict(item)) for item in group["items"]]
        once = len(written) > 1 and len(set(written)) == 1  # the same date for all of them is said above them
        of_all = f" · {'모두' if korean else 'all'} {inert(written[0])}" if once else ""
        lines.append(f"  - **`{_cell(one['label'])} {group['arrow']} *` {_cell(_name(group))} (`{_code(group['rel'])}`): {_number(group, True)}**{_look_mark([group], True)}{of_all}" if korean
                     else f"    {in_text(one['label'])} {group['arrow']} * {_name(group, False)} ({in_text(group['rel'])}): {_number(group, False)}{_look_mark([group], False)}{of_all}")
        for item, date in zip(group["items"], written, strict=True):
            name = f"`{badge(item)}` `{_code(item['id'])}`" if korean else f"{badge(item)} {in_text(item['id'])}"
            lines.append(f"    - {name}{_arrow(one, group, item, code, korean)} {', '.join(map(code, (item['place'] or '미확인', *item.get('also', ()))))}{_word(group, item, code)}{_marks(item, code, korean)}{'' if once else f' · {inert(date)}'}")
        lines += _kind_not_recorded(group, korean)
        lines += _through_the_method_above(group, korean)
        lines += _what_may_be_missing(group, korean)
    if others:
        lines.append("  - 다른 관계 (이름만 물으면 모두 나옴): " + ", ".join(f"{g['arrow']} {_cell(_name(g))} {g['total']}개" for g in others) if korean
                     else "    other relations (ask for the name alone to see them): "
                     + ", ".join(f"{g['arrow']} {_name(g, False)} ({in_text(g['rel'])}): {g['total']}" for g in others))
    if any(g[why] for g in one["groups"] for why in ("changed", "gone", "unchecked")):
        lines.append("  - 원본이 바뀌었거나 확인하지 못한 것은 `--include-stale` 로 함께 보입니다" if korean else "    --include-stale lists the changed, gone and unchecked ones too")
    return lines


def _look_mark(groups: Sequence[Mapping[str, Any]], korean: bool) -> str:
    """Behind the head of lists before a change: that these follow the thing, or that nobody said why they are linked."""
    look, shown = sum(g.get("look", 0) for g in groups), sum(g["shown"] for g in groups)
    if look:
        if look == shown:
            return " · 이것을 따라 바뀌어야 할 수 있음" if korean else " · may have to follow a change of this"
        return f" · 이 중 {look}개는 이것을 따라 바뀌어야 할 수 있음" if korean else f" · {look} of them may have to follow a change of this"
    if any(g.get("no_reason") for g in groups):
        return " · 이어진 까닭이 적혀 있지 않아 더 따라가지 않음" if korean else " · nobody said why, so not followed"
    return ""


def _look_lines(one: Mapping[str, Any], starts: Sequence[Mapping[str, Any]], badge: Callable[[Mapping[str, Any]], str], korean: bool) -> list[str]:
    """What stands behind the lists of a thing somebody wants to change: the other starts with their lists, and one step further by kind."""
    code, look = _cell if korean else in_text, one["look"]
    if not one["groups"] and not look["parts"] and not starts:
        return ["  - 이어진 것이 위키에 적혀 있지 않습니다. 살펴볼 곳이 없다는 뜻은 아닙니다" if korean
                else "    the wiki records nothing that is linked to it; that does not mean that there is nothing to look at"]
    lines = ["  - 바로 이어진 것은 위에 모두 있습니다. 이어져 있어서 살펴볼 곳이고, 바꾸면 영향을 받는다고 확인한 것은 아닙니다" if korean
             else "    all that is directly linked stands above: places to look at because they are linked; that a change affects them is not verified"]
    if look["parts"]:
        lines.append(f"  - **안에 든 {look['parts']}개에서도 찾음: 이어진 것이 있는 {look['linked_parts']}개**" if korean
                     else f"    looked from the {look['parts']} part(s) in it too: {look['linked_parts']} with relations")
    wholes = [start for start in starts if start["as"] == "whole"]
    if wholes:
        lines.append("  - **이 열이 든 테이블에서도 찾음.** 코드가 어느 열을 쓰는지는 관계에 적혀 있지 않습니다" if korean
                     else "    looked from the table that holds it too; the relations do not say which column the code uses")
    for start in starts:
        lines += [f"    {line}" for line in _lines_of(start, badge, korean, opened=True)]
    if look["further"]:
        lines.append("  - **한 단계 더 이어진 곳, 종류별**" if korean else "    one step further, by kind")
    for kind in look["further"]:
        cut = kind["holds"] - kind["shown"]
        less = (f", {cut}개는 줄임" if korean else f", {cut} left out here") if cut else ""
        lines.append(f"    - {_cell(_name(kind))} (`{_code(kind['rel'])}`): {_number(kind, True)}{less}" if korean
                     else f"      {_name(kind, False)} ({in_text(kind['rel'])}): {_number(kind, False)}{less}")
        for item in kind["items"]:
            name = f"`{badge(item)}` `{_code(item['id'])}`" if korean else f"{badge(item)} {in_text(item['id'])}"
            through = f"`{_code(item['via'])}` 를 거쳐" if korean else f"through {in_text(item['via'])}"
            lines.append(f"      - {name} {code(item['place']) or '미확인'}{_marks(item, code, korean)} ({through})")
    if look["no_reason"]:
        named = ", ".join(f"`{_code(rel)}` {many}개" if korean else f"{in_text(rel)}: {many}" for rel, many in look["no_reason"].items())
        lines.append(f"  - 까닭이 적히지 않은 관계도 있지만 따라가지 않음: {named}" if korean else f"    linked without a reason, not followed: {named}")
    return lines


def _further(relations: Iterable[Mapping[str, Any]]) -> list[tuple[Mapping[str, Any], Mapping[str, Any]]]:
    """(kind, item) of all that stands one step further."""
    return [(kind, item) for one in relations for kind in one.get("look", {}).get("further", ()) for item in kind["items"]]


def ids_in(relations: Iterable[Mapping[str, Any]]) -> set[str]:
    """The things that were named, and all that they are related to."""
    relations = list(relations)
    return {str(one["id"]) for one in relations} | {str(i["id"]) for one in relations for g in one["groups"] for i in g["items"]}


def ids_on_lines(relations: Sequence[Mapping[str, Any]], *, full: bool = False) -> set[str]:
    """Those of them that `lines_of_relations` names: a list that is not written out is only a number there."""
    asked, starts = [one for one in relations if "inside" not in one], [one for one in relations if "inside" in one]
    opened = [
        *(g for one in (asked if full else asked[:OPENED])
          for g in (one["groups"] if full and _direct_question(one) else _parted(one)[0])),
        *(g for one in starts for g in _parted(one)[0]),
    ]
    return {str(one["id"]) for one in relations} | {str(i["id"]) for g in opened for i in g["items"]} \
        | {str(item["id"]) for _, item in _further(relations)}


def items_in(relations: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    relations = list(relations)
    return [i for one in relations for g in one["groups"] for i in g["items"]] + [item for _, item in _further(relations)]


def edges_in(relations: Iterable[Mapping[str, Any]]) -> set[tuple[str, str, str]]:
    """(src, rel, dst) of all relations on the lists."""
    relations = list(relations)
    direct = [(one["id"], g["rel"], i["id"], i.get("end", g["direction"])) for one in relations for g in one["groups"] for i in g["items"]]
    beyond = [(item["via"], kind["rel"], item["id"], kind["direction"]) for kind, item in _further(relations)]
    return {(other, rel, here) if way == IN else (here, rel, other) for here, rel, other, way in (*direct, *beyond)}


__all__ = [
    "IN", "LEFT_OUT", "OPENED", "OUT", "TABLE_WORDS", "asked_for", "beside_its_type", "edges_in", "grouped", "ids_in", "ids_on_lines", "items_in",
    "kind_was_found", "lines_of_relations", "names_of", "number_of", "titles_in",
]
