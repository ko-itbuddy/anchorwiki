"""What may break when a thing is removed, as an answer writes it: how far it was looked first, then every end with its chain."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from gungye_wiki.domain.reach import (
    BEHIND, CALLER, LIMIT_HIT, NEVER_READ, NO_READER, NOT_ASKED, OPEN_PLACE, READ_FAILED, UNRESOLVED, UNTIED, Reach,
)
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.relations import LEFT_OUT
from gungye_wiki.domain.told import cell, cell_code, in_text, inert

Badge = Callable[[Mapping[str, Any]], str]

_NAMED = 3  # places and files that are written out; sources and wikis are all named
_ALL_NAMED = (NEVER_READ, READ_FAILED, BEHIND, UNRESOLVED, NOT_ASKED)
_SHORT = {
    NEVER_READ: ("도구로 다 읽지 않은 저장소 {}개", "{} source(s) not read by map.py, or for a table by ddl.py"),
    READ_FAILED: ("읽지 못한 저장소 {}개", "{} source(s) could not be read"),
    BEHIND: ("읽은 뒤에 바뀐 저장소 {}개", "{} source(s) changed after they were read"),
    OPEN_PLACE: ("이 가운데 하나를 쓸 수도 있는데 정하지 못한 곳 {}곳", "{} undecided place(s) that may use one of these"),
    CALLER: ("이 가운데 하나를 이름 없는 함수 안에서 쓰는데 무엇이 그 함수를 실행하는지 모르는 곳 {}곳",
             "{} place(s) that use one of these in a function without a name, of which it is not known what runs it"),
    UNTIED: ("어디로 가는지 묶지 않은 연결 {}개", "{} connection(s) that are not tied"),
    UNRESOLVED: ("무엇을 부르는지 알아내지 못한 호출 {}개", "{} call(s) of which no tool could tell what they mean"),
    NO_READER: ("읽는 도구가 없는 언어의 파일 {}개", "{} file(s) in a language that is not read"),
    NOT_ASKED: ("묻지 않은 다른 위키 {}개", "{} linked wiki(s) not asked"),
    LIMIT_HIT: ("{}개까지만 따라감", "stopped after {} things"),
}
_ROLES = {"view": ("화면", "screens"), "door": ("API", "APIs"), "clock": ("예약 작업", "schedules"), "queue": ("큐", "queues")}
_WHY = {why: (ko.removeprefix("{}개는 "), en.removeprefix("{} ")) for why, ko, en in LEFT_OUT}


def breaks_as_dict(found: Reach) -> dict[str, Any]:
    """For JSON and for the text alike, with every sensitive value masked."""
    def thing(one: str) -> dict[str, Any]:
        known = found.things[one]
        return {"id": one, "type": known.type, "label": known.label, "steps": known.steps}

    return dict(mask_tree({
        **thing(found.starts[0]), "with_it": list(found.starts[1:]),
        "looked_everywhere": found.looked_everywhere, "sources": found.sources,
        "short": [{"reason": short.reason, "total": short.total, "names": list(short.names)} for short in found.short],
        "counts": dict(found.counts), "farthest": found.farthest,
        "ends": [{
            **thing(end.id), "place": found.places.get(f"node:{end.id}", ""), "confidence": end.grade, **({"confirmed_by": end.by} if end.by else {}),
            **({"surer": end.surer} if end.surer else {}), **({"circle": list(end.circle)} if end.circle else {}),
            "chain": [{
                "src": link.src, "rel": link.rel, "dst": link.dst, "confidence": link.confidence, "place": found.places.get(link.row, ""),
                **({"why": link.why} if link.why else {}), **({"note": link.note} if link.note else {})} for link in end.chain],
        } for end in found.ends],
        "between": dict(found.between),
        "things": [thing(one) for one in found.things],
        "links": [{"src": link.src, "rel": link.rel, "dst": link.dst, "confidence": link.confidence, **({"why": link.why} if link.why else {})} for link in found.links],
    }))


def with_ended_ends(breaks: Iterable[Mapping[str, Any]], ended: Mapping[str, str]) -> tuple[dict[str, Any], ...]:
    """Each end in the code of an ended service says so."""
    def marked(end: Mapping[str, Any]) -> dict[str, Any]:
        source = str(end["place"]).partition(":")[0]
        return {**end, "ended": ended[source]} if source in ended else dict(end)

    return tuple({**one, "ends": [marked(end) for end in one["ends"]]} for one in breaks)


def how_far(one: Mapping[str, Any], korean: bool, more_words: Mapping[str, tuple[str, str]] | None = None) -> str:
    """The first line of an answer. `more_words`: for reasons that the walk of this file does not know, Korean and English."""
    code = (lambda name: f"`{cell_code(name)}`") if korean else in_text
    said = []
    for short in one["short"]:
        names = short["names"] if short["reason"] in _ALL_NAMED else short["names"][:_NAMED]
        more = len(short["names"]) - len(names)
        rest = (f" 외 {more}곳" if korean else f" and {more} more") if more else ""
        said.append({**_SHORT, **(more_words or {})}[short["reason"]][0 if korean else 1].format(short["total"]) + (f": {', '.join(map(code, names))}{rest}" if names else ""))
    if not one["sources"]:
        said.append("등록된 코드 저장소가 없음" if korean else "no code source is registered")
    if korean:
        first = f"**여기까지만 확인했습니다 (checked only up to here).** {'; '.join(said)}" if said else f"등록된 코드 저장소 {one['sources']}개를 모두 읽었습니다"
        return f"- {first}. 등록하지 않은 저장소가 쓰는지는 알 수 없습니다"
    first = f"checked only up to here: {'; '.join(said)}" if said else f"all {one['sources']} registered code source(s) were read"
    return f"  {first}. Whether a repository that is not registered uses it cannot be known here"


def _numbers(one: Mapping[str, Any], korean: bool) -> str:
    at = 0 if korean else 1
    name = f"`{cell_code(one['id'])}`" if korean else in_text(one["id"])
    if not one["ends"]:
        return (f"- **{name}**: 이어진 것이 위키에 적혀 있지 않습니다. 깨질 곳이 없다는 뜻은 아닙니다" if korean
                else f"  {name}: the wiki records nothing that would break; that does not mean that nothing does")
    others = len(one["ends"]) - sum(one["counts"].values())
    parts = [f"{_ROLES[role][at]} {one['counts'].get(role, 0)}" for role in _ROLES] + [f"{'그 밖의 끝' if korean else 'other ends'} {others}"]
    between = ", ".join(f"{cell(kind) if korean else in_text(kind)} {many}" for kind, many in one["between"].items()) or "0"
    if korean:
        return (f"- **{name}: {', '.join(parts)}**. 사이에 있는 것: {between}. 가장 먼 곳 {one['farthest']}단계. "
                "이어져 있어서 깨질 수 있는 곳이고, 깨진다고 확인한 것은 아닙니다")
    return f"  {name}: {', '.join(parts)}; in between: {between}; farthest: {one['farthest']} step(s). May break because it is linked; that it breaks is not verified"


def _chain(one: Mapping[str, Any], end: Mapping[str, Any], labels: Mapping[str, str], badge: Badge, korean: bool) -> str:
    """From what is removed to the end; each step with its relation, whichever way that points, and the place that says so."""
    code = (lambda name: f"`{cell_code(name)}`") if korean else in_text
    last = one["id"] if one["id"] in (end["chain"][0]["src"], end["chain"][0]["dst"]) else ""
    begin = last or next(at for at in (end["chain"][0]["dst"], end["chain"][0]["src"]) if at in one["with_it"])
    out, here = [code(labels.get(begin) or begin)], begin
    for link in end["chain"]:
        back = link["dst"] == here
        here = link["src"] if back else link["dst"]
        doubts = [_WHY[link["why"]][0 if korean else 1]] if link.get("why") else []
        if link["confidence"] == "heuristic":
            doubts.append(badge(link).strip("[]").rpartition(":")[2])
        mark = f" [{', '.join(doubts)}]" if doubts else ""
        place = (cell(link["place"]) if korean else in_text(link["place"])) if link["place"] else "미확인" if korean else "no place given"
        out.append(f"{'←' if back else '→'} {code(link['rel'])} {code(labels.get(here) or here)} ({place}){mark}{' ' + inert(link['note']) if link.get('note') else ''}")
    return " ".join(out)


def _end_lines(one: Mapping[str, Any], end: Mapping[str, Any], labels: Mapping[str, str], badge: Badge, korean: bool) -> str:
    code = (lambda name: f"`{cell_code(name)}`") if korean else in_text
    place = (cell(end["place"]) if korean else in_text(end["place"])) if end["place"] else "미확인" if korean else "no place given"
    shown = f"`{badge(end)}`" if korean else badge(end)
    remarks = ""
    if circle := end.get("circle"):
        members = ", ".join(map(code, circle))
        remarks += f" · 서로 부르는 고리: {members}" if korean else f" · a circle with {members}"
    if surer := end.get("surer"):
        remarks += f" · 미확인 관계가 없는 더 긴 길도 있음({surer}단계)" if korean else f" · a longer chain without an unverified link exists ({surer} steps)"
    if ended := end.get("ended"):
        remarks += f" **[{cell(ended)}]**" if korean else f" [{in_text(ended)}]"
    steps = f"{end['steps']}단계" if korean else f"{end['steps']} step(s)"
    return (f"{'  - ' if korean else '    '}{shown} {code(end['id'])} ({cell(end['type']) if korean else in_text(end['type'])}) {place} · {steps}{remarks}: "
            f"{_chain(one, end, labels, badge, korean)}")


def lines_of_breaks(breaks: Sequence[Mapping[str, Any]], badge: Badge, *, korean: bool) -> list[str]:
    """In Markdown (Korean) or for a terminal (English). Of each thing first how far it was looked, then the numbers, then every end by
    repository. `breaks`: as `breaks_as_dict` gives them."""
    lines: list[str] = []
    for one in breaks:
        labels = {thing["id"]: thing["label"] for thing in one["things"]}
        lines += [how_far(one, korean), _numbers(one, korean)]
        by_source: dict[str, list[Mapping[str, Any]]] = {}
        for end in sorted(one["ends"], key=lambda end: "ended" in end):
            by_source.setdefault(str(end["place"]).partition(":")[0], []).append(end)
        for source, ends in by_source.items():
            name = (f"`{cell_code(source)}`" if source else "위치가 적히지 않은 것") if korean else in_text(source) if source else "no place given"
            lines.append(f"- **{name}: {len(ends)}개**" if korean else f"  {name}: {len(ends)}")
            lines += [_end_lines(one, end, labels, badge, korean) for end in ends]
    return [" ".join(line.splitlines()) for line in lines]  # a name with a line end forges no line


__all__ = ["breaks_as_dict", "how_far", "lines_of_breaks", "with_ended_ends"]
