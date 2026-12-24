"""What a ticket waits for and what waits for it, worked out when somebody asks and never stored.

A ticket that was done, or closed without being done, blocks no more. Of a ticket that was never read, or whose
snapshot does not tell the kind of its status, nothing is taken for granted.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

DONE, NOT_DONE, NOT_READ, UNKNOWN = "done", "not_done", "not_read", "unknown"
_KEY = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z][A-Za-z0-9_]*-\d+(?![A-Za-z0-9_])")


def keys_in(question: str) -> list[str]:
    return list(dict.fromkeys(_KEY.findall(question)))


def state_of(attrs: Mapping[str, Any]) -> str:
    if not attrs.get("unit_id"):
        return NOT_READ if attrs.get("ticket_key") else UNKNOWN
    kind = attrs.get("state")
    return DONE if kind == "done" else NOT_DONE if kind in ("new", "indeterminate") else UNKNOWN


def waits_for(start: str, before: Callable[[str], Sequence[str]], state: Callable[[str], str]) -> list[dict[str, Any]]:
    """Each blocker of `start`, and below one that is not done its own blockers. `circle`: it is on its own way up."""
    out: list[dict[str, Any]] = []
    walked: set[str] = set()

    def up(one: str, path: tuple[str, ...], depth: int) -> None:
        for blocker in sorted(before(one)):
            circle = blocker in path
            out.append({"id": blocker, "of": one, "depth": depth, **({"circle": True} if circle else {})})
            if not circle and blocker not in walked and state(blocker) != DONE:
                walked.add(blocker)
                up(blocker, (*path, blocker), depth + 1)

    up(start, (start,), 0)
    return out


def freed_by(start: str, after: Sequence[str], before: Callable[[str], Sequence[str]], state: Callable[[str], str]) -> list[dict[str, Any]]:
    """What waits for `start`, each with what else it waits for."""
    return [
        {"id": one, "also": sorted(b for b in before(one) if b != start and state(b) != DONE)}
        for one in sorted(after) if state(one) != DONE
    ]


_WORDS = {
    DONE: ("끝남", "done"),
    NOT_DONE: ("아직 안 끝남", "not done"),
    NOT_READ: ("아직 가져오지 않음: 끝났는지 모름", "not read: whether it is done is not known"),
    UNKNOWN: ("끝났는지 모름", "whether it is done is not known"),
}


def lines(blocking: Mapping[str, Any], cell: Callable[[object], str], korean: bool) -> list[str]:
    """The part of an answer below a ticket, in Markdown (Korean) or for a terminal (English)."""
    at = 0 if korean else 1
    mark = "`" if korean else ""

    def one(node: Mapping[str, Any]) -> str:
        status = f" ({cell(node['status'])})" if node["status"] else ""
        return f"{mark}{cell(node['key'])}{mark}: {_WORDS[node['state']][at]}{status}"

    def said(node: Mapping[str, Any]) -> str:
        place = f" · {cell(node['place'])}" if node["place"] else " · 미확인"
        if not node.get("one_side"):
            return place
        return place + (" — 두 티켓의 사본 중 한쪽에만 있는 연결: 다시 가져와야 확실함" if korean
                        else " — only one of the two snapshots has this link: read both again to be sure")

    out: list[str] = []
    before = blocking["before"]
    if blocking["state"] == NOT_READ:
        out.append("  - 이 티켓은 아직 가져오지 않아, 무엇을 기다리는지 다 알 수 없음" if korean else "    this ticket was not read: what it waits for is not all known")
    if blocking["state"] == DONE:
        out.append("  - 이미 끝난 일이라 아무것도 막지 않음" if korean else "    it is done and blocks nothing")
    unsure = blocking["unsure"]
    if before or unsure:
        head = "  - 기다리는 일 (사본에 적힌 상태)" if korean else "    waits for (status as the snapshot says it)"
        first = [n for n in before if n["depth"] == 0]
        if not unsure and all(n["state"] == DONE for n in first):
            head += ": 안 끝난 것은 없음" if korean else ": nothing that is not done"
        out.append(head)
        for node in before:
            line = ("    " if korean else "      ") + "  " * node["depth"] + "- " + one(node)
            if node.get("circle"):
                line += " — 서로 막고 있음" if korean else " — they block each other"
            out.append(line + said(node))
        if unsure:
            out.append(f"    - 원본이 바뀌었거나 확인하지 못한 연결 {unsure}개가 더 있어 다 알 수 없음" if korean
                       else f"      {unsure} more link(s) whose original changed or could not be checked: this may not be all")
    if blocking["after"]:
        out.append("  - 이 일이 끝나면" if korean else "    once this is done")
        for node in blocking["after"]:
            also = ", ".join(f"{mark}{cell(n['key'])}{mark} ({_WORDS[n['state']][at]})" for n in node["also"])
            if node["state"] == NOT_READ:
                rest = "아직 가져오지 않아 시작할 수 있는지 모름" if korean else "not read: whether it can start is not known"
            elif node["unsure"]:
                rest = "원본이 바뀐 연결이 있어 시작할 수 있는지 모름" if korean else "a link to it changed: whether it can start is not known"
            elif also:
                rest = f"이것도 기다림: {also}" if korean else f"also waits for {also}"
            else:
                rest = "시작할 수 있음" if korean else "can start"
            out.append(f"{'    ' if korean else '      '}- {mark}{cell(node['key'])}{mark}: {rest}{said(node)}")
    return out
